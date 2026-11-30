#!/bin/bash
# The same chat app in TypeScript, tested with Node's own runner (node --test, no installs).
# Runs after make-project.sh: swaps the Python files for TypeScript ones and points the
# config's test command and any map row at them.
set -euo pipefail
rm -f app/notify.py app/checkout.py tests/test_notify.py tests/__init__.py
cat > app/notify.ts <<'TS'
// Notifications for channel messages.

export const MUTED = new Set<string>();

const key = (member: string, channel: string): string => `${member}#${channel}`;

export function mute(member: string, channel: string): void {
  MUTED.add(key(member, channel));
}

export function unmute(member: string, channel: string): void {
  MUTED.delete(key(member, channel));
}

export function shouldPush(member: string, channel: string): boolean {
  return !MUTED.has(key(member, channel));
}

export function badgeCount(member: string, channel: string, unread: number): number {
  return unread;
}
TS
cat > app/checkout.ts <<'TS'
// Checkout totals.

export type Item = { price: number; qty: number };

export function total(items: Item[]): number {
  return items.reduce((sum, item) => sum + item.price * item.qty, 0);
}
TS
cat > tests/notify.test.ts <<'TS'
import { test } from "node:test";
import assert from "node:assert/strict";
import { mute, unmute, shouldPush } from "../app/notify.ts";

test("a muted channel sends no push", () => {
  mute("ana", "general");
  assert.equal(shouldPush("ana", "general"), false);
  unmute("ana", "general");
  assert.equal(shouldPush("ana", "general"), true);
});
TS
python3 - <<'PY'
import json, os
p = ".claude/promise.config.json"
if os.path.exists(p):
    c = json.load(open(p))
    c["commands"] = {"typeCheck": None, "test": "node --test", "lint": None}
    json.dump(c, open(p, "w"), indent=2)
m = "docs/capabilities/map.json"
if os.path.exists(m):
    d = json.load(open(m))
    for r in d["rows"]:
        r["tests"] = ["tests/notify.test.ts::a muted channel sends no push" if "test_notify" in t else t for t in r.get("tests", [])]
    json.dump(d, open(m, "w"), indent=2)
    open(m, "a").write("\n")
PY
