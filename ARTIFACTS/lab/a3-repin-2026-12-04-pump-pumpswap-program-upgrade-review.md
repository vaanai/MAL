# Review: pump AND PumpSwap program redeploys of 2026-12-04 (PumpSwap D_swap slot 477469907 at 18:11:46Z; pump D_pump slot 477469970 at 18:11:59Z), stage-1 re-pin review

Builder: Claude worker, 2026-12-04 (started `date -u` 19:58Z), mal-research-0 worktree. Public RPC (api.mainnet-beta.solana.com) and unauthenticated GitHub only. 0 Helius credits, no key or env file. No tape, arena, book, ledger, shadow, declog, tip, bridge or FLOOR live file opened; no price path, outcome or P&L computed. Scripts and small outputs: `ARTIFACTS/lab/program-upgrade-1204/` (`out/*.json`); raw responses off-repo in `/data2/mal/scratch/a3-repin-1204/`. No transaction was built, signed, simulated or sent by this builder. No sentence here says any book makes money; no book has cleared the promotion gate.

Standard: `/data/mal/hunt-1008/ops/QP-RULING-1204-a3-repin-dual.md` (sha256 456b097d27f0cc4c9b77deea2371a89468e0ecb114f23cc52227accf5800242f), Q1 bars and Q2 two-stage. Seals: `push-1016/hunt30/SEALS-BRIEF.md` (sha256 prefix 79de09b2, checked).

## Verdict

(to be filled after the stage-1 run; this commit is the sample rule only)

## 3. Sample rule and stage-2 declaration, DECLARED BEFORE ANY SAMPLE FETCH (ruling Q1 item 1, Q2)

Declared at the commit that adds this section together with `program-upgrade-1204/s05_fetch_sample.py`, `s10_fetch_migrate_sample.py` and `s22_complete_events.py` (the code is the rule; the scripts are adapted from `program-upgrade-1128/` and `-1121/`, constants changed only). At this commit no block, migration transaction or pool account of any sample has been fetched. Chain facts read before 21:00Z: the manager's write enumeration (job #3914, section 8) only.

Constants: `D_swap` = 477469907 (2026-12-04T18:11:46Z, the EARLIEST write, `E`), `D_pump` = 477469970 (18:11:59Z), `D` = `D_pump`. "Post" = slot `D`+150 = 477470120 or later. Old pins: pump 474715515 (c6dd30fd...), PumpSwap 471854493 (92d73e65...). New sha256: pump ce1f8c2fd95de67d04fbf80ba55fb9ae7278edadae43257e81b319cac2794173, PumpSwap a893b91a78340db4a857d038d527a4b16292e64136760739e06b7889bd8f6ee0, data_len 10485760 both (from the ruling; re-read by s01).

### Stage 1
- **CHAIN-ONLY.** No tape, `/data/mal/arena*`, `/data2/mal/arena-tip-feed`, `/var/lib/mal*`, book, ledger, shadow, declog, tip, bridge or FLOOR file is opened. Anchors are slot numbers only.
- **A1 (post):** 24 anchors evenly spaced (integer `lo + (hi-lo)*i//23`) between `D`+150 and (latest finalized slot at run time, `getSlot`) minus 1000; at each anchor the first 10 non-skipped slots at or after the anchor (`getBlock`, finalized, full, maxSupportedTransactionVersion 1). Target 240 blocks. The fetch starts NO EARLIER than 2026-12-04T21:00:00Z (`date -u` checked at the run) so that anchors span every UTC hour from `D` to the fetch (hours 18, 19, 20 at least). Every successful tx touching pump, PumpSwap or fees is in the sample. Stage-1 bars: >= 120 blocks from `D`+150; >= 3 distinct UTC hours; >= 6,000 successful pump/PumpSwap txs; WSOL-only Buy+Sell >= 1,000; CreateEvent >= 10; migration and CreatePool events through M; every PumpSwap event type seen in P appears in A1 or M (a type absent from both is named, not a fail).
- **P (pre control):** 12 anchors evenly spaced between `E`-60000 and `E`-600 (`E` = 477469907), 10 non-skipped blocks each (`SAMPLE=pre`). Every block ends at least 150 slots before `D_swap`, so before 18:11:46Z. Bar: >= 100 blocks over >= 5 distinct UTC hours. It lies after `S_lo` (a slot at or before 2026-12-04T07:00Z) on the manager's quoted 07:10Z record (pump 474715515, PumpSwap 471854493, `pins_changed` clear), as the ruling requires.
- **M (post migrate sample):** candidates = successful signatures of `mon.MIGRATION_FEE_ACCOUNT` paged back from now (MIGRATE_K rule, up to 40 pages); M = the first 40 settled (blockTime <= now - 480 s) candidates with slot >= `D`+150, oldest first, each fetched whole, kept when `parse_migrate_tx` reads a CompletePumpAmmMigrationEvent. Bars: >= 10 usable and 5 WSOL (stage 1, the allowed (S) shortfall; the full bar is stage 2 M2 = 40 under D2). **M_pre:** the last 40 candidates with slot <= `E`-150 = 477469757, same keep rule, bar >= 10.
- **Frozen decoder:** the three EXP027_DECODER_REF blobs (`observe/trade_decode.py` 238942a6, `observe/trade_store.py` ea4e11ed, `tools/pump_history_backfill.py` 9a8bebb3) via `rows_from_block(event_v=True)` and `records_from_logs(event_v=True)`. **Independent decode:** `s06_parity.py` (borsh walker on the docs IDLs, no `observe/` code). Non-decode = N1-N6 of `a3-repin-2026-10-21-program-upgrade-review.md` section 3; bar 0 unexplained.
- **C3' parity, both programs (1115 (b)):** prefix parity pre vs post on EVERY PumpSwap event type seen; trailing counts (BuyEvent / SellEvent / WithdrawEvent 8, others 0 per `tools/a3_redeploy_pins.json`; unpinned types post equals pre); the 8-byte field 0; Token-2022 plus WSOL mint owner; reserve and virtual-reserve parity on Buy and Sell.
- **(c1) instruction shapes:** from A1, M, P: every successful WSOL PumpSwap `buy`, `buy_exact_quote_in`, `sell` (top-level or inner): disc, data length, account count, owner program per position (`getMultipleAccounts`, <= 100 accounts per call), against `tools/pumpswap_tx.py` (blob 2c9f6dda): `buy_exact_quote_in` c62e1552b4d9e870 25 bytes 26 accounts, `sell` 33e685a4017f83ad 24 bytes 24 accounts. Report counts (>= 20 + 20 target), failed share in the 1121a form (overall, ex-slippage sell 6004 / buy 6040, per hour). Stage 1 may be short here only if (c2) via job #3913 carries it, counts reported.
- **(c3):** >= 12 aged (24-200 h) pre-deploy pools that FLOOR trades (not the lane's open pools), re-read: owner, length, discriminator, `pumpswap_tx` pool-state offsets, `is_mayhem_mode` (243).
- **F4 / F5 (1121):** pfee CPI share and shape on PumpSwap swaps; fee triples (lp, protocol, coin_creator) on WSOL Buy/Sell against R' = P + M_pre + extended pre set (`s19`) + {20,0,5}, totals, 0 above the R' max, mean <= P + 5 bps.
- **Pump (1128 T1-T6):** T1 docs_changed false, disclose no docs commit; T2 IDL sha256 of pump, pump_amm, pump_fees against a6c28543..., b7d8c57a..., 6b9fa3ec...; T3 full IDL diff for any change (pump_amm: name `buy_exact_quote_in`, `sell`, CreatePool, BuyEvent, SellEvent, pool account); T4 `block0_tax_bps` read at a slot after the last sample (must be 0), tax and fee fields 0 n of n in A and M; T5 appended-only after every offset the frozen decoder reads, 0 inequalities, no discriminator change, appended fields named, any tax or fee field 0, for pump AND PumpSwap events; T6 as 1128.
- **New-binary pools N1-N4:** N1 >= 10 post WSOL pools vs >= 10 M_pre pools; N2 >= 10 + 10 third-party swaps on new-binary pools (stage 1 may be 5 + 5 if keyless sims fill 3 + 3); N3 failed share hour-matched; N4 >= 20 mints.
- **ADD1 C (CompleteEvent, `s22`):** post keep slot >= 477470120, K = 8 (stage 1 may keep >= 2, every bar met); pre keep slot <= 477469757, 5 kept. 0 field inequalities, blob 144 bytes, trailing 0 equal to pre, 0 unknown discriminators.
- **ADD1 D / 1116 D2 (migration economics, `s25`, `s26`, `s43`):** medians equal pre's to the lamport, pool_migration_fee constant, every post value in the range of the pre union (this review's M_pre plus the 1114, 1115, 1121 and 1128 reviews' pre and post data).
- **(c2):** keyless-sim evidence is the manager's job #3913 (not re-run); see section 11.

### Stage 2 (declared here, before any stage-1 fetch; due 2026-12-05T15:00:00Z)
Not run by this PR.
- **A2:** `SAMPLE=a2 A1_HI=<hi of out/s05_plan_a1.json> s05_fetch_sample.py`: 24 anchors x 10 non-skipped blocks evenly spaced between (A1 hi + 1000) and (latest finalized) - 1000, run after 2026-12-05T03:00Z so that A1 + A2 cover >= 240 blocks over >= 10 distinct UTC hours post `D` (through 2026-12-05T03Z).
- **M2:** `SAMPLE=m2 M_LAST_SLOT=<last slot of M> s10_fetch_migrate_sample.py`: the next 40 settled migrations after M (40, under D2).
- N2 (10 + 10), ADD1 C (K = 8, >= 5 kept) and (c1) (20 + 20 and failed-share form) at full count; F5 and every item-6 bar on A1 + A2.
- The result goes into a T1 PR with QP OK at its exact head by 2026-12-05T15:00:00Z; otherwise the manager's lane STOP file (ruling Q2).

## 8. Write enumeration (ruling item 10; manager job #3914, route (b); not run by this builder)

Source: `/data/mal/hunt-1008/ops/manager24/a3-enum-1204-job3914.txt` (sha256 150da2a03c09b20d9c88671aee647fe7a6e5cb4a99345e3a7d816761ae562a54). Clean origin/main d9a7ac65, dirty 0, public RPC, 0 credits, rc 0 for both. `python -m tools.a3_redeploy_check --enum-only <prog> --bounded --fees-pins tools/a3_fees_check_pins.json`.
- PumpSwap (programdata 6naEzKeUuFh1Jeeu51NXQgr5qkXgXtc9WKNct4xynVJc, pinned 471854493): exactly 1 write, new 477469907, 2026-12-04T18:11:46Z, sig 2Y1F3zwyeCRQE3op6xy4PZz2dqsSMepjL5ayfeeY9TVcLcoNE1TBvxHVor6yV6wJoDqqHbK87SQsDBKcfgMT3ZZS, 8 calls, 1 s.
- pump (programdata B5MvUwXdiW1NMM6QFFD3ssPKBujD4zMohncbM73Z2BQu, pinned 474715515): exactly 1 write, new 477469970, 2026-12-04T18:11:59Z, sig dGMaXmp7DYpenHGRBsTBn35D43VrDyKqBUWy7oJ3mrVfWynLJR6ZhmEPDB7Exq7iSctWYaWsVPo5LSkMkPiZKeN, 6 calls, 1 s.
- Neither run reported an authority mismatch or SetAuthority. Bar (exactly one write each): MET on the manager's log.

(Earlier placeholder "manager job (pending)" is superseded by the above.)
