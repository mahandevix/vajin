"""Optional, isolated ASR and alignment resources."""
import hashlib
import json
import os
import shutil
import sys
import urllib.request
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory

from .hardware import detect_hardware, recommendation_limits

WHISPER = {"turbo": "ggml-large-v3-turbo-q5_0.bin", "large": "ggml-large-v3.bin"}
CTC = {"fa": "jonatasgrosman/wav2vec2-large-xlsr-53-persian", "en": "facebook/wav2vec2-base-960h"}
SIZES = {"turbo": 574, "large": 3095, "fa": 1260, "en": 378}
NAMES = {"turbo": "Whisper Large V3 Turbo Q5_0", "large": "Whisper Large V3",
         "fa": "Wav2Vec2 Persian Alignment", "en": "English Alignment · Base 960h",
         "runtime": "Whisper.cpp + FFmpeg", "ctc": "PyTorch + Transformers"}
WINDOWS = sys.platform == "win32"


def get(url):
    return urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Vajin-Setup"}), timeout=30)


def download(url, output, job, sha=None):
    with get(url) as stream, output.open("wb") as target:
        h = hashlib.sha256()
        size = int(stream.headers.get("content-length", 0))
        while chunk := stream.read(1024*1024):
            job.check()
            h.update(chunk)
            target.write(chunk)
            job.state.update(saved=target.tell(), total=size)
        if (size and size != target.tell()) or (sha and h.hexdigest() != sha):
            raise ValueError("Incomplete download or SHA-256 mismatch")


def recommend_whisper(hardware, limits, free, installed):
    """Conservative setup defaults. Never override an explicit choice."""
    gib = 1024**3
    ram = hardware.get("memory_bytes") or 0
    available = limits.get("available_memory_bytes")
    if limits.get("memory_pressure") == "critical" or (available is not None and available < 2*gib):
        return None, "pressure"
    if 0 < ram < 4*gib:
        return None, "memory"
    def fits(key):
        return key in installed or free >= (SIZES[key]+512)*10**6
    roomy = (ram >= 24*gib and (hardware.get("logical_cpus") or 0) >= 8
             and limits.get("memory_pressure") != "warning" and (available is None or available >= 8*gib))
    if roomy and fits("large"):
        return "large", "capacity"
    if fits("turbo"):
        return "turbo", "lighter" if fits("large") else "space"
    return None, "disk"


class Resources:
    def __init__(self, path):
        self.path = path
        self.hardware = detect_hardware()
        self.ram = self.hardware["memory_bytes"] or 0
        self.home = Path.home()

    def binary(self, name):
        found = shutil.which(name)
        if found:
            return Path(found)
        for folder in (self.path/"runtime", Path("/opt/homebrew/bin"), Path("/usr/local/bin")):
            file = folder/(name+".exe" if WINDOWS else name)
            if file.is_file():
                return file
        return None

    def find(self, key):
        local = self.path/key
        if key == "runtime":
            return self.binary("whisper-cli") if self.binary("ffmpeg") else None
        if key == "ctc":
            py = Path(os.environ.get("VAJIN_CTC_PYTHON") or local/("Scripts/python.exe" if WINDOWS else "bin/python"))
            return py if py.is_file() and (os.environ.get("VAJIN_CTC_PYTHON") or (local/"ready").exists()) else None
        hub = Path(os.getenv("HF_HUB_CACHE", Path(os.getenv("HF_HOME", self.home/".cache/huggingface"))/"hub"))
        repo = CTC.get(key, "ggerganov/whisper.cpp")
        cache = hub/("models--"+repo.replace("/", "--"))/"snapshots"
        for folder in [local, self.home/".local/share/whisper-cpp", self.home/".cache/whisper",
                       self.home/"whisper.cpp/models", self.home/"Downloads", *cache.glob("*")]:
            if key in WHISPER:
                f = folder/WHISPER[key]
                if f.is_file() and f.stat().st_size > SIZES[key]*990000:
                    with f.open("rb") as stream:
                        if stream.read(4) == b"lmgg":
                            return f
            elif (folder == local or folder.parent == cache) and all((folder/n).is_file() for n in
                        ["vocab.json", "config.json", "preprocessor_config.json"]) and any(
                        (folder/n).is_file() for n in ["model.safetensors", "pytorch_model.bin"]):
                return folder
        return None

    def status(self):
        volume = next(p for p in self.path.parents if p.exists())
        free = shutil.disk_usage(volume).free
        limits = recommendation_limits(self.hardware, volume)
        existing = {key: self.find(key) for key in NAMES}
        installed = [key for key, path in existing.items() if path]
        recommended, reason = recommend_whisper(self.hardware, limits, free, installed)
        try:
            choice = (self.path/"whisper-choice").read_text().strip()
        except OSError:
            choice = None
        ready = [k for k in WHISPER if k in installed]
        selected = choice if choice in WHISPER else (recommended if recommended in ready or not ready else ready[0])
        cards = []
        for key, name in NAMES.items():
            f = existing[key]
            link = {"runtime": "https://github.com/ggml-org/whisper.cpp", "ctc": "https://pytorch.org/"}.get(
                key, "https://huggingface.co/"+CTC.get(key, "ggerganov/whisper.cpp"))
            cards.append(dict(id=key, name=name, ready=bool(f), path=str(f or ""),
                              managed=bool(f and f.is_relative_to(self.path/key)),
                              size=SIZES.get(key), license=link, recommended=key==recommended))
        return dict(models=cards, selected=selected or "turbo", recommended=recommended, reason=reason,
                    cpu=self.hardware.get("cpu_model"), ram=self.ram, free=free)

    def select(self, key):
        if key not in WHISPER:
            raise ValueError("Invalid Whisper model")
        self.path.mkdir(exist_ok=True, parents=True)
        temp = self.path/"whisper-choice.part"
        temp.write_text(key)
        temp.replace(self.path/"whisper-choice")

    def install_package(self, model, job):
        queue = [k for k in ("runtime", model, "ctc", "fa", "en") if not self.find(k)]
        for index, key in enumerate(queue, 1):
            job.check()
            job.state.update(phase="install", component=NAMES[key], step=index, steps=len(queue),
                             saved=0, total=0, file=None)
            self.install(key, job)
            job.check()
            if not self.find(key):
                raise ValueError("Installation incomplete: "+NAMES[key])

    def install(self, key, job):
        if self.find(key):
            return
        self.path.mkdir(exist_ok=True, parents=True)
        target = self.path/key
        if key == "ctc":
            job.run([sys.executable, "-m", "venv", target])
            py = target/("Scripts/python.exe" if WINDOWS else "bin/python")
            job.run([py, "-m", "pip", "install", "torch>=2.6,<3", "transformers>=4.51,<5", "numpy<2"])
            job.run([py, "-c", "from transformers import Wav2Vec2ForCTC, Wav2Vec2FeatureExtractor"])
            (target/"ready").touch()
            return
        if key == "runtime" and not WINDOWS:
            if sys.platform != "darwin" or not self.binary("brew"):
                raise ValueError("Install Homebrew or install whisper-cli and ffmpeg on PATH")
            job.run([self.binary("brew"), "install"]+[pkg for exe, pkg in
                    [("whisper-cli","whisper-cpp"), ("ffmpeg","ffmpeg")] if not self.binary(exe)])
            return
        with TemporaryDirectory(dir=self.path) as tmp:
            stage = Path(tmp)/"stage"
            stage.mkdir()
            if key == "runtime":
                if not self.binary("whisper-cli"):
                    with get("https://api.github.com/repos/ggml-org/whisper.cpp/releases/latest") as stream:
                        asset = next(a for a in json.load(stream)["assets"] if a["name"] == "whisper-bin-x64.zip")
                    archive = Path(tmp)/"cli.zip"
                    download(asset["browser_download_url"], archive, job, (asset.get("digest") or "").removeprefix("sha256:"))
                    with zipfile.ZipFile(archive) as z:
                        for item in z.namelist():
                            if item.endswith((".dll", "whisper-cli.exe")):
                                (stage/Path(item).name).write_bytes(z.read(item))
                if not self.binary("ffmpeg"):
                    job.run([sys.executable, "-m", "pip", "install", "--target", tmp, "imageio-ffmpeg==0.6.0"])
                    shutil.copy(next(Path(tmp).glob("imageio_ffmpeg/binaries/*.exe")), stage/"ffmpeg.exe")
                for name in ("ffmpeg", "whisper-cli"):
                    job.run([self.binary(name) or stage/(name+".exe"), "-version" if name=="ffmpeg" else "--help"])
            else:
                repo = CTC.get(key, "ggerganov/whisper.cpp")
                with get(f"https://huggingface.co/api/models/{repo}?blobs=true") as stream:
                    info = json.load(stream)
                files = {f["rfilename"]: f for f in info["siblings"]}
                names = [WHISPER[key]] if key in WHISPER else ["vocab.json", "config.json", "preprocessor_config.json",
                    "model.safetensors" if "model.safetensors" in files else "pytorch_model.bin"]
                for n in names:
                    job.state.update(file=n)
                    download(f"https://huggingface.co/{repo}/resolve/{info['sha']}/{n}", stage/n, job,
                             files[n].get("lfs", {}).get("sha256"))
                (stage/"revision").write_text(info["sha"])
            job.check()
            stage.rename(target)
