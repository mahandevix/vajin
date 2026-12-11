"""Experimental local sound effects using upstream MLX and LiteRT runtimes."""
import os
import platform
import secrets
import shutil
import signal
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import wave
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Annotated, Literal
from urllib.request import urlopen
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field, StrictInt, StringConstraints

from .models import Cancelled, Provisioner
from .storage import Storage

MODEL = "sa3-mlx"
CPU_MODEL = "sa3-cpu"
SfxModelId = Literal[MODEL, CPU_MODEL]
REVISION = "4007b6f2987bcb760626c2b4ae3e3541753984e9"
SOURCE = f"https://codeload.github.com/Stability-AI/stable-audio-3/tar.gz/{REVISION}"
WEIGHT_REVISION = "30cb2644da54bfa63275d1bc7f1fa67fc718680f"
LICENSE_URL = "https://huggingface.co/stabilityai/stable-audio-3-optimized"
ARTIFACTS = {
    "dit_sm-sfx_f16.npz": (919_193_814, "7e702d2640699a57fe436ca975fda16832040ba568c1e092c2ae826987558118"),
    "same_s_decoder_f32.npz": (218_090_820, "909928a8e6937c1ebe6ac4b729f0462bd3773704a11ea18278e42671dc69bfe4"),
    "t5gemma_f16.npz": (567_000_000, "8deb20489f36d9aec539f26c9c67321f99bc5fe300d470435ed6e76be4f16bbd"),
}
CPU_ARTIFACTS = {
    "sa3-sm-sfx/dit_w8a8.tflite": (539_350_360, "d3f99409f446eff9a625768ba2ee09a2347ea90c4897c1662fbcd8837fae3045"),
    "same-s/dec_w8a8.tflite": (94_092_016, "2fc31cdc42a54342233fb8c6da636565b1191d97002665e21812e981490434a6"),
    "t5gemma/encoder_fp16.tflite": (563_818_608, "8530d0b3e6b9b9dcf1239145c2a853fb749708eaddbb472ff8f0802b50059372"),
}
MAX_SECONDS = 30


class SelectionRequest(BaseModel):
    model_id: SfxModelId


def compatible(model_id, system, architecture):
    architecture = architecture.lower()
    if model_id == MODEL:
        return system == "Darwin" and architecture == "arm64"
    return (
        system == "Darwin" and architecture == "arm64"
        or system == "Windows" and architecture in {"amd64", "x86_64"}
        or system == "Linux" and architecture in {"aarch64", "arm64", "amd64", "x86_64"}
    )


class InstallRequest(BaseModel):
    license_accepted: Literal[True]


class JobRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    model_id: SfxModelId = MODEL
    prompt: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
    duration: Annotated[StrictInt, Field(ge=1, le=MAX_SECONDS)]
    seed: Annotated[StrictInt, Field(ge=0, le=4294967295)] | None = None
    project_id: Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9_-]{1,64}$")] | None = None


def run_process(command, *, cwd, env, cancelled, log, timeout):
    windows = os.name == "nt"
    options = {"creationflags": subprocess.CREATE_NO_WINDOW} if windows else {"start_new_session": True}
    with log.open("wb") as output:
        with subprocess.Popen(command, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                              stdout=output, stderr=subprocess.STDOUT, **options) as process:
            limit = time.monotonic() + timeout
            while process.poll() is None:
                if cancelled.wait(0.15) or time.monotonic() >= limit:
                    if windows:
                        # Stop pip/git children as well as the runtime on Windows.
                        try:
                            subprocess.run(["taskkill", "/F", "/T", "/PID", str(process.pid)],
                                           stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                           stderr=subprocess.DEVNULL, timeout=5,
                                           creationflags=subprocess.CREATE_NO_WINDOW)
                        except (OSError, subprocess.TimeoutExpired):
                            pass
                        if process.poll() is None:
                            process.kill()
                    else:
                        try:
                            os.killpg(process.pid, signal.SIGTERM)
                            process.wait(timeout=3)
                        except ProcessLookupError:
                            pass
                        except subprocess.TimeoutExpired:
                            try:
                                os.killpg(process.pid, signal.SIGKILL)
                            except ProcessLookupError:
                                pass
                    process.wait()
                    if cancelled.is_set():
                        raise Cancelled
                    raise RuntimeError("The operation timed out.")
            if cancelled.is_set():
                raise Cancelled
            if process.returncode:
                raise RuntimeError(f"The operation failed with exit code {process.returncode}. See {log.name}.")


class SfxProvisioner(Provisioner):
    name = "Stable Audio 3 Small SFX"
    version = WEIGHT_REVISION
    required_bytes = 3_000_000_000

    def __init__(self, base, model_id=MODEL):
        self.base = base
        self.id = model_id
        self.cpu = model_id == CPU_MODEL
        self.engine = "LiteRT CPU" if self.cpu else "MLX"
        runtime_dir = "tflite" if self.cpu else "mlx"
        manifest = CPU_ARTIFACTS if self.cpu else ARTIFACTS
        self.relative_weights = {Path(path).name: path for path in manifest}
        self.source = base / "source"
        self.runtime = self.source / "optimized" / runtime_dir
        self.runtime_weights = self.runtime / "models" / runtime_dir
        self.python = base / "venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        self.marker = base / "runtime-revision"
        self.cli = self.runtime / "scripts" / f"sa3_{runtime_dir}.py"
        self.supported = compatible(model_id, platform.system(), platform.machine())
        super().__init__(base / "weights", artifacts={
            Path(path).name: (LICENSE_URL, WEIGHT_REVISION, size, digest)
            for path, (size, digest) in manifest.items()
        }, manual_artifacts=set())

    def artifact_url(self, name):
        folder = "tflite" if self.cpu else "MLX"
        return f"{LICENSE_URL}/resolve/{WEIGHT_REVISION}/{folder}/{self.relative_weights[name]}"

    def status(self):
        value = super().status()
        engine_installed = self.runtime_ready()
        return {**value, "id": self.id, "engine": self.engine, "supported": self.supported,
                "experimental": True, "engine_installed": engine_installed,
                "ready": self.supported and value["ready"] and engine_installed and self.weights_linked(),
                "max_seconds": MAX_SECONDS, "license_url": LICENSE_URL,
                "runtime_revision": REVISION}

    def runtime_ready(self):
        try:
            return self.marker.read_text() == REVISION and self.python.is_file() and self.cli.is_file()
        except OSError:
            return False

    def weights_linked(self):
        return all(self.is_linked(self.path / name, self.runtime_weights / relative)
                   for name, relative in self.relative_weights.items())

    @staticmethod
    def is_linked(source, target):
        try:
            return source.samefile(target)
        except OSError:
            return False

    def environment(self, offline=False):
        env = os.environ.copy()
        for key in ("PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV"):
            env.pop(key, None)
        env.update(HF_HOME=str(self.base / "hf-cache"),
                   PIP_CACHE_DIR=str(self.base / "pip-cache"), PYTHONUTF8="1")
        if offline:
            env.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", HF_DATASETS_OFFLINE="1")
        return env

    def fetch_runtime(self):
        prefix = (f"stable-audio-3-{REVISION}", "optimized", self.runtime.name)
        with tempfile.TemporaryDirectory(dir=self.base) as directory:
            stage = Path(directory) / self.runtime.name
            with urlopen(SOURCE, timeout=15) as response, tarfile.open(fileobj=response, mode="r|gz") as archive:
                for member in archive:
                    if self.cancel.is_set():
                        raise Cancelled
                    parts = PurePosixPath(member.name).parts
                    if parts[:3] != prefix or not member.isfile():
                        continue
                    relative = parts[3:]
                    if not relative or any(part == ".." or "\\" in part or ":" in part for part in relative):
                        raise RuntimeError("The engine archive contains an invalid path.")
                    target = stage.joinpath(*relative)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with archive.extractfile(member) as reader, target.open("wb") as writer:
                        while block := reader.read(1024 * 1024):
                            if self.cancel.is_set():
                                raise Cancelled
                            writer.write(block)
            if not (stage / "scripts" / self.cli.name).is_file() or not (stage / "requirements.txt").is_file():
                raise RuntimeError("The expected engine files are missing from the source archive.")
            self.runtime.parent.mkdir(parents=True, exist_ok=True)
            if self.runtime.exists():
                shutil.rmtree(self.runtime)
            stage.replace(self.runtime)

    def install_runtime(self):
        self.source.mkdir(exist_ok=True)
        env = self.environment()
        log = self.base / "install.log"
        def execute(command):
            run_process(command, cwd=self.source, env=env, cancelled=self.cancel, log=log, timeout=600)

        self.job = {"state": "install", "phase": "runtime"}
        self.marker.unlink(missing_ok=True)
        self.fetch_runtime()
        if not self.python.is_file():
            execute([sys.executable, "-m", "venv", str(self.python.parents[1])])
        dependencies = ["ai-edge-litert==2.2.0"] if self.cpu else []
        execute([str(self.python), "-m", "pip", "install", "-r",
                 str(self.runtime / "requirements.txt"), *dependencies])
        execute([str(self.python), str(self.cli), "--help"])
        self.marker.write_text(REVISION)

    def _run(self, action, source):
        if action == "runtime":
            try:
                self.install_runtime()
                self.prepare_files()
            except Cancelled:
                self.job = {"state": "cancelled"}
            except (OSError, RuntimeError, tarfile.TarError) as error:
                self.job = {"state": "error", "error": str(error)}
            else:
                self.job = {"state": "done"}
            return
        super()._run(action, source)

    def prepare_files(self):
        if not self.runtime_ready() or not all(self.verified(n) for n in self.artifacts):
            return
        for name, relative in self.relative_weights.items():
            source = self.path / name
            target = self.runtime_weights / relative
            if self.is_linked(source, target):
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            target.unlink(missing_ok=True)
            # NTFS/POSIX hard links work without Windows Developer Mode.
            # Keep the symlink fallback for filesystems that provide it.
            try:
                os.link(source, target)
            except OSError:
                target.symlink_to(source)

    def generate(self, data, output, cancelled, log):
        precision = ["--dit-precision", "w8a8", "--decoder-precision", "w8a8"] if self.cpu else []
        run_process([str(self.python), str(self.cli), "--dit", "sm-sfx", "--decoder", "same-s", *precision,
                     "--prompt=" + data["prompt"], "--seconds", str(data["duration"]),
                     "--seed", str(data["seed"]), "--out", str(output)],
                    cwd=self.runtime, env=self.environment(offline=True), cancelled=cancelled,
                    log=log, timeout=300)

    def remove_installation(self):
        super().remove()
        for relative in self.relative_weights.values():
            (self.runtime_weights / relative).unlink(missing_ok=True)


class SfxStudio:
    def __init__(self, directory, speech):
        self.storage = Storage(directory)
        self.models = {key: SfxProvisioner(directory / "models" / key, key) for key in (MODEL, CPU_MODEL)}
        self.speech = speech
        self.job = {"state": "idle"}
        self.worker = None
        self.cancel = threading.Event()

    @property
    def busy(self):
        return self.job["state"] == "running"

    def status(self, hardware):
        models = [model.status() for model in self.models.values()]
        saved = self.storage.get("settings", "selection") or {}
        selected = saved.get("model_id")
        # Prefer the GPU on Apple Silicon unless system memory is under pressure.
        memory_pressure = hardware.get("memory_pressure") in {"warning", "critical"}
        order = models[::-1] if memory_pressure else models
        recommended = next((model["id"] for model in order if model.get("supported")
                            and (model["id"] != MODEL or hardware.get("metal_supported") is not False)
                            and (model["ready"] or model["free_bytes"] >=
                                 model["download_bytes"] - model["download_progress"]["saved"])), None)
        return {"models": models, "selected_model": selected, "recommended_model": recommended,
                "job": self.job, "latest_output": self.storage.latest("output")}

    def start(self, body):
        with self.speech.lock:
            if self.busy or self.speech.active:
                raise HTTPException(409, "Wait for the current audio generation to finish.")
            model = self.models[body.model_id].status()
            if not model["ready"] or model["job"]["state"] in {"install", "validate", "runtime"}:
                raise HTTPException(409, "Install the experimental SFX model in Setup.")
            self.speech.stop()
            data = body.model_dump()
            if data["seed"] is None:
                data["seed"] = secrets.randbits(32)
            key = uuid4().hex
            self.cancel.clear()
            self.job = {"id": key, "state": "running", "started": time.time()}
            self.worker = threading.Thread(target=self.run, args=(key, data), daemon=True)
            self.worker.start()
            return self.job

    def run(self, key, data):
        root = self.storage.path
        temporary = root / "tmp" / f"{key}.wav"
        output = root / "output" / f"{key}.wav"
        log = root / "tmp" / "generation.log"
        started = time.monotonic()
        try:
            self.models[data["model_id"]].generate(data, temporary, self.cancel, log)
            with wave.open(str(temporary), "rb") as wav:
                if (wav.getnchannels(), wav.getsampwidth(), wav.getframerate(), wav.getnframes()) != (
                    2, 2, 44100, data["duration"] * 44100
                ):
                    raise ValueError("The runtime returned an invalid WAV format or duration.")
                pcm = wav.readframes(wav.getnframes())
                if len(pcm) != wav.getnframes() * 4 or pcm.count(0) == len(pcm):
                    raise ValueError("The runtime returned a truncated or silent WAV.")
            with self.speech.lock:
                if self.cancel.is_set():
                    raise Cancelled
                temporary.replace(output)
                try:
                    record = self.storage.put("output", {**data, "id": key,
                        "created": datetime.now(timezone.utc).isoformat(),
                        "elapsed": round(time.monotonic() - started, 2)})
                except Exception:
                    output.unlink(missing_ok=True)
                    raise
                self.finish(key, "completed", output=record)
        except Cancelled:
            temporary.unlink(missing_ok=True)
            self.finish(key, "cancelled")
        except Exception as error:
            temporary.unlink(missing_ok=True)
            self.finish(key, "failed", error=str(error))

    def finish(self, key, state, **details):
        with self.speech.lock:
            job = {"id": key, "state": state, **details}
            try:
                self.storage.put("jobs", job)
            finally:
                self.job = job

    def output(self, key):
        value = self.storage.get("output", key.hex)
        if value is None:
            raise HTTPException(404, "Sound effect not found.")
        return value

    def remove_output(self, key):
        self.output(key)
        with self.storage.connect() as db:
            (self.storage.path / "output" / f"{key.hex}.wav").unlink(missing_ok=True)
            db.execute("DELETE FROM items WHERE id = ? AND kind IN ('output', 'jobs')", (key.hex,))
        if self.job.get("id") == key.hex:
            self.job = {"state": "idle"}

    def shutdown(self):
        self.cancel.set()
        for model in self.models.values():
            model.cancel.set()
        if self.worker:
            self.worker.join(timeout=5)
        for model in self.models.values():
            if model.worker:
                model.worker.join(timeout=15)


def sfx_router(studio):
    router = APIRouter(prefix="/api/v1/sfx")

    @router.get("/models")
    def models():
        return [*(model.status() for model in studio.models.values()),
                {"id": "open-small", "name": "Stable Audio Open Small",
                 "ready": False, "supported": False, "experimental": True}]

    @router.put("/selection")
    def select(body: SelectionRequest):
        if not studio.models[body.model_id].supported:
            raise HTTPException(409, "This SFX engine is not available on this system.")
        return studio.storage.put("settings", {"id": "selection", "model_id": body.model_id})

    def provision(model, stage):
        try:
            model.start(stage)
        except RuntimeError as error:
            raise HTTPException(409, str(error)) from error
        return model.status()

    @router.post("/models/{model_id}/runtime", status_code=202)
    def install_runtime(model_id: SfxModelId):
        with studio.speech.lock:
            model = studio.models[model_id]
            if not model.supported:
                raise HTTPException(409, "This SFX engine is not available on this system.")
            if studio.busy:
                raise HTTPException(409, "Wait for sound effect generation to finish.")
            if model.runtime_ready():
                return model.status()
            return provision(model, "runtime")

    @router.post("/models/{model_id}/install", status_code=202)
    def install(model_id: SfxModelId, body: InstallRequest):
        with studio.speech.lock:
            model = studio.models[model_id]
            if not model.supported:
                raise HTTPException(409, "This SFX engine is not available on this system.")
            if studio.busy:
                raise HTTPException(409, "Wait for sound effect generation to finish.")
            if not model.runtime_ready():
                raise HTTPException(409, f"Install the {model.engine} engine first.")
            status = model.status()
            if status["ready"]:
                return status
            remaining = status["download_progress"]["total"] - status["download_progress"]["saved"]
            if status["free_bytes"] < remaining:
                raise HTTPException(409, "Free more disk space before installing the SFX model.")
            return provision(model, "install")

    @router.post("/models/{model_id}/cancel")
    def cancel_install(model_id: SfxModelId):
        studio.models[model_id].cancel.set()
        return {"ok": True}

    @router.delete("/models/{model_id}")
    def delete_model(model_id: SfxModelId, confirmed: bool = False):
        if not confirmed:
            raise HTTPException(400, "Confirm model removal.")
        with studio.speech.lock:
            if studio.busy:
                raise HTTPException(409, "Wait for sound effect generation to finish.")
            try:
                studio.models[model_id].remove_installation()
            except (OSError, RuntimeError) as error:
                raise HTTPException(409, str(error)) from error
        return {"ok": True}

    @router.post("/jobs", status_code=202)
    def create_job(body: JobRequest):
        return studio.start(body)

    @router.get("/jobs/{key}")
    def job(key: UUID):
        result = studio.job if studio.job.get("id") == key.hex else studio.storage.get("jobs", key.hex)
        if result is None:
            raise HTTPException(404, "Sound effect job not found.")
        return result

    @router.post("/jobs/{key}/cancel")
    def cancel_job(key: UUID):
        with studio.speech.lock:
            if not studio.busy or studio.job["id"] != key.hex:
                raise HTTPException(409, "That job is no longer running.")
            studio.cancel.set()
        return {"ok": True}

    @router.get("/outputs")
    def history():
        return studio.storage.list("output")

    @router.get("/outputs/{key}")
    def output_metadata(key: UUID):
        return studio.output(key)

    @router.get("/outputs/{key}/audio")
    def audio(key: UUID, format: Literal["wav"] = "wav", download: bool = False):
        studio.output(key)
        path = studio.storage.path / "output" / f"{key.hex}.wav"
        if not path.is_file():
            raise HTTPException(404, "Sound effect file not found.")
        return FileResponse(path, media_type="audio/wav", filename=f"sfx-{key.hex}.wav" if download else None)

    @router.delete("/outputs")
    def remove_all_outputs(confirmed: bool = False):
        if not confirmed:
            raise HTTPException(400, "Confirm sound effect history removal.")
        with studio.speech.lock:
            if studio.busy:
                raise HTTPException(409, "Stop sound effect generation before clearing its history.")
            deleted = failed = 0
            for item in studio.storage.list("output"):
                try:
                    studio.remove_output(UUID(item["id"]))
                except OSError:
                    failed += 1
                else:
                    deleted += 1
            return {"deleted": deleted, "failed": failed}

    @router.delete("/outputs/{key}")
    def remove_output(key: UUID, confirmed: bool = False):
        if not confirmed:
            raise HTTPException(400, "Confirm output removal.")
        with studio.speech.lock:
            studio.remove_output(key)
        return {"ok": True}

    return router
