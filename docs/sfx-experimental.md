# Experimental SFX integration

Vajin's Setup page shows separate speech and sound-effect models. For Stable
Audio 3 Small SFX, select MLX on Apple Silicon or LiteRT CPU on Apple Silicon,
Windows x64, or supported Linux architectures. Vajin recommends an engine
based on system compatibility, disk space and reported memory pressure.
An explicit selection is saved independently of speech preferences.

Install the selected engine first. Vajin downloads the pinned runtime source
and installs its dependencies in a dedicated Python environment. Install
the model weights separately after license acceptance. Each required weight
is checked against its SHA-256 hash. Stable Audio Open Small remains an
evaluation candidate.

For a local test run on macOS, use `start-sfx.command`. It defaults to port
8011 and reuses the neighboring speech checkout's data when available.
An explicit `PVS_DATA_DIR` takes precedence. Without either, Vajin uses its
normal application data directory. SFX models and history live under its
own `sfx/` subdirectory.

From Sound Effects, enter a short English prompt, choose 1–30 seconds and optionally set a seed.
The runtime uses local weights in offline mode after installation. Sound
Effects keeps its own WAV files and history. Speech and SFX generation share
a lock so both jobs cannot occupy the device at the same time.

## Candidate sources

- https://huggingface.co/stabilityai/stable-audio-3-small-sfx
- https://huggingface.co/stabilityai/stable-audio-3-optimized
- https://github.com/Stability-AI/stable-audio-3/tree/main/optimized/mlx
- https://github.com/Stability-AI/stable-audio-3/tree/main/optimized/tflite
- https://huggingface.co/stabilityai/stable-audio-open-small
- https://stability.ai/license

Do not install weights without accepting the applicable model license. Check the exact pinned revision and licenses for weights, text encoder, decoder and runtime. Commercial permission is conditional; do not infer it from the MIT license of Vajin. Both integrated runtimes are experimental. Open Small remains a separate evaluation.

## Benchmark

Install upstream runtime in a separate environment using official instructions; cache all weights and tokenizer dependencies in a dedicated SFX HF_HOME. Record exact source revisions and hashes. Stop Vajin completely and disconnect networking for the actual offline acceptance test. The benchmark script does not install or download anything.

Example (paths are placeholders, not actual installed files):

    python scripts/sfx_benchmark.py benchmark --model sa3-mlx --python /path/to/sfx-venv/bin/python --cache /path/to/sfx-cache --mlx-root /path/to/stable-audio-3/optimized/mlx --output ./sfx-bench-mlx --revision 'record actual runtime and weight commits' --licenses-accepted --vajin-stopped

Open Small: use --model open-small --open-model-dir /path/to/local/model --device cpu instead of --mlx-root and point --python at its independent environment.

The runner is experimental and has not been executed against either model. Confirm upstream CLI arguments and offline behavior at the pinned revision before running. Ten cases per model; records WAV format, duration, silence, clipping, wall time and process RSS where available. Loading/inference time is available only if the worker emits it. GPU memory and listening quality remain null until measured. PCM clipping metrics are not a perceptual distortion score. Preserve the logs and listen to all files. Never mark a model ready based on the script alone.

## Local API

All routes are under `/api/v1/sfx` and use the application's existing Host, Origin and write-token protection. Jobs and outputs use UUIDs.

- GET /models: engine compatibility, limits and installation status. Integrated model IDs are `sa3-mlx` and `sa3-cpu`.
- PUT /selection: save the compatible model ID chosen by the user.
- POST /models/{model_id}/runtime: install the engine.
- POST /models/{model_id}/install: install model weights after the engine is installed. Pass `{"license_accepted": true}`.
- POST /models/{model_id}/cancel: cancel provisioning. DELETE /models/{model_id}?confirmed=true removes weights and retains the engine.
- POST /jobs: prompt, duration, model_id, seed, project_id; return 202 with id.
- GET /jobs/{job_id}: state (running/completed/failed/cancelled) and the result when available.
- POST /jobs/{job_id}/cancel: terminate and reap worker, remove partial output.
- GET /outputs lists history. GET /outputs/{output_id} returns metadata.
- GET /outputs/{output_id}/audio?format=wav: validated output ID and allowlisted format only.
- DELETE /outputs/{output_id}?confirmed=true: delete that effect from SFX storage.

Python client example:

    import requests
    base = "http://127.0.0.1:8000"
    with requests.Session() as session:
        session.headers["X-Studio-Token"] = session.get(base + "/api/status", timeout=5).json()["token"]
        response = session.post(base + "/api/v1/sfx/jobs", json={
            "prompt": "Rain falling on wet asphalt", "duration": 10,
            "model_id": "sa3-mlx", "seed": 42, "project_id": "story-001"
        }, timeout=10)
        response.raise_for_status()
        print(response.json()["id"])

## Integration gates

1. Shared resource coordinator around both generation entry points and model tests; acquire the existing speech lock, reject active speech, unload idle speech worker before SFX starts; reject speech until SFX process is reaped. Cover cancellation and shutdown. Test simultaneous requests.
2. Dedicated sfx models/runtimes/cache/output/tmp and database. Optional installation with pinned dependencies, exact sizes, hashes, resume when supported, license acceptance, and rollback. No bundled weights.
3. Strict verified capability registry; hide unverified steps, guidance, native rate, loop and language capabilities. Editable manual English translation always available; offline translation model only after validation.
4. Preserve native audio; separate postprocessed versions. History, playback, comparison, waveform, WAV/MP3, seed and deletion stay in SFX. No music-generation controls.
5. API security, WAV real output, cancellation, memory/disk/download errors, offline test, TTS regression tests, UI RTL/theme tests and target hardware 20-case listening review. Do not merge or release until these pass.

Status: LiteRT CPU generated two real five-second WAV files through Vajin's API on Apple Silicon using an existing installation with Hugging Face offline mode enabled. Both outputs were downloadable, the newer one appeared in the studio status, and both were retained in history. A local MLX job on Apple Silicon also produced a valid 10-second stereo WAV at 44.1 kHz in 5.08 seconds. Windows x64 CI verified a fresh LiteRT CPU installation, model download, and WAV generation through Vajin’s API.
