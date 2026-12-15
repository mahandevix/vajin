import json
import os
import sys
import re
import shutil
import subprocess
import threading
import time
import wave
from contextlib import nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal
from uuid import UUID, uuid4

import numpy as np
from fastapi import APIRouter, HTTPException, UploadFile, Form
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from .alignment import tokens
from .transcript_models import Resources, NAMES, CTC
from .version import APP_VERSION
from .transcript_report import audit, digest, whiteboard, srt, repeats


class Options(BaseModel):
    language: Literal["fa", "en"] = "fa"
    model: Literal["turbo", "large"] = "turbo"
    reference: str = Field("", max_length=100000)
    threads: int = Field(4, ge=1, le=16)
    device: Literal["auto", "cpu"] = "cpu"
    mode: Literal["automatic", "reference"] = "automatic"
    beam: int = Field(5, ge=1, le=8)
    start: float | None = Field(None, ge=0, allow_inf_nan=False)
    end: float | None = Field(None, gt=0, allow_inf_nan=False)


class Word(BaseModel):
    text: str = Field(pattern=r"^\S+$", max_length=500)
    start: float | None = Field(allow_inf_nan=False)
    end: float | None = Field(allow_inf_nan=False)


class Review(BaseModel):
    words: list[Word]
    approved: bool
    revision: str


class Job:
    def __init__(self):
        self.lock = threading.RLock()
        self.cancel = threading.Event()
        self.state = {"phase": "idle", "busy": False}

    def check(self):
        if self.cancel.is_set():
            raise InterruptedError("Cancelled")

    def start(self, key, work):
        with self.lock:
            self.available()
            self.cancel.clear()
            self.state = dict(phase="starting", busy=True, key=key, id=str(uuid4()))
            def run():
                try:
                    result = work()
                    self.state.update(phase="done", project=result)
                except InterruptedError:
                    self.state.update(phase="cancelled")
                except Exception as exc:
                    self.state.update(phase="failed", error=str(exc)[-1200:])
                finally:
                    self.state.update(busy=False)
            threading.Thread(target=run, daemon=True).start()
            return self.state.copy()

    def available(self):
        if self.state["busy"]:
            raise HTTPException(409, "Transcription task in progress")

    def run(self, args, progress=None, env=None, input_file=None):
        self.check()
        with (input_file.open("rb") if input_file else nullcontext(subprocess.DEVNULL)) as stdin, subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env,
                              stdin=stdin, text=True, errors="replace") as process:
            tail = []
            def read():
                for line in process.stdout:
                    tail.append(line)
                    del tail[:-12]
                    if progress:
                        progress(line)
            thread = threading.Thread(target=read, daemon=True)
            thread.start()
            while process.poll() is None:
                if self.cancel.wait(.15):
                    process.kill()
                    break
            process.wait()
            thread.join(3)
            self.check()
            if process.returncode:
                raise RuntimeError("".join(tail) or "Engine failed")


def analyze(path):
    quiet, peaks = [], []
    with wave.open(str(path)) as f:
        total = f.getnframes()
        if total < 400:
            raise ValueError("Empty audio")
        for i in range(0, total, 320000):
            x = np.frombuffer(f.readframes(320000), "<i2").astype("float32")/32768
            frames = x[:len(x)//320*320].reshape(-1, 320)
            quiet.extend(np.mean(frames**2, axis=1) < 10**(-42/10))
            peaks.extend(np.max(abs(frames), axis=1))
    pauses = np.where(np.diff(np.r_[False, quiet, False].astype(int)))[0].reshape(-1, 2)
    return dict(duration=total/16000, silences=[[a/50, b/50] for a,b in pauses if b-a >= 15],
                waveform=[float(max(x)) for x in np.array_split(peaks, min(1600, len(peaks)))])


def parse_asr(data, offset):
    words = []
    for row in data["transcription"]:
        parts = tokens(row["text"])
        for word in parts:
            a, b = [round(offset+row["offsets"][k]/1000, 6) for k in ("from", "to")]
            if len(parts) != 1 or a >= b:
                a = b = None
            scores = [t["p"] for t in row.get("tokens", []) if not t["text"].startswith("[_")]
            words.append(dict(text=word, start=a, end=b, source="whisper", confidence=min(scores, default=0)))
    return words


def save(folder, p):
    audit(p)
    p["revision"] = str(uuid4())
    tmp = folder/"next.json"
    tmp.write_text(json.dumps(p, ensure_ascii=False, allow_nan=False), "utf8")
    tmp.replace(folder/"project.json")
    return p


def read(folder):
    if not (folder/"project.json").is_file():
        raise HTTPException(404, "Project not found")
    return json.loads((folder/"project.json").read_text("utf8"))


def verify(folder, p):
    if digest(folder/"original") != p["audio_sha256"]:
        raise HTTPException(409, "Source audio SHA-256 mismatch")


def select_range(words, start, end, duration, reference):
    """Include untimed words only if both flanking boundaries are in the clip."""
    selected = []
    left, pending = 0., []
    for i, w in enumerate(words+[dict(start=duration, end=duration)]):
        a,b = w["start"],w["end"]
        if a is None or b is None:
            if not reference:
                raise ValueError("Resolve missing intervals before trimming ASR")
            pending.append(i)
            continue
        if pending and start <= left and a <= end:
            selected.extend(pending)
        pending = []
        if a < end and b > start:
            if a < start or b > end:
                raise ValueError("Select complete words")
            selected.append(i)
        left = b
    if reference and (not selected or selected[-1]-selected[0]+1 != len(selected)):
        raise ValueError("Select a contiguous reference range")
    return selected


def run_alignment(job, python, aligner, audio, config, settings):
    config.write_text(json.dumps(settings), "utf8")
    def update(line):
        if re.fullmatch(r"[0-9.]+", line.strip()):
            job.state.update(progress=int(float(line)*100))
    cmd = [python, Path(__file__).with_name("alignment.py"), aligner, audio, config]
    env = dict(os.environ, HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1")
    try:
        job.run(cmd, update, env)
    except RuntimeError:
        if settings["device"] == "cpu":
            raise
        config.write_text(json.dumps(dict(settings, device="cpu")), "utf8")
        job.run(cmd, update, env)
    result = json.loads(config.with_suffix(".out").read_text("utf8"))
    result["alignment_device"] = result.pop("device")
    result["provider"] += " / "+CTC[settings["language"]]
    return result


def repair_project(job, resources, folder, revision):
    p = read(folder)
    verify(folder, p)
    audit(p)
    if (p["revision"] != revision or p["mode"] != "reference" or
            not p["quality"]["tokens_match"] or p["approved"]):
        raise ValueError("Reload a matching reference draft")
    python, aligner = resources.find("ctc"), resources.find(p["language"])
    if not python or not aligner:
        raise ValueError("Install the CTC runtime and alignment model")
    job.state.update(phase="ctc", progress=0)
    with TemporaryDirectory(dir=folder) as temp:
        settings = dict(words=p["words"], repair=p["quality"]["suspicious"],
                        language=p["language"], threads=p["threads"], device=p["device"])
        result = run_alignment(job, python, aligner, folder/"audio.wav", Path(temp)/"repair.json", settings)
    stats = result["repair_stats"]
    stats.update(provider=result["provider"],device=result["alignment_device"],parent=p["id"])
    if stats["changed"] and result["provider"] not in p["provider"]:
        p["provider"] += " + Auto Repair / " + result["provider"]
    p.update(words=result["words"],repair_stats=stats,approved=False,created=time.time(),id=str(uuid4()))
    audit(p)
    if p["quality"]["overlaps"] or not p["quality"]["tokens_match"]:
        raise ValueError("Repair failed validation")
    dest = folder.parent/p["id"]
    dest.mkdir()
    try:
        for name in ("audio.wav", "original"):
            job.check()
            shutil.copyfile(folder/name, dest/name)
        verify(dest,p)
        job.check()
        save(dest,p)
    except Exception:
        shutil.rmtree(dest,ignore_errors=True)
        raise
    return p["id"]


def process(job, resources, folder, opts, previous=None):
    cli, ffmpeg = resources.binary("whisper-cli"), resources.binary("ffmpeg")
    model = resources.find(opts.model)
    if not cli or not ffmpeg or not model:
        raise ValueError("Install Whisper.cpp, FFmpeg and the selected Whisper model in Setup")
    reference = opts.mode == "reference"
    if len(tokens(opts.reference)) > 15000:
        raise ValueError("Reference too long. Split into chapters.")
    if reference and not opts.reference.strip():
        raise ValueError("Reference text required")
    aligner = resources.find(opts.language)
    python = resources.find("ctc")
    if reference and not (python and aligner):
        raise ValueError("Install CTC runtime and alignment weights in Setup")
    p = read(folder)
    verify(folder, p)
    partial = opts.start is not None or opts.end is not None
    if partial and (not previous or (reference and not p["quality"]["tokens_match"]) or opts.start is None or opts.end is None or
                    not 0 <= opts.start < opts.end <= p["duration"] or
                    any(p[k] != getattr(opts,k) for k in ["language","reference","mode","model"])):
        raise ValueError("Use the original settings and select a valid interval")
    with TemporaryDirectory(dir=folder) as temp:
        tmp = Path(temp)
        audio = folder/"audio.wav"
        start = 0.
        selected = []
        if partial:
            with wave.open(str(audio)) as src, wave.open(str(tmp/"part.wav"), "wb") as out:
                first, last = round(opts.start*16000), round(opts.end*16000)
                start = first/16000
                src.setpos(first)
                out.setparams(src.getparams())
                out.writeframes(src.readframes(last-first))
            audio = tmp/"part.wav"
            selected = select_range(p["words"],start,opts.end,p["duration"],reference)
        job.state.update(phase="whisper", progress=0)
        def progress(line):
            match = re.search(r"progress\s*=\s*(\d+)%", line)
            if match:
                job.state.update(progress=int(match[1]))
        args = [cli, "-m", model, "-f", audio, "-l", opts.language, "-t", str(opts.threads),
                "-bs", str(opts.beam), "-ojf", "-ml", "1", "-sow", "-pp", "-of", tmp/"asr"]
        cpu = opts.device == "cpu"
        try:
            job.run(args+(["-ng"] if cpu else []), progress)
        except RuntimeError:
            if cpu:
                raise
            cpu = True
            job.run(args+["-ng"], progress)
        raw = json.loads((tmp/"asr.json").read_text("utf8", errors="replace"))
        heard = parse_asr(raw, start)
        if partial and any(w["start"] is None or w["end"] is None for w in p["asr"]):
            raise ValueError("Unresolved ASR intervals prevent safe splicing")
        if not heard:
            raise ValueError("No speech detected")
        version = re.search(r"/whisper.cpp/([^/]+)/", cli.resolve().as_posix())
        engine = "whisper.cpp" + (" "+version[1] if version else "")
        result = dict(words=heard, alignment_device=None, provider=f"{engine} / {model.name}")
        if reference:
            job.state.update(phase="ctc", progress=0)
            config = tmp/"request.json"
            target = opts.reference
            if partial:
                target = " ".join(tokens(opts.reference)[i] for i in selected)
            local_asr = parse_asr(raw, 0)
            settings = dict(scratch=str(tmp), reference=target, language=opts.language, device=opts.device,
                            threads=opts.threads, takes=repeats(tokens(target), local_asr, opts.language))
            result = run_alignment(job, python, aligner, audio, config, settings)
            for w in result["words"]:
                if w["start"] is not None:
                    for k in ["start", "end"]:
                        w[k] = round(w[k]+start, 7)
        if partial:
            def splice(old, new):
                return ([w for w in old if w["end"] is not None and w["end"] <= start]+new+
                        [w for w in old if w["start"] is not None and w["start"] >= opts.end])
            if reference:
                result["words"] = p["words"][:selected[0]] + result["words"] + p["words"][selected[-1]+1:]
                result["alignment_stats"]["range"] = [start, last/16000]
            else:
                result["words"] = splice(p["words"], result["words"])
            heard = splice(p["asr"], heard)
        p.pop("repair_stats", None)
        if not partial:
            p.pop("alignment_stats", None)
        if partial:
            p.setdefault("reprocessed_ranges", []).append(dict(start=start, end=last/16000, provider=result["provider"]))
        else:
            p["reprocessed_ranges"] = []
        p.update(**opts.model_dump(exclude={"start","end"}), **result, asr=heard, approved=False,
                 engine=engine, whisper_model=model.name, whisper_device="cpu" if cpu else "auto",
                 alignment_model=CTC[opts.language] if reference else None)
        job.check()
        save(folder, p)
        return p["id"]


def routes(root, job):
    router = APIRouter(prefix="/api/v1/transcription")
    resources = Resources(root/"models")
    projects = root/"projects"

    @router.get("/status")
    def status():
        return dict(**resources.status(), job=job.state.copy())

    @router.put("/selection/{model}")
    def selection(model: Literal["turbo", "large"]):
        with job.lock:
            job.available()
            resources.select(model)
            return True

    @router.post("/package/{model}")
    def package(model: Literal["turbo", "large"]):
        with job.lock:
            job.available()
            resources.select(model)
            return job.start("package", lambda: resources.install_package(model, job))

    @router.post("/cancel")
    def cancel():
        job.cancel.set()
        return True

    @router.post("/models/{key}")
    def install(key: str):
        if key not in NAMES:
            raise HTTPException(404)
        return job.start(key, lambda: resources.install(key, job))

    @router.delete("/models/{key}")
    def remove(key: str, confirmed: bool=False):
        with job.lock:
            job.available()
            if not confirmed or key not in NAMES or not next(c for c in resources.status()["models"] if c["id"]==key)["managed"]:
                raise HTTPException(409, "External resource or confirmation required")
            shutil.rmtree(resources.path/key)
            return True

    @router.post("/projects")
    def create(audio: UploadFile, options: str=Form()):
        try:
            opts = Options.model_validate_json(options)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        with job.lock:
            job.available()
            folder = projects/str(uuid4())
            folder.mkdir(parents=True)
            try:
                with (folder/"original").open("wb") as out:
                    shutil.copyfileobj(audio.file, out)
                name = Path(audio.filename or "audio").name
            except Exception:
                shutil.rmtree(folder)
                raise
            def work():
                try:
                    job.state.update(phase="decode")
                    ffmpeg = resources.binary("ffmpeg")
                    if not ffmpeg:
                        raise ValueError("FFmpeg required")
                    protocol = ["-protocol_whitelist", "fd", "-fd", "0", "-i", "fd:"]
                    if sys.platform == "win32":
                        protocol = ["-protocol_whitelist", "file", "-format_whitelist",
                                    "wav,mp3,flac,ogg,mov,mp4,m4a,3gp,3g2,mj2,aac,matroska,webm,aiff", "-i", folder/"original"]
                    job.run([ffmpeg, "-nostdin", "-v", "error", *protocol,
                             "-vn", "-ar", "16000", "-ac", "1", folder/"audio.wav"],
                            input_file=folder/"original")
                    info = analyze(folder/"audio.wav")
                    save(folder, dict(id=folder.name, name=name, created=time.time(), audio_sha256=digest(folder/"original"),
                                      words=[], asr=[], approved=False, **info, **opts.model_dump()))
                except Exception:
                    shutil.rmtree(folder, ignore_errors=True)
                    raise
                job.state.update(project=folder.name)
                return process(job, resources, folder, opts)
            return job.start("process", work)

    @router.get("/projects")
    def history():
        items = []
        for file in projects.glob("*/project.json"):
            p = read(file.parent)
            info = {k:p[k] for k in ["id","name","created","duration","language","model","status","text","reference"]}
            items.append(dict(info,mode=p.get("mode"),v2=bool(p.get("alignment_stats")),version=p.get("alignment_stats",{}).get("version"),repaired=bool(p.get("repair_stats"))))
        return sorted(items, key=lambda x:x["created"], reverse=True)

    @router.get("/projects/{uid}")
    def project(uid: UUID):
        p = read(projects/str(uid))
        if "review" not in p["quality"]:
            audit(p)
        return p

    @router.get("/projects/{uid}/audio")
    def playback(uid: UUID):
        project(uid)
        return FileResponse(projects/str(uid)/"audio.wav", media_type="audio/wav")

    @router.post("/projects/{uid}")
    def again(uid: UUID, opts: Options):
        p = project(uid)
        return job.start("process", lambda: process(job, resources, projects/str(uid), opts, p["words"]))

    @router.post("/projects/{uid}/repair")
    def repair(uid: UUID, revision: str):
        with job.lock:
            p = project(uid)
            if revision != p["revision"] or p["mode"] != "reference" or p["approved"] or not p["quality"]["tokens_match"]:
                raise HTTPException(409, "Reload a matching reference draft")
            return job.start("process", lambda: repair_project(job, resources, projects/str(uid), revision))

    @router.post("/projects/{uid}/manual")
    def manual(uid: UUID, revision: str):
        with job.lock:
            job.available()
            p = project(uid)
            if revision != p["revision"] or not p["reference"].strip():
                raise HTTPException(409, "Saved reference required")
            verify(projects/str(uid), p)
            p.pop("alignment_stats",None)
            p.pop("repair_stats",None)
            p.pop("alignment_stats",None)
            p.update(words=[dict(text=w, start=None, end=None, source="unresolved") for w in tokens(p["reference"])],
                     approved=False, provider=f"Vajin {APP_VERSION} audio editor", mode="manual")
            return save(projects/str(uid), p)

    @router.put("/projects/{uid}")
    def review(uid: UUID, body: Review):
        with job.lock:
            job.available()
            p = project(uid)
            if not p["words"]:
                raise HTTPException(409, "No words to edit")
            if body.revision != p["revision"] or len(body.words)!=len(p["words"]):
                raise HTTPException(409, "Reload the project")
            verify(projects/str(uid), p)
            for w, edit in zip(p["words"], body.words):
                if w["start"] != edit.start or w["end"] != edit.end:
                    w.clear()
                    w["source"] = "manual"
                w.update(edit.model_dump())
            p["approved"] = body.approved
            audit(p)
            if body.approved and (p["status"] != "approved" or (p["mode"] != "automatic" and not p["quality"]["tokens_match"])):
                raise HTTPException(422, "Correct invalid or overlapping timings")
            return save(projects/str(uid), p)

    @router.get("/projects/{uid}/export/{kind}")
    def export(uid: UUID, kind: Literal["srt","json","whiteboard"]):
        p = project(uid)
        verify(projects/str(uid), p)
        audit(p)
        try:
            if kind == "srt":
                content = srt(p)
            else:
                content = json.dumps(whiteboard(p) if kind=="whiteboard" else p, ensure_ascii=False, indent=2)
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
        from fastapi.responses import Response
        name = "transcript"+(".draft" if p["status"]=="draft" else "")+(".srt" if kind=="srt" else ".json")
        return Response(content, media_type="application/x-subrip" if kind=="srt" else "application/json",
                        headers={"Content-Disposition":f'attachment; filename="{name}"'})

    @router.delete("/projects")
    def delete(confirmed: bool=False, uid: UUID | None=None):
        with job.lock:
            job.available()
            if not confirmed:
                raise HTTPException(409, "Confirmation required")
            for item in history():
                if uid is None or str(uid)==item["id"]:
                    shutil.rmtree(projects/str(UUID(item["id"])))
            return True
    return router
