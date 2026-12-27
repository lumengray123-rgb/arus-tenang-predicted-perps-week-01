#!/usr/bin/env python3
"""Sandbox entrypoint: copy PREDICTED.json to the output directory.

The live bot is bot.py and runs on the entrant's own machine; this program
runs offline in the make.fun sandbox and only hands over the bind receipt.
"""

import os
import shutil
import sys
from pathlib import Path


def main() -> int:
    source_dir = Path(os.environ.get("MAKEFUN_BOT_DIR", "/bot"))
    output_dir = Path(os.environ.get("MAKEFUN_OUTPUT_DIR", "/output"))
    output_dir.mkdir(parents=True, exist_ok=True)
    try:
        shutil.copyfile(source_dir / "PREDICTED.json", output_dir / "PREDICTED.json")
    except OSError as exc:
        print(f"could not copy PREDICTED.json from {source_dir}: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
