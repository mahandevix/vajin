import os
import tempfile
import threading
import time
import unittest
import wave
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient

from backend.app import create_app
from backend.models import Cancelled
from backend.sfx import CPU_MODEL, MODEL, REVISION, SfxProvisioner, compatible
from backend.storage import Storage


PREFIX = "/api/v1/sfx"


class SoundEffectTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        with patch.dict(os.environ, {"PVS_DATA_DIR": str(self.root)}):
            self.client = TestClient(create_app(), base_url="http://127.0.0.1:8000")
        self.addCleanup(self.client.close)
        self.headers = {"x-studio-token": self.client.get("/api/status").json()["token"]}

    def status(self, job):
        return self.client.get(f"{PREFIX}/jobs/{job}").json()

    def wait(self, job):
        for _ in range(100):
            response = self.status(job)
            if response["state"] != "running":
                return response
            time.sleep(0.01)
        self.fail("The test SFX job did not finish.")

    def write_audio(self, data, path, cancelled, log):
        with wave.open(str(path), "wb") as audio:
            audio.setparams((2, 2, 44100, 0, "NONE", "not compressed"))
            audio.writeframes(b"\x01\x00\x01\x00" * data["duration"] * 44100)

    def test_setup_gates_token_license_and_model_readiness(self):
        prompt = {"prompt": "Door latch", "duration": 3}
        self.assertEqual(self.client.post(f"{PREFIX}/jobs", json=prompt).status_code, 403)
        self.assertEqual(self.client.post(f"{PREFIX}/jobs", headers=self.headers, json=prompt).status_code, 409)
        self.assertEqual(self.client.post(f"{PREFIX}/jobs", headers=self.headers,
                                          json={**prompt, "project_id": "../folder"}).status_code, 422)
        self.assertEqual(self.client.post(f"{PREFIX}/models/sa3-mlx/install", headers=self.headers,
                                          json={"license_accepted": False}).status_code, 422)

    def test_windows_recommends_cpu_and_saves_user_choice(self):
        def available(model_id, *_):
            return compatible(model_id, "Windows", "AMD64")

        with patch.dict(os.environ, {"PVS_DATA_DIR": str(self.root)}), \
                patch("backend.sfx.compatible", side_effect=available):
            client = TestClient(create_app(), base_url="http://127.0.0.1:8000")
        with client:
            response = client.get("/api/status").json()
            sfx = response["sfx"]
            self.assertEqual(sfx["recommended_model"], CPU_MODEL)
            self.assertIsNone(sfx["selected_model"])
            self.assertEqual({m["id"]: m["supported"] for m in sfx["models"]},
                             {MODEL: False, CPU_MODEL: True})
            headers = {"x-studio-token": response["token"]}
            self.assertEqual(client.put(f"{PREFIX}/selection", headers=headers,
                                        json={"model_id": MODEL}).status_code, 409)
            self.assertEqual(client.put(f"{PREFIX}/selection", headers=headers,
                                        json={"model_id": CPU_MODEL}).status_code, 200)
            self.assertEqual(client.get("/api/status").json()["sfx"]["selected_model"], CPU_MODEL)
            self.assertEqual(client.get("/api/status").json()["preferences"], response["preferences"])

    def test_cpu_engine_installs_before_weights(self):
        prefix = f"{PREFIX}/models/{CPU_MODEL}"

        def install_runtime(model):
            model.cli.parent.mkdir(parents=True)
            model.cli.touch()
            model.python.parent.mkdir(parents=True)
            model.python.touch()
            model.marker.write_text(REVISION)

        def finish_weights(model, name):
            (model.path / name).write_bytes(b"fixture")

        with patch.dict(os.environ, {"PVS_DATA_DIR": str(self.root)}), \
                patch("backend.sfx.compatible", return_value=True):
            client = TestClient(create_app(), base_url="http://127.0.0.1:8000")
        self.addCleanup(client.close)
        headers = {"x-studio-token": client.get("/api/status").json()["token"]}
        consent = {"license_accepted": True}

        def wait_for_state(state):
            for _ in range(100):
                model = next(m for m in client.get(f"{PREFIX}/models").json() if m["id"] == CPU_MODEL)
                if model["job"]["state"] == state:
                    return model
                time.sleep(0.01)
            self.fail(f"The CPU model did not reach {state}.")

        with patch.object(SfxProvisioner, "install_runtime", autospec=True, side_effect=install_runtime), \
                patch.object(SfxProvisioner, "_download", autospec=True, side_effect=finish_weights) as download, \
                patch("backend.sfx.shutil.disk_usage") as disk:
            disk.return_value.free = 20_000_000_000
            denied = client.post(f"{prefix}/install", headers=headers, json=consent)
            self.assertEqual(denied.status_code, 409)
            self.assertIn("engine first", denied.json()["detail"])
            self.assertEqual(client.post(f"{prefix}/runtime", headers=headers).status_code, 202)
            runtime_only = wait_for_state("done")
            self.assertTrue(runtime_only["engine_installed"])
            self.assertFalse(runtime_only["ready"])
            download.assert_not_called()
            self.assertEqual(client.post(f"{prefix}/install", headers=headers, json=consent).status_code, 202)
            self.assertTrue(wait_for_state("done")["ready"])
            self.assertEqual(download.call_count, 3)
            self.assertEqual(client.delete(f"{prefix}?confirmed=true", headers=headers).status_code, 200)
            removed = wait_for_state("idle")
            self.assertTrue(removed["engine_installed"])
            self.assertFalse(removed["ready"])

    def test_cpu_jobs_dispatch_to_litert_and_keep_the_selected_model_id(self):
        with patch.object(SfxProvisioner, "status", return_value={"ready": True, "job": {"state": "done"}}), \
                patch.object(SfxProvisioner, "generate", autospec=True,
                             side_effect=lambda model, *args: self.write_audio(*args)) as generate:
            response = self.client.post(f"{PREFIX}/jobs", headers=self.headers,
                                        json={"model_id": CPU_MODEL, "prompt": "Door latch", "duration": 1})
            self.assertEqual(response.status_code, 202)
            done = self.wait(response.json()["id"])
        self.assertEqual(done["output"]["model_id"], CPU_MODEL)
        self.assertEqual(generate.call_args.args[0].engine, "LiteRT CPU")

    def test_output_isolated_from_speech_history_and_downloadable(self):
        speech = Storage(self.root)
        voice_id = uuid4().hex
        speech.put("history", {"id": voice_id, "text": "آزمایش گفتار"})
        with patch.object(SfxProvisioner, "status", return_value={"ready": True, "job": {"state": "done"}}), \
                patch.object(SfxProvisioner, "generate", side_effect=self.write_audio):
            response = self.client.post(f"{PREFIX}/jobs", headers=self.headers,
                                        json={"prompt": "Footsteps", "duration": 1, "seed": 12, "project_id": "test"})
            self.assertEqual(response.status_code, 202)
            key = response.json()["id"]
            self.assertEqual(self.wait(key)["state"], "completed")
        outputs = self.client.get(f"{PREFIX}/outputs").json()
        self.assertEqual([(item["id"], item["project_id"], item["seed"]) for item in outputs], [(key, "test", 12)])
        wave_response = self.client.get(f"{PREFIX}/outputs/{key}/audio?download=true")
        self.assertTrue(wave_response.content.startswith(b"RIFF"))
        self.assertIn("attachment", wave_response.headers["content-disposition"])
        self.assertEqual(self.client.delete(f"{PREFIX}/outputs/{key}", headers=self.headers).status_code, 400)
        self.assertEqual(self.client.delete(f"{PREFIX}/outputs/{key}?confirmed=true", headers=self.headers).status_code, 200)
        self.assertEqual(self.client.get(f"{PREFIX}/outputs").json(), [])
        self.assertEqual(speech.get("history", voice_id)["text"], "آزمایش گفتار")

    def test_latest_output_changes_only_after_success_and_keeps_history(self):
        release = threading.Event()

        def render(data, path, cancelled, log):
            if data["prompt"] == "Second effect" and not release.wait(2):
                raise RuntimeError("The test did not release the second render.")
            self.write_audio(data, path, cancelled, log)

        def latest():
            return self.client.get("/api/status").json()["sfx"]["latest_output"]

        with patch.object(SfxProvisioner, "status", return_value={"ready": True, "job": {"state": "done"}}), \
                patch.object(SfxProvisioner, "generate", side_effect=render):
            self.assertIsNone(latest())
            first = self.client.post(f"{PREFIX}/jobs", headers=self.headers,
                                     json={"prompt": "First effect", "duration": 1}).json()["id"]
            self.assertEqual(self.wait(first)["state"], "completed")
            self.assertEqual(latest()["id"], first)

            second = self.client.post(f"{PREFIX}/jobs", headers=self.headers,
                                      json={"prompt": "Second effect", "duration": 1}).json()["id"]
            try:
                self.assertEqual(self.status(second)["state"], "running")
                self.assertEqual(latest()["id"], first)
            finally:
                release.set()
            self.assertEqual(self.wait(second)["state"], "completed")
            self.assertEqual(latest()["id"], second)

        outputs = self.client.get(f"{PREFIX}/outputs").json()
        self.assertEqual([item["id"] for item in outputs], [second, first])
        self.assertEqual(self.client.delete(f"{PREFIX}/outputs/{second}?confirmed=true",
                                            headers=self.headers).status_code, 200)
        self.assertEqual(latest()["id"], first)

    def test_clear_history_is_scoped_to_the_requested_audio_type(self):
        speech = Storage(self.root)
        effects = Storage(self.root / "sfx")
        key = uuid4().hex
        speech_audio = speech.path / "output" / f"{key}.wav"
        effect_audio = effects.path / "output" / f"{key}.wav"
        speech.put("history", {"id": key, "text": "آزمایش گفتار"})
        speech_audio.write_bytes(b"speech")
        effects.put("output", {"id": key, "prompt": "Door latch"})
        effects.put("jobs", {"id": key, "state": "completed", "output": {"id": key}})
        effect_audio.write_bytes(b"effect")

        route = f"{PREFIX}/outputs"
        self.assertEqual(self.client.delete(f"{route}?confirmed=true").status_code, 403)
        self.assertEqual(self.client.delete(route, headers=self.headers).status_code, 400)
        self.assertTrue(effect_audio.is_file())

        self.assertEqual(self.client.delete(f"{route}?confirmed=true", headers=self.headers).json(),
                         {"deleted": 1, "failed": 0})
        self.assertFalse(effect_audio.exists())
        self.assertEqual(self.client.get(f"{PREFIX}/jobs/{key}").status_code, 404)
        self.assertEqual(speech_audio.read_bytes(), b"speech")
        self.assertEqual(len(self.client.get("/api/history").json()), 1)

        effects.put("output", {"id": key, "prompt": "Door latch"})
        effect_audio.write_bytes(b"effect")
        self.assertEqual(self.client.delete("/api/history", headers=self.headers).json(),
                         {"deleted": 1, "failed": 0})
        self.assertFalse(speech_audio.exists())
        self.assertEqual(effect_audio.read_bytes(), b"effect")
        self.assertEqual(len(self.client.get(route).json()), 1)

    def test_cancel_releases_generation_lock_and_cleans_partial_output(self):
        entered = threading.Event()

        def run_until_cancelled(data, path, cancelled, log):
            path.write_bytes(b"partial")
            entered.set()
            if cancelled.wait(2):
                raise Cancelled
            raise RuntimeError("The test did not cancel the job.")

        with patch.object(SfxProvisioner, "status", return_value={"ready": True, "job": {"state": "done"}}), \
                patch.object(SfxProvisioner, "generate", side_effect=run_until_cancelled):
            request = {"prompt": "Rain on glass", "duration": 3}
            response = self.client.post(f"{PREFIX}/jobs", headers=self.headers, json=request)
            key = response.json()["id"]
            self.assertTrue(entered.wait(1))
            self.assertEqual(self.client.post(f"{PREFIX}/jobs", headers=self.headers, json=request).status_code, 409)
            blocked = self.client.post("/api/generate", json={"text": "سلام"}, headers=self.headers)
            self.assertIn("sound effect", blocked.json()["detail"])
            self.assertEqual(self.client.post(f"{PREFIX}/jobs/{key}/cancel", headers=self.headers).status_code, 200)
            self.assertEqual(self.wait(key)["state"], "cancelled")
        self.assertFalse(any((self.root / "sfx" / "tmp").glob("*.wav")))
        self.assertEqual(self.client.get(f"{PREFIX}/outputs").json(), [])
        self.assertNotIn("sound effect", self.client.post("/api/generate", json={"text": "سلام"},
                                                         headers=self.headers).json()["detail"])
