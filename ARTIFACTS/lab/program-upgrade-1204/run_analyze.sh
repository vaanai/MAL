#!/bin/sh
W=/data2/mal/wt/a3-repin-1204/ARTIFACTS/lab/program-upgrade-1204
S=/data2/mal/scratch/a3-repin-1204
cd $W
while [ ! -f $S/fetch.done ]; do sleep 5; done
PY=/data/mal/venv/bin/python
export UPGRADE_RAW=$S/raw
SAMPLE=post $PY s06_parity.py > $S/s06_post.log 2>&1
SAMPLE=pre UPGRADE_RAW=$S/raw_pre $PY s06_parity.py > $S/s06_pre.log 2>&1
SAMPLE=premig $PY s06_parity.py > $S/s06_premig.log 2>&1
$PY s14_mayhem_parity.py > $S/s14.log 2>&1
$PY s17_pumpswap_events.py > $S/s17.log 2>&1
$PY s12_pins_table.py > $S/s12.log 2>&1
$PY s13_summary.py > $S/s13.log 2>&1
$PY s08_universe_split.py > $S/s08.log 2>&1
$PY s18_instruction_shapes.py > $S/s18.log 2>&1
$PY s20_failed_shape_txs.py > $S/s20.log 2>&1
$PY s11_migration_economics.py > $S/s11.log 2>&1
$PY s19_fee_triples_extended_pre.py > $S/s19.log 2>&1
echo done > $S/analyze.done
