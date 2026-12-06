"""Spawned only for OmniVoice inference, with the selected isolated runtime."""
import json
import os
import sys
from pathlib import Path


def synthesize(folder, runtime, device, request, mlx_dtype=None):
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    import soundfile as sf

    options = request["options"]
    parameters = {
        "text": request["text"], "language": "fa",
        "num_step": options.get("num_step", 32),
        "speed": options.get("speed", 1.0),
        "guidance_scale": options.get("guidance_scale", 2.0),
    }
    reference = request.get("reference")
    if reference:
        parameters["ref_text"] = request["reference_text"]
        parameters["ref_audio"] = sf.read(reference, dtype="float32") if runtime == "onnx" else reference
    if runtime == "onnx":
        sys.path.insert(0, str(folder))
        from pipeline import OmniVoice
        model = OmniVoice(folder, "cpu", threads=min(os.cpu_count() or 1, 4))
        return model.generate(**parameters, seed=options.get("seed")), 24_000

    import torch
    torch.set_num_threads(min(os.cpu_count() or 1, 4))
    seed = options.get("seed")
    if runtime == "mlx":
        import mlx.core as mx
        import numpy as np
        from omnivoice.mlx import OmniVoiceMLX

        mx.set_default_device(mx.gpu)
        model = OmniVoiceMLX.from_pretrained(
            str(folder), dtype=mlx_dtype, audio_tokenizer_device="cpu", load_asr=False,
        )
        if seed is not None:
            np.random.seed(seed)
            torch.manual_seed(seed)
        return model.generate(**parameters)[0], model.sampling_rate

    from omnivoice import OmniVoice

    if seed is not None:
        torch.manual_seed(seed)
    model = OmniVoice.from_pretrained(
        str(folder), device_map=device, dtype=torch.float32, load_asr=False,
        local_files_only=True, trust_remote_code=False,
    )
    return model.generate(**parameters)[0], model.sampling_rate


def benchmark_memory(runtime):
    metrics = {}
    if sys.platform in {"darwin", "linux"}:
        import resource

        peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        metrics["peak_rss_bytes"] = peak if sys.platform == "darwin" else peak * 1024
    if runtime == "mlx":
        import mlx.core as mx

        metrics["peak_gpu_bytes"] = mx.get_peak_memory()
        metrics["gpu_budget_bytes"] = mx.device_info().get("max_recommended_working_set_size")
    return metrics


def main():
    folder, runtime, device, request, output, *runtime_options = sys.argv[1:]
    body = json.loads(Path(request).read_text(encoding="utf-8"))
    audio, rate = synthesize(Path(folder), runtime, device, body, *runtime_options)
    import numpy as np
    import soundfile as sf

    samples = np.asarray(audio).reshape(-1)
    if rate != 24_000 or samples.size < rate // 10 or not np.isfinite(samples).all() or np.max(np.abs(samples)) < .001:
        raise ValueError("OmniVoice did not produce usable 24 kHz audio.")
    sf.write(output, samples, rate, subtype="PCM_16")
    if body.get("benchmark"):
        try:
            Path(output).with_suffix(".metrics.json").write_text(json.dumps(benchmark_memory(runtime)), encoding="utf-8")
        except (AttributeError, OSError, RuntimeError, TypeError, ValueError):
            pass


if __name__ == "__main__":
    main()
