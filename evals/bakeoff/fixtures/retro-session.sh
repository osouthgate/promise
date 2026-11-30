#!/bin/bash
# An earlier, made-up session where a promise script refused the same call three times.
set -euo pipefail
mkdir -p sessions
python3 - <<'PY'
import json
cmd = 'python3 "${CLAUDE_SKILL_DIR}/scripts/check.py" --row CAP-9'
lines = [{"type": "user", "origin": {"kind": "human"}, "message": {"role": "user", "content": "/promise check CAP-9"}}]
for n in range(3):
    lines.append({"type": "assistant", "message": {"role": "assistant", "content": [
        {"type": "tool_use", "id": f"t{n}", "name": "Bash", "input": {"command": cmd}}]}})
    lines.append({"type": "user", "message": {"role": "user", "content": [
        {"type": "tool_result", "tool_use_id": f"t{n}", "is_error": True,
         "content": "Exit code 2\ncheck.py: refused: no row CAP-9 in the map"}]}})
open("sessions/earlier.jsonl", "w").write("".join(json.dumps(l) + "\n" for l in lines))
PY
