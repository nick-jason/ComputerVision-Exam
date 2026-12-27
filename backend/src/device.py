"""Device selection helpers: CUDA when available, CPU otherwise."""

from __future__ import annotations

import torch


def resolve_device(preference: str = "auto") -> str:
    """Map a config/CLI preference ('auto' | 'cuda' | 'cpu') to a device string."""
    pref = (preference or "auto").strip().lower()
    if pref in ("cuda", "gpu", "cuda:0"):
        if not torch.cuda.is_available():
            print("[device] CUDA requested but not available; falling back to CPU.")
            return "cpu"
        return "cuda:0"
    if pref == "cpu":
        return "cpu"
    return "cuda:0" if torch.cuda.is_available() else "cpu"


def is_cuda(device: str) -> bool:
    return device.startswith("cuda")


def configure_torch(device: str, benchmark: bool = True) -> None:
    """Set cuDNN benchmark mode.

    On: autotunes on first inference (slow startup, faster steady state).
    Off: fast startup, slower steady state. Configurable via
    ``inference.cudnn_benchmark`` in config.yaml.
    """
    if is_cuda(device):
        torch.backends.cudnn.benchmark = bool(benchmark)


def describe(device: str) -> str:
    """Human-readable device label used in the HUD and console output."""
    if is_cuda(device) and torch.cuda.is_available():
        index = torch.device(device).index or 0
        return f"CUDA ({torch.cuda.get_device_name(index)})"
    return "CPU"
