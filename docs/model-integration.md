# Vajin model integration

FastAPI serves the production React interface and coordinates runtime setup, model provisioning and synthesis. Chatterbox runtime setup uses a fixed pip requirements file inside the virtual environment. Model provisioning verifies artifacts before registering them under the operating-system data folder. Synthesis serializes jobs and can be interrupted by stopping its subprocess. SQLite holds profiles, preferences and history metadata. Both models deliver 24 kHz mono WAV, and MP3 export uses libsndfile.

The Persian engine comes from the official Hugging Face model repository at the revision in `backend/models.py`. The app uses that engine's normalization, segmentation, native sample rate and sampling controls. The adapter redirects its base-model loader to local verified files and restores the default conditionals when switching back from a reference voice. Upstream code and weights are fetched during setup. The app does not bundle them. The 3.21 GB estimate is based on publisher file sizes. The transfer UI shows actual HTTP totals per file. Presets start from the model card's recommended parameter ranges and have not undergone listening tests.

CPU is the conservative default pending end-to-end testing. Explicit MPS and CUDA selection depends on PyTorch detection. Test the actual selected device with the Setup action. No benchmark or hardware minimum has been established.

## OmniVoice

Setup offers the original [k2-fsa OmniVoice](https://huggingface.co/k2-fsa/OmniVoice), three [Moonbox ONNX exports](https://huggingface.co/moonbox-dev/OmniVoice-ONNX), and four [MLX Community conversions](https://huggingface.co/collections/mlx-community/omnivoice-6a06f610945a0b1d85b3b839). The estimates below describe the model files and conservative working-memory estimates. Runtime dependencies are fetched separately on the first install for each backend.

| Package | Model download | Estimated runtime memory | Runtime |
| --- | ---: | ---: | --- |
| ONNX INT4 | 0.84 GB | 6 GiB | CPU |
| ONNX INT8 | 1.00 GB | 8 GiB | CPU |
| ONNX FP16 | 1.61 GB | 10 GiB | CPU |
| Official PyTorch FP32 | 3.27 GB | 12 GiB | Apple Silicon MPS or CPU on supported Linux and Windows systems |
| MLX 4-bit | 1.14 GB | 12 GiB | Apple Silicon GPU |
| MLX 8-bit | 1.45 GB | 12 GiB | Apple Silicon GPU |
| MLX BF16 | 2.04 GB | 12 GiB | Apple Silicon GPU |
| MLX FP32 | 3.27 GB | 16 GiB | Apple Silicon GPU |

For this integration, macOS requires Apple Silicon and macOS 14 or newer. Setup compares estimated working memory against physical RAM minus a 4 GiB fallback reserve and current available RAM when the OS reports it. On macOS, Setup withholds a recommendation during elevated memory pressure. It prefers native Apple GPU packages on compatible hardware and lower-memory ONNX packages for CPU-only systems. It preserves 10 GiB on the startup volume, in addition to the model's installation workspace when both use that volume. These are Vajin's initial thresholds. Memory and latency estimates require benchmarks on each runtime and hardware combination.

The Setup speech test records cold-start wall time, audio duration, and peak process memory on macOS and Linux. MLX also reports its peak allocation and Metal's suggested working-set limit. On unified memory the process and GPU counters may overlap and are evaluated separately. A measured run exceeding a memory budget or taking longer than the generated sample is excluded from the recommendation. A measured model that passes those checks takes priority over estimates. The result is local to the hardware, pinned model revision, and installed runtime. A short cold-start test is a responsiveness check and cannot predict sustained throughput across longer scripts.

The pinned [OmniVoice-MLX runtime](https://github.com/ailuntx/OmniVoice-MLX) runs the model on the Apple GPU and the audio tokenizer on the CPU. The 4-bit and 8-bit packages use dense FP16 weights after loading. Their smaller files save download and storage space. Allow an estimated 4 GB of additional installation workspace for the shared MLX runtime on first install.

The app pins upstream revisions and verifies both Git blobs and large-file hashes when importing or downloading packages. Each package can be removed independently. Dependencies are isolated from Chatterbox and shared by packages of the same backend. Existing Fish files and history remain on disk.

Synthesis uses local weights with Persian selected explicitly. Save the exact transcript with each reference recording in Voices to use it in OmniVoice. Synthesis reads the saved transcript directly. The Studio exposes diffusion steps, speed, guidance scale, and optional seed. OmniVoice recognizes documented inline non-verbal tags such as `[laughter]` and `[sigh]`.
