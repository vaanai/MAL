#!/bin/sh
# Offline/chain checks after the fetch (after the last sample block): s22, s38, s24-s26, s37, s39-s44, s02 (pins to scratch).
W=/data2/mal/wt/a3-repin-1204/ARTIFACTS/lab/program-upgrade-1204; B=/data2/mal/scratch/a3-repin-1204
cd $W; PY=/data/mal/venv/bin/python; export UPGRADE_RAW=$B/raw
./run_more.sh
for s in s24_stage2_checks s25_migration_bar_d s26_check_m3_bar_d2 s37_t3_tax_idl_global s39_tax_fields_cpi s40_unknown_fees_disc s41_n1_pool_checks s42_tax_exempt_creator s43_sol_x_mint s44_custom13_new_pool_sells s02_write_pins; do
  $PY $s.py > $B/$s.log 2>&1; echo "$s rc=$?" >> $B/rest.rc
done
touch $B/rest.done
