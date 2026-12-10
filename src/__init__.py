"""KelvinRF — Receiver Noise & Link Margin Workbench."""

from __future__ import annotations

from pathlib import Path
import sys

APP_NAME = "KelvinRF"
APP_VERSION = "1.0.0"
APP_CREATORS: tuple[str, ...] = (
    "Alex Kalampoukas",
    "Ioannis Arsenios Nikolaou",
)
APP_AUTHOR = ", ".join(APP_CREATORS)
APP_UNIVERSITY = "Hellenic Mediterranean University"
APP_LAB = "Satellite Communications Lab"
APP_REPO_URL = "https://github.com/AlexKalamp/KelvinRF"


def get_asset_path(filename: str) -> Path:
    """Resolve an asset file path across source checkouts and PyInstaller bundles."""
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        base_dir = Path(sys._MEIPASS)  # type: ignore[attr-defined]
    else:
        base_dir = Path(__file__).resolve().parent.parent
    return base_dir / "assets" / filename


__all__ = [
    "APP_AUTHOR",
    "APP_CREATORS",
    "APP_LAB",
    "APP_NAME",
    "APP_REPO_URL",
    "APP_UNIVERSITY",
    "APP_VERSION",
    "get_asset_path",
]
