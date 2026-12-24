"""Application entry point for KelvinRF RF Receiver Workbench."""

from __future__ import annotations

# Lepto entry point: krataei to startup xwris logikh edw wste h efarmogh na
# trexei omoia apo script, Python module kai PyInstaller executable.
from src.app import main

if __name__ == "__main__":
    # Ekteloume to exit code tou Qt event loop gia swsto status sto OS/CI.
    raise SystemExit(main())
