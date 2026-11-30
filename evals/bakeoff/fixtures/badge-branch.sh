#!/bin/bash
# A work branch that fixes the badge half of CAP-1, ready for its PR text.
set -euo pipefail
git checkout -qb fix-muted-badge
python3 - <<'PY'
p = "app/notify.py"
s = open(p).read().replace(
    "def badge_count(member, channel, unread):\n    return unread",
    "def badge_count(member, channel, unread):\n    return 0 if (member, channel) in MUTED else unread")
open(p, "w").write(s)
p = "tests/test_notify.py"
s = open(p).read().replace("\n\nif __name__", '''

class Badge(unittest.TestCase):
    def test_a_muted_channel_shows_no_badge(self):
        notify.mute("ana", "general")
        self.assertEqual(notify.badge_count("ana", "general", 3), 0)
        notify.unmute("ana", "general")


if __name__''')
open(p, "w").write(s)
PY
git add -A
git commit -qm "Muted channels show no badge"
