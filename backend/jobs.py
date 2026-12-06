import json
import multiprocessing
import os
import sqlite3
import subprocess
import threading
import time
import wave
from datetime import datetime, timezone
from uuid import uuid4

from .inference import worker
from .runtime import ENGINE_PYTHON


class Generator:
    def __init__(self, model, storage, omni=None):
        self.model = model
        self.omni = omni or {}
        self.storage = storage
        self.context = multiprocessing.get_context("spawn")
        self.lock = threading.RLock()
        self.process = None
        self.omni_process = None
        self.connection = None
        self.device = None
        self.job = {"state": "idle"}
        self.active = None

    def start(self, data, check=False):
        with self.lock:
            if self.active:
                raise RuntimeError("Generation is already running.")
            device = data.pop("device")
            omni = self.omni.get(data.get("model_id"))
            if omni:
                return self._start_omni(omni, data, check)
            if self.device != device or not self.process or not self.process.is_alive():
                self._unload()
                self.connection, child = self.context.Pipe()
                self.process = self.context.Process(target=worker, args=(child, str(self.model.path), device), daemon=True)
                # The web and model environments have different Starlette requirements.
                multiprocessing.set_executable(str(ENGINE_PYTHON))
                self.process.start()
                child.close()
                self.device = device
            key = uuid4().hex
            temporary = self.storage.path / "tmp" / f"{key}.wav"
            self.active = key
            self.job = {"state": "running", "started": time.time(), "device": device, "id": key,
                        "model_id": data.get("model_id", "chatterbox"), "testing": check}
            threading.Thread(target=self._run, args=(self.connection, key, device, temporary, data, check), daemon=True).start()
            return self.job

    def _start_omni(self, omni, data, check):
        self._unload()
        key = uuid4().hex
        temporary = self.storage.path / "tmp" / f"{key}.wav"
        request = temporary.with_suffix(".json")
        log = temporary.with_suffix(".log")
        paths = (request, log, temporary, temporary.with_suffix(".metrics.json"))
        try:
            request.write_text(json.dumps({
                "text": "سلام، این یک آزمایش صداست." if check else data["spoken_text"],
                "options": data.get("options", {}),
                "reference": data.get("reference"), "reference_text": data.get("reference_text"),
                "benchmark": check,
            }, ensure_ascii=False), encoding="utf-8")
            command = omni.command(request, temporary)
            started = time.monotonic()
            with log.open("wb") as stream:
                self.omni_process = subprocess.Popen(
                    command, stdin=subprocess.DEVNULL, stdout=stream, stderr=subprocess.STDOUT,
                    creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
                )
        except (OSError, RuntimeError) as error:
            for path in paths:
                path.unlink(missing_ok=True)
            raise RuntimeError(f"Unable to start OmniVoice: {error}") from error
        self.device = omni.device
        self.active = key
        self.job = {"state": "running", "started": time.time(), "device": self.device,
                    "id": key, "model_id": data["model_id"], "testing": check}
        threading.Thread(target=self._run_omni, args=(self.omni_process, key, self.device, paths, data, check, started),
                         daemon=True).start()
        return self.job

    def _run_omni(self, process, key, device, paths, data, check, started):
        _, log, temporary, metrics_path = paths
        try:
            if process.wait(timeout=900) != 0:
                with log.open("rb") as stream:
                    stream.seek(max(0, log.stat().st_size - 1200))
                    detail = stream.read().decode("utf-8", errors="replace").strip()
                raise RuntimeError(detail or "The OmniVoice process exited without producing speech.")
            with wave.open(str(temporary), "rb") as audio:
                duration = audio.getnframes() / audio.getframerate()
            with self.lock:
                if self.active != key:
                    return
                if check and (signature := data.get("benchmark_signature")) and duration > 0:
                    measurement = {"id": data["model_id"], "signature": signature,
                                   "elapsed": time.monotonic() - started, "duration": duration}
                    try:
                        metrics = json.loads(metrics_path.read_text(encoding="utf-8"))
                        for field in ("peak_rss_bytes", "peak_gpu_bytes", "gpu_budget_bytes"):
                            value = metrics.get(field) if isinstance(metrics, dict) else None
                            if type(value) is int and value > 0:
                                measurement[field] = value
                    except (OSError, ValueError):
                        pass
                    try:
                        self.storage.put("model_benchmarks", measurement)
                    except (OSError, sqlite3.Error):
                        pass
                self._finish(key, device, temporary, data, check, {"duration": duration}, started)
                self.omni_process = None
                self.device = None
        except Exception as error:
            with self.lock:
                if self.active == key:
                    self._unload()
                    self.active = None
                    self.job = {"state": "error", "id": key, "model_id": data["model_id"], "error": str(error)}
        finally:
            for path in paths:
                path.unlink(missing_ok=True)

    def _finish(self, key, device, temporary, data, check, result, started):
        model_id = data.get("model_id", "chatterbox")
        if check:
            self.job = {"state": "done", "id": key, "checked": True, "device": device, "model_id": model_id}
        else:
            output = self.storage.path / "output" / f"{key}.wav"
            temporary.replace(output)
            try:
                item = self.storage.put("history", {
                    "id": key, "text": data["text"], "voice_id": data.get("voice_id"),
                    "voice": data.get("voice"), "options": data["options"], "model_id": model_id,
                    "model": data.get("model_version", "2.5"), "device": device,
                    "created": datetime.now(timezone.utc).isoformat(),
                    "elapsed": time.monotonic() - started, **result,
                })
            except Exception:
                output.unlink(missing_ok=True)
                raise
            self.job = {"state": "done", "id": key, "item": item, "model_id": model_id}
        self.active = None

    def _run(self, connection, key, device, temporary, data, check):
        started = time.monotonic()
        try:
            connection.send({**data, "output": str(temporary), "check": check})
            result = connection.recv()
            with self.lock:
                if self.active != key:
                    return
                if "error" in result:
                    self._unload()
                    self.job = {"state": "error", "id": key, "model_id": data.get("model_id", "chatterbox"),
                                "error": result["error"]}
                    self.active = None
                else:
                    self._finish(key, device, temporary, data, check, result, started)
        except Exception as error:
            with self.lock:
                if self.active == key:
                    self.active = None
                    self._unload()
                    self.job = {"state": "error", "id": key, "model_id": data.get("model_id", "chatterbox"),
                                "error": str(error) or "The inference worker exited."}
        finally:
            temporary.unlink(missing_ok=True)

    def _unload(self):
        if self.omni_process:
            if self.omni_process.poll() is None:
                self.omni_process.terminate()
                try:
                    self.omni_process.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    self.omni_process.kill()
                    self.omni_process.wait()
            self.omni_process = None
        if self.process:
            if self.process.is_alive():
                self.process.terminate()
                self.process.join(3)
                if self.process.is_alive():
                    self.process.kill()
                    self.process.join()
            else:
                self.process.join()
            self.process.close()
            self.process = None
        if self.connection:
            self.connection.close()
            self.connection = None
        self.device = None

    def stop(self):
        with self.lock:
            if self.active:
                self.job = {"state": "cancelled", "id": self.active}
            self.active = None
            self._unload()
            return self.job
