"""Format ranked lookup hits for progressive row expansion."""

from __future__ import annotations

import json
import sys
from typing import Any, Dict, List


def search_page(ranked: List[Dict[str, Any]]) -> str:
    """One JSON array of previews. Keep the id intact so row expansion works."""
    lines = []
    for row in ranked[:5]:
        hit = {key: row.get(key) for key in ("id", "title", "subfeature", "verdict", "score", "why")}
        title = str(hit["title"] or row.get("story") or "")
        why = str(hit["why"] or "")
        # Share the remaining byte budget between the remaining candidates. Limit
        # descriptive text first. An unusually long locator must never be clipped.
        remaining = min(5, len(ranked)) - len(lines)
        space = 2000 - 4 - sum(len(line) + 2 for line in lines)
        available = space // remaining - 2
        for width in (160, 100, 64, 32, 16, 0):
            hit["title"] = title if len(title) <= width else title[:width] + "…"
            hit["why"] = why if len(why) <= width else why[:width] + "…"
            line = json.dumps(hit, separators=(",", ":"))
            if len(line) <= available:
                lines.append(line)
                break
        else:
            # A very long feature id is still available through --row.
            hit["subfeature"] = None
            line = json.dumps(hit, separators=(",", ":"))
            if len(line) <= space - 2:
                lines.append(line)
            else:
                print("find: remaining identifiers exceed the search preview budget; narrow the query",
                      file=sys.stderr)
                break
    return "[" + ",\n".join(lines) + "]"
