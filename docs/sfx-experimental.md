# SFX experimental integration (not release-ready)

Base: Vajin 0.3.1. No changes to existing application routes, storage, TTS or frontend in this initial benchmark commit.

## Architecture verified in source

- backend/app.py creates FastAPI, existing Provisioner/OmniProvisioner, Generator and Storage; local-only middleware validates Host and Origin and requires X-Studio-Token for writes.
- backend/jobs.py uses Generator.lock (RLock), active generation ID and persistent Chatterbox worker. OmniVoice uses a subprocess. Generator.stop() unloads both; do not call it while speech is active.
- backend/omnivoice.py uses pinned sources, hash verification, runtime separation and explicit installation. Reuse its provisioning pattern rather than treating SFX as a speech ModelId.
- frontend/src/main.tsx uses React, shared Button/Select, translation function and navigation. Add a separate page only after a real engine passes validation.
- backend/storage.py uses SQLite items by kind. Prefer a separate SFX root and database to prevent accidental speech-history deletion.

## Candidate sources

- https://huggingface.co/stabilityai/stable-audio-3-small-sfx
- https://huggingface.co/stabilityai/stable-audio-3-optimized
- https://github.com/Stability-AI/stable-audio-3/tree/main/optimized/mlx
- https://huggingface.co/stabilityai/stable-audio-open-small
- https://stability.ai/license

Do not install weights without accepting the applicable model license. Check the exact pinned revision and licenses for weights, text encoder, decoder and runtime. Commercial permission is conditional; do not infer it from the MIT license of Vajin. MLX is the first experimental path; Open Small CPU/MPS/CUDA are separate experiments. No backend is certified by this document.

## Benchmark

Install upstream runtime in a separate environment using official instructions; cache all weights and tokenizer dependencies in a dedicated SFX HF_HOME. Record exact source revisions and hashes. Stop Vajin completely and disconnect networking for the actual offline acceptance test. The benchmark script does not install or download anything.

Example (paths are placeholders, not actual installed files):

    python scripts/sfx_benchmark.py benchmark --model sa3-mlx --python /path/to/sfx-venv/bin/python --cache /path/to/sfx-cache --mlx-root /path/to/stable-audio-3/optimized/mlx --output ./sfx-bench-mlx --revision 'record actual runtime and weight commits' --licenses-accepted --vajin-stopped

Open Small: use --model open-small --open-model-dir /path/to/local/model --device cpu instead of --mlx-root and point --python at its independent environment.

The runner is experimental and has not been executed against either model. Confirm upstream CLI arguments and offline behavior at the pinned revision before running. Ten cases per model; records WAV format, duration, silence, clipping, wall time and process RSS where available. Loading/inference time is available only if the worker emits it. GPU memory and listening quality remain null until measured. PCM clipping metrics are not a perceptual distortion score. Preserve the logs and listen to all files. Never mark a model ready based on the script alone.

## Proposed API contract (not implemented)

All routes under /api/v1/sfx; existing host/origin protections and an explicit local session token. No arbitrary filesystem paths in requests. Use UUIDs, validate project IDs, constrain duration and seed to verified engine limits.

- GET /models: installed models, capability limits, readiness, revision, license.
- POST /jobs: prompt, duration, model_id, seed, project_id; return 202 plus job_id.
- GET /jobs/{job_id}: state (queued/running/completed/failed/cancelled), stage, progress only when measured, outputs and safe metadata.
- POST /jobs/{job_id}/cancel: terminate and reap worker, remove partial output.
- GET /outputs/{output_id}: metadata.
- GET /outputs/{output_id}/audio?format=wav: validated output ID and allowlisted format only.
- DELETE /outputs/{output_id}: explicit confirmed deletion, SFX storage only.

Python client example for future implementation:

    import requests
    base = "http://127.0.0.1:8000"
    with requests.Session() as session:
        session.headers["X-Studio-Token"] = session.get(base + "/api/status", timeout=5).json()["token"]
        response = session.post(base + "/api/v1/sfx/jobs", json={
            "prompt": "Rain falling on wet asphalt", "duration": 10,
            "model_id": "sa3-mlx", "seed": 42, "project_id": "story-001"
        }, timeout=10)
        response.raise_for_status()
        print(response.json()["job_id"])

## Integration gates

1. Shared resource coordinator around both generation entry points and model tests; acquire the existing speech lock, reject active speech, unload idle speech worker before SFX starts; reject speech until SFX process is reaped. Cover cancellation and shutdown. Test simultaneous requests.
2. Dedicated sfx models/runtimes/cache/output/tmp and database. Optional installation with pinned dependencies, exact sizes, hashes, resume when supported, license acceptance, and rollback. No bundled weights.
3. Strict verified capability registry; hide unverified steps, guidance, native rate, loop and language capabilities. Editable manual English translation always available; offline translation model only after validation.
4. Preserve native audio; separate postprocessed versions. History, playback, comparison, waveform, WAV/MP3, seed and deletion stay in SFX. No music-generation controls.
5. API security, WAV real output, cancellation, memory/disk/download errors, offline test, TTS regression tests, UI RTL/theme tests and target hardware 20-case listening review. Do not merge or release until these pass.

Status: initial research and experimental benchmark scaffolding only; production feature and API not implemented. No real model runs or TTS regression results yet.
