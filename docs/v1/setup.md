# Setup

Tested on Windows 11 with an RTX 4060 Laptop GPU (8 GB), driver 581.80 (CUDA 13.0).

## 1. Python environment

```bash
uv sync                         # Python 3.12 venv with dev + ocr groups
uv run pre-commit install       # lint, types and "no private data" checks on every commit
```

`uv sync --no-group ocr` skips the multi-GB GPU stack (CI does this).

### PaddlePaddle GPU on Windows

The `ocr` group installs `paddlepaddle-gpu==3.2.0` from Paddle's CUDA 12.6 index. The Windows wheel doesn't bundle CUDA, so the group also installs NVIDIA's `nvidia-*-cu12` pip wheels (cuBLAS, cuDNN, ...) inside the venv. `invoiceguard.extraction.gpu.prepare_cuda_dlls()` puts them on PATH before Paddle is imported. **No system-wide CUDA Toolkit is needed.** Any driver ≥ 550 works.

## 2. Ollama (local LLMs)

```powershell
setx OLLAMA_MODELS "F:\devtools\ollama-models"      # keep multi-GB models off a full C: drive
winget install --id Ollama.Ollama -e --location "F:\devtools\Ollama"
ollama pull qwen3.5:9b      # ~6.6 GB, main local model
ollama pull qwen3.5:4b      # ~3.3 GB, fits in VRAM alongside other apps
ollama pull glm-ocr:q8_0    # ~1.8 GB, document parser
```

Model tags live in `config/settings.yaml` under `models`.

## 3. Tesseract (baseline OCR)

```powershell
winget install --id UB-Mannheim.TesseractOCR -e
```

If it's not on PATH, set `TESSERACT_CMD` in `.env` (see `.env.example`).

## 4. Check everything

```bash
uv run invoiceguard doctor
```

It reports OK / WARN / FAIL for: Python, settings, GST config verification, disk space, GPU, PaddlePaddle GPU math, Tesseract, Ollama and its models, and the privacy mode.

## 5. Database

```bash
uv run invoiceguard migrate      # creates/upgrades the schema (Alembic)
uv run invoiceguard load-db      # migrate + load the generated dataset
```

## Machine-specific notes (this laptop)

- C: was 99% full, so Ollama (`F:\devtools\Ollama`), its models (`F:\devtools\ollama-models`) and the uv cache (`F:\devtools\uv-cache`, via `UV_CACHE_DIR`) live on F:.
- About 3.8 GB of the 8 GB of VRAM is used by other apps. `qwen3.5:9b` then runs partly on CPU (slower), while `qwen3.5:4b` fits fully on the GPU.
