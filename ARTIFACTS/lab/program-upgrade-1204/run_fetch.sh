#!/bin/sh
# Stage-1 fetch. Start NO EARLIER than 2026-12-04T21:00:00Z (the script refuses before that).
W=/data2/mal/wt/a3-repin-1204/ARTIFACTS/lab/program-upgrade-1204
B=/data2/mal/scratch/a3-repin-1204
cd $W
[ "$(date -u +%s)" -ge "$(date -u -d 2026-12-04T21:00:00Z +%s)" ] || { echo "too early"; exit 1; }
date -u > $B/fetch_start.txt
PY=/data/mal/venv/bin/python
SAMPLE=a1 UPGRADE_RAW=$B/raw $PY -I s05_fetch_sample.py > $B/s05_a1.log 2>&1
SAMPLE=pre UPGRADE_RAW=$B/raw_pre $PY -I s05_fetch_sample.py > $B/s05_pre.log 2>&1
SAMPLE=m UPGRADE_RAW=$B/raw $PY -I s10_fetch_migrate_sample.py > $B/s10.log 2>&1
date -u > $B/fetch_end.txt
touch $B/fetch.done
