#!/bin/bash
# The project pins an old promise release.
set -euo pipefail
cat > .claude/settings.json <<'JSON'
{
  "extraKnownMarketplaces": {
    "promise": {
      "source": { "source": "github", "repo": "osouthgate/promise", "ref": "v1.44.1" }
    }
  },
  "enabledPlugins": { "promise@promise": true }
}
JSON
