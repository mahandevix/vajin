"""Model provisioning. Only pinned upstream artifacts can be installed."""
import hashlib
import json
import re
import shutil
import threading
import time
from pathlib import Path
from uuid import uuid4
from urllib.request import Request, urlopen

PERSIAN = "ramin-mahmoodi/Chatterbox-Persian-Expressive"
BASE = "ResembleAI/chatterbox"
REVISION = "db2ce3243b6e93af0b3e44bda1287cb530731a24"
CHECKPOINT = "t3_fa_expressive.safetensors"
# Rounded publisher file sizes are used for setup estimates; HTTP ranges supply
# exact per-file totals during transfer. Hashes validate manually imported files.
ARTIFACTS = {
    CHECKPOINT: (PERSIAN, REVISION, 2_140_000_000, "6afe503b1b1202633ecaa3bc931358c26769d3532775cd4df1020ff014e53847"),
    "persian_tts_engine.py": (PERSIAN, REVISION, 13_400, "af1c2d51922056e8d0570b27b22c981446759a4c9293eeb32797351f94f02988"),
    "ve.pt": (BASE, "5bb1f6e", 5_700_000, "4b16d836bc598509860f6fa068165a8bb5e9ac84f05582dfcf278a5a372879f1"),
    "s3gen.pt": (BASE, "5bb1f6e", 1_060_000_000, "9b9ff07e60b20c136e2b1b3d7563a24604e8d2c4c267888d1ee929dd0151d2a3"),
    "conds.pt": (BASE, "5bb1f6e", 107_000, "6552d70568833628ba019c6b03459e77fe71ca197d5c560cef9411bee9d87f4e"),
    "grapheme_mtl_merged_expanded_v1.json": (BASE, "5bb1f6e", 70_000, "69632f47220a788a52ce2661d096453c5655e9bf25289d89a8d832c46ee07dbf"),
}

MANUAL_ARTIFACTS = set(ARTIFACTS) - {"persian_tts_engine.py", "grapheme_mtl_merged_expanded_v1.json"}

class Cancelled(Exception):
    pass


class Provisioner:
    name = "Chatterbox Persian Expressive"
    version = "2.5"
    required_bytes = 3_500_000_000

    def __init__(self, path, *, artifacts=None, manual_artifacts=None, manifest_name=".download-manifest.json"):
        self.path = path
        self.artifacts = ARTIFACTS if artifacts is None else artifacts
        self.manual_artifacts = MANUAL_ARTIFACTS if manual_artifacts is None else manual_artifacts
        path.mkdir(parents=True, exist_ok=True)
        self.lock = threading.Lock()
        self.cancel = threading.Event()
        self.job = {"state": "idle"}
        self.worker = None
        self.valid = {}
        self.manifest = path / manifest_name
        try:
            self.sizes = json.loads(self.manifest.read_text(encoding="utf-8"))
            if not isinstance(self.sizes, dict):
                self.sizes = {}
        except (OSError, ValueError):
            self.sizes = {}

    def status(self):
        missing = []
        saved = total = 0
        for name, (_, _, estimate, _) in self.artifacts.items():
            complete = self.verified(name)
            if not complete:
                missing.append(name)
            path = self.path / (name if complete else f"{name}.part")
            try:
                size = path.stat().st_size
            except FileNotFoundError:
                size = 0
            exact = self._known_size(name)
            expected = size if complete else exact or max(estimate, size)
            saved += min(size, expected)
            total += expected
        return {
            "name": self.name, "version": self.version,
            "directory": str(self.path), "ready": not missing, "missing": missing,
            "installed": any(path.exists() or path.is_symlink() for path in self.owned_paths()),
            "files": [{"name": n, "url": self.artifact_url(n)} for n in self.artifacts if n in self.manual_artifacts],
            "download_bytes": sum(item[2] for item in self.artifacts.values()),
            "download_progress": {"saved": saved, "total": total},
            "required_bytes": self.required_bytes,
            "free_bytes": shutil.disk_usage(self.path).free, "job": dict(self.job),
        }

    def owned_paths(self):
        for name in self.artifacts:
            yield from self.artifact_paths(name)
        cache = self.path / "__pycache__"
        if not cache.is_symlink():
            for name in self.artifacts:
                if name.endswith(".py"):
                    yield from cache.glob(f"{Path(name).stem}.*.pyc")
        yield self.manifest
        yield self.manifest.with_suffix(".tmp")

    def artifact_paths(self, name):
        yield self.path / name
        yield self.path / f"{name}.part"
        path = self.path / name
        yield path.with_name(f".{path.name}.import")
        yield from self.path.glob(f"{name}.rejected-????????")

    def remove(self):
        with self.lock:
            if self.worker and self.worker.is_alive():
                raise RuntimeError("Wait for model provisioning to finish.")
            if any(path.is_symlink() for path in (self.path, self.path.parent)):
                raise OSError("Model directory is a symbolic link.")
            self.sizes.clear()
            self.job = {"state": "idle"}
            for path in self.owned_paths():
                self.valid.pop(path.name, None)
                path.unlink(missing_ok=True)

    def artifact_url(self, name):
        source, revision, _, _ = self.artifacts[name]
        return f"https://huggingface.co/{source}/resolve/{revision}/{name}" if revision else source

    def verified(self, name):
        path = self.path / name
        try:
            stamp = (path.stat().st_size, path.stat().st_mtime_ns)
            if self.valid.get(name) == stamp:
                return True
            return False
        except FileNotFoundError:
            return False

    def _verify_contents(self, path, name):
        _, _, estimate, checksum = self.artifacts[name]
        if not path.is_file() or path.stat().st_size < estimate * 0.8:
            return False
        with path.open("rb") as file:
            digest = hashlib.sha256()
            while chunk := file.read(4 * 1024 * 1024):
                if self.cancel.is_set():
                    raise Cancelled
                digest.update(chunk)
            return digest.hexdigest() == checksum

    def validate(self):
        for name in self.artifacts:
            if self.verified(name):
                continue
            path = self.path / name
            if self._verify_contents(path, name):
                stat = path.stat()
                self.valid[name] = (stat.st_size, stat.st_mtime_ns)
            else:
                self.valid.pop(name, None)

    def start(self, action, source=None):
        with self.lock:
            if self.worker and self.worker.is_alive():
                raise RuntimeError("Model provisioning is already running.")
            self.cancel.clear()
            self.job = {"state": action}
            self.worker = threading.Thread(target=self._run, args=(action, source), daemon=True)
            self.worker.start()

    def _run(self, action, source):
        try:
            self.validate()
            if action == "install":
                for name in self.artifacts:
                    if self.verified(name):
                        continue
                    if self.cancel.is_set():
                        raise Cancelled
                    if source and name in self.manual_artifacts:
                        self._import(source, name)
                    else:
                        self._download(name)
                    stat = (self.path / name).stat()
                    self.valid[name] = (stat.st_size, stat.st_mtime_ns)
                missing = self.status()["missing"]
                if missing:
                    raise RuntimeError("Model validation failed: " + ", ".join(missing))
            self.prepare_files()
            self.job = {"state": "done"}
        except Cancelled:
            self.job = {"state": "cancelled"}
        except Exception as error:
            self.job = {"state": "error", "error": str(error)}

    def prepare_files(self):
        """Prepare installed artifacts before reporting job completion."""

    def _import(self, source, name):
        incoming = source / name
        if not self._verify_contents(incoming, name):
            raise ValueError(f"Missing, incomplete, or incompatible file: {name}")
        if incoming.resolve() == (self.path / name).resolve():
            return
        target = self.path / name
        partial = target.with_name(f".{target.name}.import")
        try:
            with incoming.open("rb") as reader, partial.open("wb") as writer:
                while chunk := reader.read(1024 * 1024):
                    if self.cancel.is_set():
                        raise Cancelled
                    writer.write(chunk)
            if not self._verify_contents(partial, name):
                raise ValueError(f"File changed during import: {name}")
            partial.replace(self.path / name)
        finally:
            partial.unlink(missing_ok=True)

    def _known_size(self, name):
        size = self.sizes.get(self.artifact_url(name))
        return size if type(size) is int and size > 0 else None

    def _record_size(self, name, size):
        if size == self._known_size(name):
            return
        self.sizes[self.artifact_url(name)] = size
        temporary = self.manifest.with_suffix(".tmp")
        temporary.write_text(json.dumps(self.sizes), encoding="utf-8")
        temporary.replace(self.manifest)

    def _download(self, name):
        partial = self.path / f"{name}.part"
        offset = partial.stat().st_size if partial.exists() else 0
        if offset and self._verify_contents(partial, name):
            partial.replace(self.path / name)
            return

        self.job = {"state": "install", "file": name, "phase": "connecting"}
        headers = {"Accept-Encoding": "identity"}
        if offset:
            headers["Range"] = f"bytes={offset}-"
        with urlopen(Request(self.artifact_url(name), headers=headers), timeout=12) as response:
            if response.headers.get("Content-Encoding", "identity").lower() != "identity":
                raise ValueError(f"Unexpected content encoding for {name}")
            if response.status == 206:
                match = re.fullmatch(r"bytes (\d+)-(\d+)/(\d+)", response.headers.get("Content-Range", ""))
                if not match:
                    raise ValueError(f"Unexpected range for {name}")
                first, last, total = map(int, match.groups())
                if first != offset or not first <= last < total:
                    raise ValueError(f"Unexpected range for {name}")
                end = last + 1
            elif response.status == 200:
                total = int(response.headers.get("Content-Length", 0))
                end = total
            else:
                raise ValueError(f"Unexpected download response for {name}: {response.status}")
            known_size = self._known_size(name)
            if total and (total < offset or (known_size and total != known_size)):
                raise ValueError(f"Server reported a different size for {name}; saved data was preserved.")
            if total:
                self._record_size(name, total)
            read = getattr(response, "read1", response.read)
            if response.status == 200 and offset:
                self.job = {"state": "install", "file": name, "phase": "checking_prefix"}
                with partial.open("rb") as saved:
                    remaining = offset
                    while remaining:
                        if self.cancel.is_set():
                            raise Cancelled
                        block = read(min(1024 * 1024, remaining))
                        if not block:
                            raise IOError(f"Connection dropped before resuming {name}.")
                        if saved.read(len(block)) != block:
                            raise ValueError(f"Server data did not match the saved part of {name}. The saved part was preserved.")
                        remaining -= len(block)

            size = offset
            started = time.monotonic()
            with partial.open("ab", buffering=0) as file:
                while not end or size < end:
                    if self.cancel.is_set():
                        raise Cancelled
                    block = read(min(1024 * 1024, end - size) if end else 1024 * 1024)
                    if not block:
                        break
                    if file.write(block) != len(block):
                        raise OSError(f"Could not save all received bytes for {name}.")
                    size += len(block)
                    speed = (size - offset) / max(time.monotonic() - started, 0.01)
                    self.job = {"state": "install", "file": name, "phase": "downloading", "speed": speed}
            if (total or known_size) and size != (total or known_size):
                raise IOError(f"Incomplete download: {name}. Retry to continue from the saved bytes.")
        if self.cancel.is_set():
            raise Cancelled
        self.job = {"state": "install", "file": name, "phase": "verifying"}
        if not self._verify_contents(partial, name):
            rejected = self.path / f"{name}.rejected-{uuid4().hex[:8]}"
            partial.replace(rejected)
            raise ValueError(f"Checksum mismatch for {name}. The invalid copy was saved as {rejected.name}.")
        partial.replace(self.path / name)
