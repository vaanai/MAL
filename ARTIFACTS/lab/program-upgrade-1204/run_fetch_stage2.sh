#!/bin/sh
# Stage-2 fetch (declared in rule commit 57d58845 section 3). Starts NO EARLIER than 2026-12-05T03:00:00Z.
# A2: 24 anchors x 10 blocks from A1 hi (477516090, out/s05_plan_a1.json) + 1000 to latest - 1000 -> raw_a2.
# M2: next 40 settled migrations after M's last slot (477483150, max slot of out/s10_migrate_sample_m.json post) -> raw_m2
# (separate RAW so stage-1 raw/migrate_index.json is not overwritten).
W=/data2/mal/wt/a3-repin-1204/ARTIFACTS/lab/program-upgrade-1204
B=/data2/mal/scratch/a3-repin-1204
cd $W || exit 1
[ "$(date -u +%s)" -ge "$(date -u -d 2026-12-05T03:00:00Z +%s)" ] || { echo "too early"; exit 1; }
date -u > $B/fetch2_start.txt
PY=/data/mal/venv/bin/python
SAMPLE=a2 A1_HI=477516090 UPGRADE_RAW=$B/raw_a2 $PY -B s05_fetch_sample.py > $B/s05_a2.log 2>&1; echo "a2 rc=$?"
SAMPLE=m2 M_LAST_SLOT=477483150 UPGRADE_RAW=$B/raw_m2 $PY -B s10_fetch_migrate_sample.py > $B/s10_m2.log 2>&1; echo "m2 rc=$?"
date -u > $B/fetch2_end.txt
touch $B/fetch2.done
tail -3 $B/s05_a2.log; tail -3 $B/s10_m2.log
