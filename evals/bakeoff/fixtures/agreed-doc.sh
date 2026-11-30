#!/bin/bash
# An agreed outcome doc with no map yet, ready to be armed (red tests first).
set -euo pipefail
mkdir -p docs/designs
cp "$PROMISE_REPO/examples/minimap/docs/designs/channel-muting.md" docs/designs/channel-muting.md
