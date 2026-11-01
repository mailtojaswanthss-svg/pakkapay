"""Make NVIDIA's pip-installed CUDA DLLs visible before Paddle is imported.

On Windows the Paddle GPU wheel doesn't bundle CUDA. The `nvidia-*-cu12` wheels
(see pyproject's `ocr` group) put the DLLs under site-packages/nvidia/*/bin;
Paddle loads them by name, so their folders must be on PATH. Call
`prepare_cuda_dlls()` before `import paddle`. It does nothing elsewhere.
"""

import os
import sys
from pathlib import Path


def nvidia_dll_dirs() -> list[Path]:
    try:
        import nvidia  # namespace package from the nvidia-*-cu12 wheels
    except ImportError:
        return []
    roots = [Path(p) for p in nvidia.__path__]
    return sorted(d for root in roots for d in root.glob("*/bin") if d.is_dir())


def prepare_cuda_dlls() -> list[Path]:
    """Add the CUDA DLL folders to PATH (Windows only). Returns the folders added."""
    if sys.platform != "win32":
        return []
    dirs = nvidia_dll_dirs()
    current = os.environ.get("PATH", "")
    missing = [str(d) for d in dirs if str(d) not in current]
    if missing:
        os.environ["PATH"] = os.pathsep.join([*missing, current])
    for d in dirs:
        os.add_dll_directory(str(d))
    return dirs
