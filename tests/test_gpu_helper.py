import os
import sys

import pytest

from invoiceguard.extraction.gpu import nvidia_dll_dirs, prepare_cuda_dlls


@pytest.mark.skipif(sys.platform != "win32", reason="CUDA DLL setup is Windows-only")
def test_cuda_dll_folders_are_put_on_path() -> None:
    dirs = prepare_cuda_dlls()
    if not nvidia_dll_dirs():
        pytest.skip("ocr group not installed")
    assert dirs
    path = os.environ["PATH"]
    assert all(str(d) in path for d in dirs)
    assert any(d.parent.name == "cublas" for d in dirs)


def test_noop_elsewhere(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "platform", "linux")
    assert prepare_cuda_dlls() == []
