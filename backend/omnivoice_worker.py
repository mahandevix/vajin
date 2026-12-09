"""Spawned only for OmniVoice inference, with the selected isolated runtime."""
import hashlib
import json
import os
import sys
import tempfile
from importlib.metadata import PackageNotFoundError, distribution
from pathlib import Path


MLX_REVISION = "21de4138cc8fc0ef88fad2d8e755973ee1982b97"
MLX_RUNTIME_URL = f"https://github.com/ailuntx/OmniVoice-MLX/archive/{MLX_REVISION}.tar.gz"
MLX_OMNIVOICE_VERSION = "0.1.5"
MLX_SOURCE_SHA256 = "b6ddc2ed18898c46e08b270fda9d37223b45bae7dfe043f7364eac60f1d037c7"


def prepare_mlx_reference_support():
    error_message = "Cannot prepare OmniVoice MLX reference audio"
    try:
        package = distribution("omnivoice")
        origin = json.loads(package.read_text("direct_url.json") or "null")
        if (package.version != MLX_OMNIVOICE_VERSION or not isinstance(origin, dict)
                or origin.get("url") != MLX_RUNTIME_URL):
            raise ValueError(f"expected OmniVoice {MLX_OMNIVOICE_VERSION} at {MLX_REVISION[:8]}, "
                             f"found {package.version} with a different version or source")
        source = Path(package.locate_file("omnivoice/mlx/omnivoice.py")).resolve()
        if not source.is_relative_to(Path(sys.prefix).resolve()):
            raise ValueError("the OmniVoice source is outside the isolated runtime")
        installed = source.read_bytes()
        old = b"            cond_audio_start_idx -= ref_audio_tokens.size(-1)\n"
        fixed = b"            cond_audio_start_idx -= ref_audio_tokens.shape[-1]\n"
        original = installed.replace(fixed, old, 1)
        if original.count(old) != 1 or hashlib.sha256(original).hexdigest() != MLX_SOURCE_SHA256:
            raise ValueError("the installed OmniVoice MLX source differs from the supported revision")
        if installed != original:
            return  # The exact fix is already installed.

        # Chunked MLX generation can pass a NumPy array here. Both arrays and
        # PyTorch tensors expose the frame count as the last shape dimension.
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(dir=source.parent, delete=False) as stream:
                temporary = Path(stream.name)
                stream.write(original.replace(old, fixed, 1))
            temporary.chmod(source.stat().st_mode & 0o777)
            temporary.replace(source)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
    except (PackageNotFoundError, OSError, ValueError) as error:
        raise RuntimeError(f"{error_message}: {error}. Restore the pinned MLX runtime dependencies and retry. "
                           "Downloaded model files can be reused.") from error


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
    if sys.argv[1:] == ["--prepare-mlx"]:
        prepare_mlx_reference_support()
        import mlx.core as mx
        from omnivoice.mlx import OmniVoiceMLX  # Check that the isolated package imports.

        mx.eval(mx.ones(1, stream=mx.gpu))
        return

    folder, runtime, device, request, output, *runtime_options = sys.argv[1:]
    if runtime == "mlx":
        prepare_mlx_reference_support()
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
