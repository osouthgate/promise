"""Format ranked lookup hits for progressive row expansion."""

from __future__ import annotations

import json
import sys
from typing import Any, Dict, List, Optional


MAX_HITS = 5
MAX_BYTES = 2000


def _fit_preview(hit: Dict[str, Any], available: int, *, minimum_width: int = 0) -> Optional[str]:
    title, why = hit["title"], hit["why"]
    for width in (160, 100, 64, 32, 24, 20, 16, 0):
        if width < minimum_width:
            break
        preview = dict(hit,
                       title=title if len(title) <= width else title[:width] + "…",
                       why=why if len(why) <= width else why[:width] + "…")
        # JSON escapes non-ASCII text so counting characters also counts UTF-8 bytes.
        line = json.dumps(preview, ensure_ascii=True, separators=(",", ":"))
        if len(line) <= available:
            return line
    return None


def search_page(ranked: List[Dict[str, Any]]) -> str:
    """One JSON array of previews. Keep the id intact so row expansion works."""
    candidates = ranked[:MAX_HITS]
    lines = []
    # Reserve the CLI's trailing newline and allow each newline to become CRLF.
    space = MAX_BYTES - len(candidates) - 1
    for index, row in enumerate(candidates):
        hit = {key: row.get(key) for key in ("id", "title", "subfeature", "verdict", "score", "why")}
        if row.get("evidenceMode") == "recorded":
            hit["evidenceMode"] = "recorded"
        hit["title"] = str(hit["title"] or row.get("story") or "")
        hit["why"] = str(hit["why"] or "")
        available = space // (len(candidates) - index) - 2
        line = _fit_preview(hit, available, minimum_width=16)
        if line is None:
            # Omit long subfeature IDs whole. The row still carries that locator.
            hit["subfeature"] = None
            line = _fit_preview(hit, available) or _fit_preview(hit, space - 2)
        if line is None:
            print("find: remaining identifiers exceed the search preview budget; narrow the query",
                  file=sys.stderr)
            break
        lines.append(line)
        space -= len(line) + 2
    return "[" + ",\n".join(lines) + "]"


def preview_encoding(encoding: str) -> str:
    """Use UTF-8 if the console encoding expands printable ASCII or LF."""
    probe = b"\n" + bytes(range(32, 127))
    return encoding if probe.decode("ascii").encode(encoding) == probe else "utf-8"


def configure_preview_stdout() -> str:
    encoding = preview_encoding(sys.stdout.encoding or "utf-8")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding=encoding, newline="\n", errors="replace")
    return encoding
