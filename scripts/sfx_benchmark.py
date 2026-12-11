"""Experimental, opt-in SFX acceptance runner; never starts Vajin or downloads weights.

Run with Vajin stopped, separate SFX runtimes provisioned and licenses accepted.
The runner only writes to a new benchmark directory. It does not mark engines ready.
"""
import argparse
import json
import math
import os
import platform
import re
import struct
import subprocess
import sys
import time
import wave
from pathlib import Path

CASES = (
    ("Rain falling on wet asphalt", 10),
    ("Rain hitting a metal roof", 10),
    ("Elderly man walking on wet pavement", 6),
    ("Paper envelope sliding across a wooden bench", 4),
    ("A hand picking up a paper envelope", 3),
    ("Diesel city bus approaching", 10),
    ("City bus air brakes", 4),
    ("Wooden door opening", 4),
    ("Quiet nighttime city ambience", 10),
    ("Cinematic suspense impact", 4),
)
SEED = 42


def offline_environment(cache):
    return {**os.environ, "HF_HOME": str(cache), "HF_HUB_OFFLINE": "1",
            "TRANSFORMERS_OFFLINE": "1", "HF_DATASETS_OFFLINE": "1",
            "HF_HUB_DISABLE_TELEMETRY": "1", "PYTORCH_ENABLE_MPS_FALLBACK": "0"}


def wav_metrics(path):
    with wave.open(str(path), "rb") as audio:
        rate, channels, frames = audio.getframerate(), audio.getnchannels(), audio.getnframes()
        if audio.getsampwidth() != 2 or not frames or channels != 2 or rate != 44100:
            raise ValueError("Expected non-empty 44.1 kHz stereo PCM16 WAV")
        total = count = clipped = peak = 0
        while raw := audio.readframes(8192):
            for (sample,) in struct.iter_unpack("<h", raw):
                amplitude = abs(sample)
                peak = max(peak, amplitude)
                total += sample * sample
                clipped += amplitude >= 32767
                count += 1
        return {"duration_seconds": frames / rate, "sample_rate": rate, "channels": channels,
                "peak_dbfs": 20 * math.log10(peak / 32768) if peak else None,
                "rms_dbfs": 10 * math.log10(total / count / 32768**2) if total else None,
                "clipped_fraction": clipped / count, "silent": peak == 0}


def peak_rss(log, system):
    if system == "Darwin":
        match = re.search(r"(\d+)\s+maximum resident set size", log)
        return int(match.group(1)) if match else None
    match = re.search(r"Maximum resident set size \(kbytes\):\s*(\d+)", log)
    return 1024 * int(match.group(1)) if match else None


def open_worker(args):
    # Imports only in the independently provisioned Open Small environment.
    import torch
    import torchaudio
    from safetensors.torch import load_file
    from stable_audio_tools.models.factory import create_model_from_config
    from stable_audio_tools.inference.generation import generate_diffusion_cond

    if args.device == "cuda" and not torch.cuda.is_available():
        raise RuntimeError("CUDA is unavailable")
    if args.device == "mps" and not torch.backends.mps.is_available():
        raise RuntimeError("MPS is unavailable")
    directory = args.open_model_dir
    start = time.monotonic()
    config = json.loads((directory / "model_config.json").read_text())
    model = create_model_from_config(config)
    model.load_state_dict(load_file(str(directory / "model.safetensors")), strict=True)
    model = model.to(args.device).eval()
    def sync():
        if args.device == "mps":
            torch.mps.synchronize()
        elif args.device == "cuda":
            torch.cuda.synchronize()
    sync()
    loaded = time.monotonic()
    with torch.inference_mode():
        audio = generate_diffusion_cond(
            model, conditioning=[{"prompt": args.prompt, "seconds_total": args.seconds}],
            sample_size=config["sample_size"], steps=8, cfg_scale=1.0,
            sampler_type="pingpong", device=args.device, seed=args.seed)
    sync()
    generated = time.monotonic()
    # Keep the entire native-length generated clip; create a separately cropped WAV.
    audio = audio[0].detach().float().cpu()
    rate = config["sample_rate"]
    if not torch.isfinite(audio).all() or rate != 44100 or audio.shape[0] != 2:
        raise ValueError("Invalid generated waveform")
    audio = (audio.clamp(-1, 1) * 32767).round().to(torch.int16)
    torchaudio.save(str(args.wav.with_name("native.wav")), audio, rate,
                    encoding="PCM_S", bits_per_sample=16)
    torchaudio.save(str(args.wav), audio[:, :round(rate * args.seconds)], rate,
                    encoding="PCM_S", bits_per_sample=16)
    print("VAJIN_SFX_METRICS=" + json.dumps({"load_seconds": loaded - start,
          "inference_seconds": generated - loaded}), flush=True)


def run(args):
    if not args.licenses_accepted or not args.vajin_stopped:
        raise SystemExit("Accept upstream licenses and stop Vajin before running the experiment.")
    system = platform.system()
    if system not in {"Darwin", "Linux"}:
        raise SystemExit("This benchmark currently supports macOS/Linux only.")
    if args.model == "sa3-mlx":
        if system != "Darwin" or platform.machine() != "arm64":
            raise SystemExit("Official MLX experiment requires Apple Silicon.")
        if not args.mlx_root or not (args.mlx_root / "scripts/sa3_mlx.py").is_file():
            raise SystemExit("Provide the installed official optimized/mlx directory.")
    elif not args.open_model_dir or not all((args.open_model_dir / name).is_file()
            for name in ("model_config.json", "model.safetensors")):
        raise SystemExit("Provide the local Open Small model config and safetensors.")
    if not args.python.is_file() or not args.cache.is_dir():
        raise SystemExit("Provide a separate installed Python runtime and SFX cache.")
    if not args.revision.strip():
        raise SystemExit("Record the model and runtime revisions.")
    args.output.mkdir(parents=True, exist_ok=False)
    env = offline_environment(args.cache)
    if not Path("/usr/bin/time").is_file():
        raise SystemExit("/usr/bin/time is required for per-process peak RSS.")
    timer = ["/usr/bin/time", "-l" if system == "Darwin" else "-v"]
    rows = []
    for index, (prompt, seconds) in enumerate(CASES, 1):
        case = args.output / f"{index:02d}"
        case.mkdir()
        wav = case / "output.wav"
        if args.model == "sa3-mlx":
            command = [str(args.python), str(args.mlx_root / "scripts/sa3_mlx.py"),
                       "--dit", "sm-sfx", "--decoder", "same-s", "--prompt", prompt,
                       "--seconds", str(seconds), "--seed", str(SEED), "--steps", "8",
                       "--cfg", "1.0", "--out", str(wav)]
        else:
            command = [str(args.python), str(Path(__file__).resolve()), "_open-worker",
                       "--open-model-dir", str(args.open_model_dir), "--device", args.device,
                       "--prompt", prompt, "--seconds", str(seconds), "--seed", str(SEED),
                       "--wav", str(wav)]
        row = {"case": index, "prompt": prompt, "requested_seconds": seconds, "seed": SEED,
               "model": args.model, "revision": args.revision,
               "device": "mlx" if args.model == "sa3-mlx" else args.device,
               "load_seconds": None, "inference_seconds": None, "peak_rss_bytes": None,
               "peak_gpu_bytes": None, "listening_review": {"clarity": None, "distortion": None,
               "prompt_match": None, "issues": None}, "status": "error"}
        started = time.monotonic()
        log_path = case / "runtime.log"
        try:
            with log_path.open("wb") as log:
                result = subprocess.run(timer + command, env=env, stdin=subprocess.DEVNULL,
                                        stdout=log, stderr=subprocess.STDOUT, timeout=args.timeout,
                                        cwd=args.mlx_root if args.model == "sa3-mlx" else None)
            if result.returncode:
                raise RuntimeError(f"Runtime exited with status {result.returncode}; see runtime.log")
            row.update(wav_metrics(wav))
            if abs(row["duration_seconds"] - seconds) > 0.05 or row["silent"]:
                raise ValueError("Unexpected duration or silent output")
            row["status"] = "generated_pending_listening_review"
        except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired, wave.Error) as error:
            row["error"] = str(error)
        row["cold_wall_seconds"] = time.monotonic() - started
        if log_path.is_file():
            log = log_path.read_text(encoding="utf-8", errors="replace")
            row["peak_rss_bytes"] = peak_rss(log, system)
            match = re.search(r"VAJIN_SFX_METRICS=(\{[^\n]+\})", log)
            if match:
                row.update(json.loads(match.group(1)))
        rows.append(row)
        (case / "metadata.json").write_text(json.dumps(row, indent=2), encoding="utf-8")
        (args.output / "report.json").write_text(json.dumps({
            "platform": platform.platform(), "machine": platform.machine(),
            "offline_env_requested": True, "actual_network_disconnect_verified": False,
            "samples": rows}, indent=2), encoding="utf-8")
        print(f"{index:02d}: {row['status']}", flush=True)
    return int(any(row["status"] == "error" for row in rows))


def absolute(value):
    return Path(value).expanduser().resolve()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    benchmark = sub.add_parser("benchmark")
    benchmark.add_argument("--model", choices=("sa3-mlx", "open-small"), required=True)
    benchmark.add_argument("--python", type=absolute, required=True)
    benchmark.add_argument("--cache", type=absolute, required=True)
    benchmark.add_argument("--output", type=absolute, required=True)
    benchmark.add_argument("--revision", required=True, help="Record pinned runtime and model revisions")
    benchmark.add_argument("--mlx-root", type=absolute)
    benchmark.add_argument("--open-model-dir", type=absolute)
    benchmark.add_argument("--device", choices=("cpu", "mps", "cuda"), default="cpu")
    benchmark.add_argument("--timeout", type=int, default=900)
    benchmark.add_argument("--licenses-accepted", action="store_true")
    benchmark.add_argument("--vajin-stopped", action="store_true")
    worker = sub.add_parser("_open-worker")
    worker.add_argument("--open-model-dir", type=absolute, required=True)
    worker.add_argument("--device", choices=("cpu", "mps", "cuda"), required=True)
    worker.add_argument("--prompt", required=True)
    worker.add_argument("--seconds", type=float, required=True)
    worker.add_argument("--seed", type=int, required=True)
    worker.add_argument("--wav", type=absolute, required=True)
    args = parser.parse_args()
    if args.action == "_open-worker":
        open_worker(args)
        return 0
    return run(args)


if __name__ == "__main__":
    sys.exit(main())
