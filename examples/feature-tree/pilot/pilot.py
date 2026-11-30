#!/usr/bin/env python3
"""Point the example at the same reader a project installs with start_map.py."""

from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parents[2] / "skills/promise/templates/starter-map"))
from capability_find import main


if __name__ == "__main__":
    sys.exit(main(["--map", str(ROOT / "map.json"), *sys.argv[1:]]))
