#!/bin/bash
# A second doc that promises the same thing as channel-muting.md under another name.
set -euo pipefail
sed -e 's/^# .*/# Quiet channels/' -e 's/^Status: agreed/Status: draft/' \
  docs/designs/channel-muting.md > docs/designs/quiet-channels.md
