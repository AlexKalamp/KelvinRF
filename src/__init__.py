"""KelvinRF — Receiver Noise & Link Margin Workbench."""

from __future__ import annotations

from pathlib import Path
import sys

APP_NAME = "KelvinRF"
APP_VERSION = "1.1.5"
APP_CREATORS: tuple[str, ...] = (
    "Alex Kalampoukas",
    "Ioannis Arsenios Nikolaou",
)
APP_AUTHOR = ", ".join(APP_CREATORS)
APP_UNIVERSITY = "Hellenic Mediterranean University"
APP_LAB = "Satellite Communications Lab"
APP_REPO_URL = "https://github.com/AlexKalamp/KelvinRF"


def get_asset_path(filename: str) -> Path:
    """Resolve an asset file path across source checkouts, wheels, and PyInstaller bundles."""
    # Sta PyInstaller builds (sys.frozen), ta bundled assets aposympiezontai
    # ston proswrino fakelo sys._MEIPASS anti gia to directory tou source code.
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS) / "assets" / filename  # type: ignore[attr-defined]
    # Se kanoniko checkout h pip install, xrhsimopoioume to topiko assets/ dipla sto src/.
    return Path(__file__).resolve().parent / "assets" / filename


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
