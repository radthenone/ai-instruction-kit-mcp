#!/usr/bin/env python3
"""Cienki wrapper: przenieś ``## Ścieżki`` z overlayu do ``paths:`` Profilu (#777).

Logika żyje w ``src/guides/project_paths.py``; bootstrap podaje env ``PROFILE`` i ``OVERLAY``.
"""

from __future__ import annotations

import sys
from pathlib import Path

if __name__ == "__main__":
    kit_root = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(kit_root / "src"))
    from guides.project_paths import main

    raise SystemExit(main())
