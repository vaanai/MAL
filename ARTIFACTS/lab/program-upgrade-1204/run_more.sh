#!/bin/sh
W=/data2/mal/wt/a3-repin-1204/ARTIFACTS/lab/program-upgrade-1204
B=/data2/mal/scratch/a3-repin-1204; export UPGRADE_RAW=$B/raw
PY=/data/mal/venv/bin/python
cd $W
SAMPLE=post $PY s22_complete_events.py > $B/s22_post.log 2>&1
SAMPLE=pre UPGRADE_RAW=$B/raw_pre $PY s22_complete_events.py > $B/s22_pre.log 2>&1
$PY s38_new_pool_swaps.py > $B/s38.log 2>&1
echo done > $B/more.done
