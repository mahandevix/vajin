import hashlib
import io
import json
import os
import sys
import tempfile
import time
import unittest
import wave
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
from uuid import uuid4

from fastapi.testclient import TestClient

from backend.app import create_app
from backend.hardware import GIB
from backend.jobs import Generator
from backend.omnivoice import PACKAGES, SPEECH_TAGS, SYSTEM_DISK_RESERVE, OmniProvisioner, preserve_speech_tags, recommended_package
from backend.omnivoice_worker import synthesize
from backend.storage import Storage

LIGHT = "omnivoice-onnx-int4"
OFFICIAL = "omnivoice"
MLX = "omnivoice-mlx-int4"


class OmniVoiceTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, {"PVS_DATA_DIR": str(self.root)}))
        self.runtime = SimpleNamespace(job={"state": "missing", "devices": ["cpu"]})
        self.enterContext(patch("backend.app.Runtime", return_value=self.runtime))
        self.network = self.enterContext(patch("backend.omnivoice.urlopen", side_effect=AssertionError("network used")))
        self.client = TestClient(create_app(), base_url="http://127.0.0.1:8000")
        self.addCleanup(self.client.close)
        self.headers = {"x-studio-token": self.status()["token"]}
        self.storage = Storage(self.root)

    def status(self):
        return self.client.get("/api/status").json()

    def test_setup_lists_only_current_engines_and_does_not_download(self):
        self.assertEqual([model["id"] for model in self.status()["models"]], ["chatterbox", *PACKAGES])
        self.assertEqual(self.status()["startup_page"], "setup")
        self.network.assert_not_called()

    def test_speech_tags_are_advertised_only_by_omnivoice_and_survive_preprocessing(self):
        chatterbox, *omni = self.status()["models"]
        self.assertNotIn("speech_tags", chatterbox)
        self.assertEqual(len(SPEECH_TAGS), 13)
        for model in omni:
            self.assertEqual(model["speech_tags"], list(SPEECH_TAGS))
        self.assertEqual(preserve_speech_tags("text " + " ".join(SPEECH_TAGS), str.upper),
                         "TEXT " + " ".join(SPEECH_TAGS))

    def test_install_dispatches_only_after_request(self):
        with patch.object(OmniProvisioner, "start", autospec=True) as start:
            result = self.client.post(f"/api/models/{LIGHT}/install", headers=self.headers, json={})
        self.assertEqual(result.status_code, 200)
        self.assertEqual(start.call_args.args[0].variant, "ONNX INT4")
        self.assertEqual(start.call_args.args[1:], ("install", None))

    def test_clone_requires_transcript_and_passes_through_persian_tags(self):
        voice = uuid4().hex
        self.storage.put("voices", {"id": voice, "name": "مرجع"})
        self.storage.put("pronunciations", {"id": "sigh", "word": "sigh", "pronunciation": "سای"})
        model_status = {
            "ready": True, "supported": True, "required_bytes": 1, "free_bytes": 2, "memory_bytes": 1,
            "job": {"state": "done"},
        }
        with patch.object(OmniProvisioner, "status", return_value=model_status), \
                patch.object(Generator, "start", return_value={"state": "running"}) as generate:
            payload = {"text": "سلام [sigh]", "voice_id": voice, "omni_options": {"num_step": 16, "speed": 0.9}}
            self.assertEqual(self.status()["active_model"], LIGHT)
            response = self.client.post("/api/generate", headers=self.headers, json=payload)
            self.assertEqual(response.status_code, 422)
            self.assertEqual(response.json()["detail"]["code"], "reference_text_required")
            generate.assert_not_called()
            self.assertEqual(self.client.put(f"/api/voices/{voice}", headers=self.headers,
                                             json={"name": "مرجع", "reference_text": "  صدای نمونه  "}).status_code, 200)
            self.client.put(f"/api/voices/{voice}", headers=self.headers, json={"name": "مرجع ویرایش‌شده"}).raise_for_status()
            reopened = TestClient(create_app(), base_url="http://127.0.0.1:8000")
            self.addCleanup(reopened.close)
            saved = next(item for item in reopened.get("/api/voices").json() if item["id"] == voice)
            self.assertEqual(saved["reference_text"], "صدای نمونه")
            for text in ("سلام [sigh]", "سلام دوباره [sigh]"):
                payload["text"] = text
                response = self.client.post("/api/generate", headers=self.headers, json=payload)
                self.assertEqual(response.status_code, 200)
                job = generate.call_args.args[0]
                self.assertEqual(job["spoken_text"], text)
                self.assertEqual(job["reference_text"], "صدای نمونه")
                self.assertEqual(job["options"]["num_step"], 16)

    def test_upload_saves_transcript_with_reference_voice(self):
        audio = io.BytesIO()
        with wave.open(audio, "wb") as stream:
            stream.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
            stream.writeframes(bytes((0, 16, 0, 240)) * 20_000)
        self.runtime.job["state"] = "ready"
        response = self.client.post("/api/voices", headers=self.headers,
                                    data={"name": "صدای نمونه", "consent": "true", "reference_text": " این یک متن آزمایشی است. "},
                                    files={"audio": ("sample.wav", audio.getvalue(), "audio/wav")})
        self.assertEqual(response.status_code, 200, response.text)
        voice = response.json()
        self.assertEqual(voice["reference_text"], "این یک متن آزمایشی است.")
        self.assertEqual(self.client.get("/api/voices").json(), [voice])
        self.assertEqual(self.client.put(f"/api/voices/{voice['id']}", headers=self.headers,
                                         json={"name": voice["name"], "reference_text": ""}).json()["reference_text"], "")

    def test_deletion_is_targeted_and_leaves_existing_fish_data(self):
        path = self.root / "models"
        legacy = path / "fish-s2-pro"
        legacy.mkdir()
        (legacy / "old.gguf").touch()
        weight = path / LIGHT / "lm.onnx"
        other = path / OFFICIAL / "model.safetensors"
        weight.touch()
        other.touch()
        response = self.client.delete(f"/api/models/{LIGHT}?confirmed=true", headers=self.headers)
        self.assertEqual(response.status_code, 200)
        self.assertFalse(weight.exists())
        self.assertTrue(other.exists())
        self.assertTrue((legacy / "old.gguf").exists())

    def test_recommendation_uses_memory_platform_and_disk(self):
        light = dict(id=LIGHT, supported=True, ready=False, required_bytes=2, free_bytes=8, memory_bytes=6 * GIB)
        full = dict(light, id=OFFICIAL, required_bytes=7, memory_bytes=12 * GIB, processing_device="mps")
        for ram, models, expected in (
            (8, [light, full], None), (10, [light, full], LIGHT), (16, [light, full], OFFICIAL),
            (16, [light, dict(full, supported=False)], LIGHT),
            (16, [light, dict(full, processing_device="cpu")], LIGHT),
            (16, [light, dict(full, free_bytes=3)], LIGHT),
        ):
            self.assertEqual(recommended_package({"memory_bytes": ram * GIB}, models), expected)

    def test_mlx_recommendation_reserves_memory_and_prefers_precision(self):
        packages = [
            {"id": model_id, "memory_bytes": estimate * GIB, "supported": True,
             "ready": False, "required_bytes": size, "free_bytes": 4 * GIB}
            for model_id, (_, _, size, estimate) in PACKAGES.items() if model_id.startswith("omnivoice-mlx")
        ]
        for ram, expected in (
            (16 * GIB - 1, None),
            (16 * GIB, "omnivoice-mlx-bf16"),
            (20 * GIB - 1, "omnivoice-mlx-bf16"),
            (20 * GIB, "omnivoice-mlx-fp32"),
        ):
            with self.subTest(ram=ram):
                self.assertEqual(recommended_package({"memory_bytes": ram}, list(reversed(packages))), expected)
        for package in packages:
            package["free_bytes"] = 400_000_000
        self.assertEqual(recommended_package({"memory_bytes": 16 * GIB}, packages), MLX)
        self.assertIsNone(recommended_package({"memory_bytes": None}, packages))

    def test_recommendation_respects_live_system_limits(self):
        required = 2 * GIB
        full = dict(id=MLX, supported=True, ready=False, processing_device="mlx",
                    memory_bytes=12 * GIB, required_bytes=required, free_bytes=required + SYSTEM_DISK_RESERVE)
        hardware = dict(memory_bytes=16 * GIB, memory_pressure="normal", metal_supported=True,
                        system_disk_free_bytes=required + SYSTEM_DISK_RESERVE, shares_system_disk=True)
        self.assertEqual(recommended_package(hardware, [full]), MLX)
        for override in (
            {"memory_pressure": "warning"}, {"memory_pressure": "critical"}, {"metal_supported": False},
            {"available_memory_bytes": 11 * GIB}, {"system_disk_free_bytes": SYSTEM_DISK_RESERVE - 1},
        ):
            with self.subTest(override=override):
                self.assertIsNone(recommended_package({**hardware, **override}, [full]))
        nearly_full = dict(full, free_bytes=required + SYSTEM_DISK_RESERVE - 1)
        self.assertIsNone(recommended_package(hardware, [nearly_full]))
        self.assertEqual(recommended_package(hardware, [dict(nearly_full, ready=True)]), MLX)
        self.assertEqual(recommended_package(dict(hardware, shares_system_disk=False),
                                             [dict(full, free_bytes=required)]), MLX)

    def test_recommendation_orders_by_local_test_and_rejects_high_memory(self):
        hardware = {"memory_bytes": 16 * GIB, "memory_pressure": "normal"}
        light = dict(id=MLX, supported=True, ready=True, memory_bytes=12 * GIB)
        full = dict(light, id="omnivoice-mlx-bf16")
        self.assertEqual(recommended_package(hardware, [light, full]), full["id"])
        light["benchmark"] = {"elapsed": 0.8, "duration": 1.0, "peak_gpu_bytes": GIB, "gpu_budget_bytes": 2 * GIB}
        self.assertEqual(recommended_package(hardware, [light, full]), MLX)
        light["benchmark"]["peak_gpu_bytes"] = 3 * GIB
        self.assertEqual(recommended_package(hardware, [light, full]), full["id"])
        light["benchmark"] = {"elapsed": 0.8, "duration": 1.0, "peak_rss_bytes": 13 * GIB}
        self.assertEqual(recommended_package(hardware, [light, full]), full["id"])
        light["benchmark"] = {"elapsed": 1.1, "duration": 1.0}
        self.assertIsNone(recommended_package(hardware, [light]))

    def test_status_uses_measurements_only_for_current_runtime(self):
        variant = OmniProvisioner(self.root / "probe", LIGHT, self.root / "omnivoice-runtimes")
        variant.environment.mkdir(parents=True)
        variant.runtime_marker.touch()
        hardware = {"system": "Darwin", "memory_bytes": 16 * GIB, "architecture": "arm64"}
        measurement = dict(id=LIGHT, elapsed=0.8, duration=1.0, signature=[
            1, variant.revision, variant.device, variant.runtime_marker.stat().st_mtime_ns, hardware,
        ])
        self.storage.put("model_benchmarks", measurement)
        ready = {"ready": True, "supported": True, "required_bytes": 1, "free_bytes": 2,
                 "memory_bytes": 6 * GIB, "job": {"state": "done"}}
        with (
            patch("backend.app.detect_hardware", return_value=hardware),
            patch("backend.app.recommendation_limits", return_value={}),
            patch.object(OmniProvisioner, "status", return_value=ready),
        ):
            client = TestClient(create_app(), base_url="http://127.0.0.1:8000")
            self.addCleanup(client.close)

            def model():
                return next(item for item in client.get("/api/status").json()["models"] if item["id"] == LIGHT)

            self.assertEqual(model()["benchmark"], {"elapsed": 0.8, "duration": 1.0})
            os.utime(variant.runtime_marker, ns=(1, 1))
            self.assertNotIn("benchmark", model())

    def test_mlx_hardware_detection_and_setup_recommendation(self):
        for system, machine, macos, supported in (
            ("Darwin", "arm64", "14.0", True),
            ("Darwin", "arm64", "13.6", False),
            ("Darwin", "x86_64", "14.0", False),
            ("Linux", "aarch64", "", False),
            ("Windows", "arm64", "", False),
        ):
            with (
                patch("backend.omnivoice.platform.system", return_value=system),
                patch("backend.omnivoice.platform.machine", return_value=machine),
                patch("backend.omnivoice.platform.mac_ver", return_value=(macos, (), "")),
            ):
                package = OmniProvisioner(self.root / "mlx-package", MLX, self.root / "runtimes")
            status = dict(package.status(), id=MLX, free_bytes=20 * GIB)
            self.assertEqual(status["supported"], supported, (system, machine, macos))
            self.assertEqual(status["runtime"], "mlx")
            self.assertGreater(status["download_bytes"], 1_000_000_000)
            self.assertEqual(recommended_package({"memory_bytes": 16 * GIB}, [status]),
                             MLX if supported else None)
            self.assertIsNone(recommended_package({"memory_bytes": 8 * GIB}, [status]))
            self.assertIsNone(recommended_package({"memory_bytes": 16 * GIB}, [dict(status, free_bytes=1)]))
        self.network.assert_not_called()

    def test_mlx_setup_uses_shared_isolated_environment_and_pinned_local_files(self):
        runtimes = self.root / "omnivoice-runtimes"
        light = OmniProvisioner(self.root / "models" / MLX, MLX, runtimes)
        full = OmniProvisioner(self.root / "models" / "omnivoice-mlx-fp32", "omnivoice-mlx-fp32", runtimes)
        torch = OmniProvisioner(self.root / "torch", OFFICIAL, runtimes)
        self.assertEqual(light.environment, full.environment)
        self.assertNotEqual(light.environment, torch.environment)
        self.assertIn("mlx_manifest.json", light.artifacts)
        self.assertIn("audio_tokenizer/model.safetensors", light.artifacts)
        self.assertIn(light.revision, light.artifact_url("model.safetensors"))
        self.assertEqual(full.command("request.json", "output.wav")[-5:],
                         ["mlx", "mlx", "request.json", "output.wav", "float32"])
        with patch.object(light, "run_setup") as run:
            light.prepare_files()
            run.assert_not_called()
            light.environment.mkdir(parents=True)
            light.job = {"state": "install"}
            light.prepare_files()
        self.assertTrue(any("OmniVoice-MLX/archive/" in arg for call in run.call_args_list for arg in call.args[0]))
        (light.path / "model.safetensors").touch()
        (full.path / "model.safetensors").touch()
        response = self.client.delete(f"/api/models/{MLX}?confirmed=true", headers=self.headers)
        self.assertEqual(response.status_code, 200)
        self.assertFalse((light.path / "model.safetensors").exists())
        self.assertTrue((full.path / "model.safetensors").exists())
        self.assertTrue(light.runtime_marker.exists())
        self.network.assert_not_called()

    def test_mlx_worker_forwards_farsi_reference_controls_and_seed(self):
        from numpy import random

        wav = [0.1, 0.2]
        model = SimpleNamespace(generate=Mock(return_value=[wav]), sampling_rate=24_000)
        loader = Mock(return_value=model)
        mx = SimpleNamespace(set_default_device=Mock(), gpu=object())
        torch = SimpleNamespace(set_num_threads=Mock(), manual_seed=Mock())
        modules = {"torch": torch, "mlx": SimpleNamespace(core=mx), "mlx.core": mx,
                   "omnivoice.mlx": SimpleNamespace(OmniVoiceMLX=SimpleNamespace(from_pretrained=loader))}
        with patch.dict(sys.modules, modules), patch.object(random, "seed") as seed, patch.dict(os.environ):
            result = synthesize(self.root, "mlx", "mlx", {
                "text": "سلام [sigh]", "reference": "reference.wav", "reference_text": "متن مرجع",
                "options": {"seed": 17, "num_step": 24, "speed": 0.9, "guidance_scale": 2.5},
            }, "bfloat16")
            self.assertEqual(os.environ["HF_HUB_OFFLINE"], "1")
        self.assertEqual(result, (wav, 24_000))
        mx.set_default_device.assert_called_once_with(mx.gpu)
        loader.assert_called_once_with(str(self.root), dtype="bfloat16", audio_tokenizer_device="cpu", load_asr=False)
        model.generate.assert_called_once_with(text="سلام [sigh]", language="fa", ref_audio="reference.wav",
                                               ref_text="متن مرجع", num_step=24, speed=0.9, guidance_scale=2.5)
        seed.assert_called_once_with(17)
        torch.manual_seed.assert_called_once_with(17)

    def test_pinned_metadata_supports_git_blobs_and_nested_manual_import(self):
        variant = OmniProvisioner(self.root / "sample", LIGHT, self.root / "runtimes")
        files = {name: name.encode() for name in variant.artifacts}
        rows = [{"path": f"int4/{name}", "size": len(data),
                 "oid": hashlib.sha1(f"blob {len(data)}\0".encode() + data).hexdigest()}
                for name, data in files.items()]
        with patch("backend.omnivoice.urlopen", return_value=io.BytesIO(json.dumps(rows).encode())):
            variant.fetch_metadata()
        imported = self.root / "manual"
        for name, data in files.items():
            source_path = imported / name
            source_path.parent.mkdir(parents=True, exist_ok=True)
            source_path.write_bytes(data)
            (variant.path / name).parent.mkdir(parents=True, exist_ok=True)
            variant._import(imported, name)
        variant.validate()
        self.assertTrue(all(variant.verified(name) for name in variant.artifacts))
        self.assertFalse(variant.status()["ready"])  # Runtime is deliberately absent.
        variant.remove()
        self.assertFalse((variant.path / "ov_frontend" / "lang_map.py").exists())

    def test_worker_process_saves_audio_and_forwards_generation_options(self):
        worker = """
import json, sys, wave
from pathlib import Path
request, output = sys.argv[1:]
body = json.loads(Path(request).read_text(encoding="utf-8"))
assert body["text"] == "سلام [laughter]"
assert body["options"]["num_step"] == 16
assert body["reference_text"] == "متن مرجع"
with wave.open(output, "wb") as file:
    file.setparams((1, 2, 24000, 0, "NONE", "not compressed"))
    file.writeframes(b"\\x00\\x10" * 12000)
"""
        engine = SimpleNamespace(device="cpu", command=lambda request, output: [sys.executable, "-c", worker, str(request), str(output)])
        generator = Generator(None, self.storage, {LIGHT: engine})
        self.addCleanup(generator.stop)
        job = generator.start({
            "text": "سلام [laughter]", "spoken_text": "سلام [laughter]", "options": {"num_step": 16},
            "model_id": LIGHT, "device": "cpu", "reference_text": "متن مرجع",
        })
        deadline = time.monotonic() + 5
        while generator.active and time.monotonic() < deadline:
            time.sleep(.01)
        self.assertEqual(generator.job["state"], "done", generator.job)
        self.assertEqual(self.storage.get("history", job["id"])["duration"], .5)

    def test_omni_setup_test_records_metrics_without_history(self):
        worker = """
import json, sys, wave
from pathlib import Path
request, output = map(Path, sys.argv[1:])
assert json.loads(request.read_text(encoding="utf-8"))["benchmark"]
with wave.open(str(output), "wb") as file:
    file.setparams((1, 2, 24000, 0, "NONE", "not compressed"))
    file.writeframes(b"\\x00\\x10" * 12000)
output.with_suffix(".metrics.json").write_text(json.dumps({"peak_rss_bytes": 400}), encoding="utf-8")
"""
        engine = SimpleNamespace(device="cpu", command=lambda request, output: [sys.executable, "-c", worker, str(request), str(output)])
        generator = Generator(None, self.storage, {LIGHT: engine})
        self.addCleanup(generator.stop)
        generator.start({"model_id": LIGHT, "device": "cpu", "benchmark_signature": ["test"]}, check=True)
        deadline = time.monotonic() + 5
        while generator.active and time.monotonic() < deadline:
            time.sleep(.01)
        self.assertTrue(generator.job.get("checked"), generator.job)
        result = self.storage.get("model_benchmarks", LIGHT)
        self.assertEqual(result["signature"], ["test"])
        self.assertEqual(result["duration"], .5)
        self.assertEqual(result["peak_rss_bytes"], 400)
        self.assertGreater(result["elapsed"], 0)
        self.assertEqual(self.storage.list("history"), [])
