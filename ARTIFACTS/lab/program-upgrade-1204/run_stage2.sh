#!/bin/sh
# Stage 2 analysis driver (QP-RULING-1204 Q2). Runs AFTER fetch2.done (A2 + M2 fetched). Public RPC only, 0 credits, no Helius key.
# Bases (built by s48 by symlink): s2a = A1+A2 (+M+M2 migrations) -> out_stage2; s2b = A2 only (post-T_tax subset) -> out_stage2_a2; s2m = M2 only -> out_stage2_m2.
W=/data2/mal/wt/a3-repin-1204/ARTIFACTS/lab/program-upgrade-1204; S=/data2/mal/scratch/a3-repin-1204; PY="/data/mal/venv/bin/python -B"
cd $W || exit 1
while [ ! -f $S/fetch2.done ]; do sleep 30; done
$PY s48_stage2_bases.py > $S/s48.log 2>&1 || exit 2
mkdir -p $W/out_stage2 $W/out_stage2_a2 $W/out_stage2_m2
LOG=$S/stage2logs; mkdir -p $LOG
# ---- combined A1 + A2
(
export A3_BASE=$S/s2a UPGRADE_RAW=$S/s2a/raw UPGRADE_OUT=$W/out_stage2
# RPC stream
$PY s50_global_reread.py > $LOG/s50.log 2>&1
SAMPLE=post $PY s22_complete_events.py > $LOG/s22_post.log 2>&1
SAMPLE=pre UPGRADE_RAW=$S/s2a/raw_pre $PY s22_complete_events.py > $LOG/s22_pre.log 2>&1
$PY s38_new_pool_swaps.py > $LOG/s38.log 2>&1
$PY s18_instruction_shapes.py > $LOG/s18.log 2>&1
$PY s08_universe_split.py > $LOG/s08.log 2>&1
$PY s49_stage2_coverage_triggers.py > $LOG/s49.log 2>&1
touch $LOG/rpc.done ) &
(
export A3_BASE=$S/s2a UPGRADE_RAW=$S/s2a/raw UPGRADE_OUT=$W/out_stage2
SAMPLE=post $PY s06_parity.py > $LOG/s06_post.log 2>&1
SAMPLE=pre UPGRADE_RAW=$S/s2a/raw_pre $PY s06_parity.py > $LOG/s06_pre.log 2>&1
SAMPLE=premig $PY s06_parity.py > $LOG/s06_premig.log 2>&1
$PY s14_mayhem_parity.py > $LOG/s14.log 2>&1
$PY s17_pumpswap_events.py > $LOG/s17.log 2>&1
$PY s19_fee_triples_extended_pre.py > $LOG/s19.log 2>&1
$PY s28_fee_totals.py > $LOG/s28.log 2>&1
$PY s13_summary.py > $LOG/s13.log 2>&1
$PY s20_failed_shape_txs.py > $LOG/s20.log 2>&1
$PY s27_fees_cpi.py > $LOG/s27.log 2>&1
$PY s29_fees_cpi_all.py > $LOG/s29.log 2>&1
$PY s30_sell_failed_share_by_hour.py > $LOG/s30.log 2>&1
SAMPLE=post $PY s39_tax_fields_cpi.py > $LOG/s39_post.log 2>&1
SAMPLE=pre $PY s39_tax_fields_cpi.py > $LOG/s39_pre.log 2>&1
SAMPLE=post $PY s46_quote_transfer_fee_by_quote.py > $LOG/s46_post.log 2>&1
SAMPLE=pre $PY s46_quote_transfer_fee_by_quote.py > $LOG/s46_pre.log 2>&1
$PY s40_unknown_fees_disc.py > $LOG/s40.log 2>&1
$PY s45_trail8_quote.py > $LOG/s45.log 2>&1
touch $LOG/off.done ) &
wait
# s24 needs s22 (RPC stream) -> after both
( export A3_BASE=$S/s2a UPGRADE_RAW=$S/s2a/raw UPGRADE_OUT=$W/out_stage2
  $PY s24_stage2_checks.py > $LOG/s24.log 2>&1 )
# ---- A2 only (post-T_tax subset): F5 and the fee triples
( export A3_BASE=$S/s2b UPGRADE_RAW=$S/s2b/raw UPGRADE_OUT=$W/out_stage2_a2
  $PY s17_pumpswap_events.py > $LOG/a2_s17.log 2>&1
  $PY s19_fee_triples_extended_pre.py > $LOG/a2_s19.log 2>&1
  $PY s28_fee_totals.py > $LOG/a2_s28.log 2>&1
  $PY s45_trail8_quote.py > $LOG/a2_s45.log 2>&1
  SAMPLE=post $PY s46_quote_transfer_fee_by_quote.py > $LOG/a2_s46.log 2>&1 )
# ---- M2 under D2 (1116 D2 items 1-4, 1128 ADD1 section 4 product test)
( export A3_BASE=$S/s2m UPGRADE_RAW=$S/s2m/raw UPGRADE_OUT=$W/out_stage2_m2
  $PY s11_migration_economics.py > $LOG/m2_s11.log 2>&1
  $PY s24_stage2_checks.py > $LOG/m2_s24.log 2>&1
  $PY s25_migration_bar_d.py > $LOG/m2_s25.log 2>&1
  $PY s26_check_m3_bar_d2.py > $LOG/m2_s26.log 2>&1
  $PY s41_n1_pool_checks.py > $LOG/m2_s41.log 2>&1
  $PY s42_tax_exempt_creator.py > $LOG/m2_s42.log 2>&1
  $PY s43_sol_x_mint.py > $LOG/m2_s43.log 2>&1 )
touch $S/stage2.done
