# Review: pump AND PumpSwap program redeploys of 2026-12-04 (PumpSwap D_swap slot 477469907 at 18:11:46Z; pump D_pump slot 477469970 at 18:11:59Z), stage-1 re-pin review

Builder: Claude worker, 2026-12-04 (started `date -u` 19:58Z), mal-research-0 worktree. Public RPC (api.mainnet-beta.solana.com) and unauthenticated GitHub only. 0 Helius credits, no key or env file. No tape, arena, book, ledger, shadow, declog, tip, bridge or FLOOR live file opened; no price path, outcome or P&L computed. Scripts and small outputs: `ARTIFACTS/lab/program-upgrade-1204/` (`out/*.json`); raw responses off-repo in `/data2/mal/scratch/a3-repin-1204/`. No transaction was built, signed, simulated or sent by this builder. No sentence here says any book makes money; no book has cleared the promotion gate.

Standard: `/data/mal/hunt-1008/ops/QP-RULING-1204-a3-repin-dual.md` (sha256 456b097d27f0cc4c9b77deea2371a89468e0ecb114f23cc52227accf5800242f), Q1 bars and Q2 two-stage. Seals: `push-1016/hunt30/SEALS-BRIEF.md` (sha256 prefix 79de09b2, checked).

## Verdict

**Superseded by the ADD1 section below the bars table.** Original builder verdict: STAGE 1: NOT CLEAN (items 1 to 4 below). Everything else is MET or SHORT within the ruling's (S) allowances. All numbers are from `program-upgrade-1204/out/*.json`; the fetch ran 2026-12-04T21:00:56Z to 21:13:02Z (>= 21:00Z, as the rule requires); `s02` pins read at slot 477523506 (2026-12-04T21:23:51Z), after the last sample block (477516099).

1. **T4 NOT MET: pump Global `block0_tax_bps` = 100, must be 0.** `s37` read the Global account at finalized slot 477523382 (offset 1096, same offset as the 1128 review, which read 0 at slot 474898618): `block0_tax_bps` 100, `min_configurable_creator_fee_bps` 30, len 1104 = IDL size, sha256 bc556ef5.... The IDL is unchanged and no program write explains it, so this is a config change by the pump admin after the 1128 read. Event-level evidence in A: `TradeEvent` block0_fee field nonzero 0 of 3033. It is not shown here whether a 100 bps block-0 tax touches FLOOR (aged PumpSwap pools). **To QP.**
2. **T4 also: `quote_transfer_fee` nonzero on 17 of 3033 pump TradeEvents in A** (`s39`). Not traced further by this builder (the 17 coincides in count with item 4's 17 token-quoted events; not verified to be the same events). To QP.
3. **(c3) NOT MET as written.** `s11`: the 24 pool accounts of the 1114 review (about 20 days old, so not in the 24-200 h range) re-read: 24 of 24 same owner, length and discriminator; 10 post pools: owner pAMMBay6..., len 301, disc f19a6d0411b16dbc, coin_creator set 10 of 10, base mint and creator equal to the event 10 of 10. `s41`: M_pre pools (34, canonical address equal 34 of 34) were re-read, but not 12 aged 24-200 h pools that FLOOR trades. The keyless sim #3917 simulated 6 pools aged 29.6 to 56.0 h at the new binary, 6 of 6 `err null`. Needs a stage-2 read of >= 12 aged pools or a QP reading.
4. **1116 D2 item 2 NOT MET as run, MET under the 1128 ADD1 section 3 scope reading.** `s26` item 2: `undecodable_lines_successful` 14, every one `pump_fees` discriminator 83a3d1707b8569eb (unknown event) with ix `228edb706d368517`; `s40`: 2 transactions, top-level fees-program instruction, tx contains neither pump nor pump_amm (post; pre 0), so outside the pump/PumpSwap decode scope exactly as the 1128 review's 6 lines. The 1128 count was 6, now 14 (same two discriminators). QP to confirm the scope reading. `s25` (ADD1 D median clause) prints NOT MET (median sol_amount and initial_liquidity differ from pre's); that clause was replaced by D2 (1121); D2 items 1, 3, 4 and the product test (`s43`: 16 of 16 non-mayhem post within 1e-6, max rel distance 2.06e-08) are MET; every post value is inside the union range.

Disclosures, not failures: 17 PumpSwap Buy/Sell events in A have a NONZERO 8-byte trailing field, all on token-quoted (Prewe...) events, 1 of them in a mixed tx; WSOL-only events: 0 nonzero of 4,223 (pre 0 nonzero). No docs commit came with this redeploy (T1). IDL unchanged, so appended-only checks are vacuous for the IDL (T5): trailing bytes pump TradeEvent 0 of 3033; PumpSwap BuyEvent / SellEvent / WithdrawEvent 8 (4615 / 4454 / 4), others 0, equal to pre and to `a3_redeploy_pins.json`.


(the bars table is in section 5-7 at the end of this file)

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

## 1. Chain facts read before the fetch (s01, s03, s04; ruling T1, T2)

Source: `program-upgrade-1204/out/s01_programdata.json`, `s03_docs_idl.json`, `s04_binary_strings.json` (public RPC, finalized, read at slots 477500240 to 477500269, about 2026-12-04T20:0xZ).
- pump programdata B5MvUwX...: deploy_slot 477469970, sha256 ce1f8c2fd95de67d04fbf80ba55fb9ae7278edadae43257e81b319cac2794173, data_len 10485760, authority present; pinned value 474715515 / c6dd30fd... (not equal, as expected).
- PumpSwap programdata 6naEzKeU...: deploy_slot 477469907, sha256 a893b91a78340db4a857d038d527a4b16292e64136760739e06b7889bd8f6ee0, data_len 10485760; pinned 471854493 / 92d73e65... (not equal, as expected).
- fees programdata 75Uu23mq...: deploy_slot 471854409, sha256 519e166e..., equals pin. The three account pins (bonding_fee_config, pumpswap_fee_config, pumpswap_global_config) equal their pins.
- **T1.** pump-public-docs main = e244b35ba70864c029411e81ed1bbd4dee4d2926 (2026-11-27T23:20:10Z), compare to the pinned head: `identical`, 0 commits ahead, no files changed. `docs_changed` false. **Disclosure: this redeploy came with NO docs commit.**
- **T2.** IDL sha256 main = a6c28543... (pump), b7d8c57a... (pump_amm), 6b9fa3ec... (pump_fees): all three equal the pins. **T3:** no IDL changed, so there is no diff to report (instructions, accounts, events, types, errors: 0 added, removed or changed in `pump_idl_structure_diff_old_vs_new`). Consequence: the IDL cannot tell us what the new binaries do, so decode safety rests on the sample parity of sections 5 to 7; and `buy_exact_quote_in`, `sell`, CreatePool, BuyEvent, SellEvent and the pool account are unchanged on paper only.
- **Binary strings (report-only, s04).** pump c6dd30fd -> ce1f8c2f: printable-run sets identical (63 vs 63, 0 only-old, 0 only-new); 474 of 2560 4 KiB pages differ. PumpSwap 92d73e65 -> a893b91a: 58 vs 58 runs, 0 only-old, 0 only-new; 311 of 2560 pages differ. The string sets did not change; the code did. This is a reading aid, not proof of equal behaviour.

## 11a. Keyless-sim evidence, manager job #3913 (not re-run; ruling Q1 (c2))

Log `/data/mal/hunt-1008/ops/manager24/keyless-sim-1204-job3913.txt` (sha256 cb0e951a320b731c6cfe0abb0dfc7a91085599bfa717c2c989bb548f05b51bbe, 1317 bytes). Quoted lines: `HEAD=b58c512e7aaeb2dac3c35a494274d1bfa0f07d74 dirty=0`; `script_sha256=632e659063d044b06858f74c3ec1f7ef9a7e71956c12d8b66350fc50a6af755d`; `run_utc 2026-12-04T19:45:52Z rpc public`; `blocks read 140; pools with a matching WSOL sell (top-level or inner) 60`; `age-checked 60; aged 24-200 h 13`; six `SIM` lines, all `err null`, `error_log_lines 0`; final `KEYLESS-SIM sells 3 of 3 buys 3 of 3 err_null 6 of 6 rpc_calls 473 distinct_sell_pools 3 -> PASS`.
Shapes in the log: sells `33e685a4017f83ad` 24 bytes 24 accounts; buys `c62e1552b4d9e870` 25 bytes 26 accounts, matching K3 / section 3.
- **#3913 is the first run and does not by itself show the slot or the seller facts** (its log prints no sim slot, no seller or pool identity, and no distinct-buy-pool count; buys were inferred distinct from ages 43.1, 63.4, 89.8 h only). The manager closed that gap with a second run, below. Both logs and the script are copied to `program-upgrade-1204/keyless-sim/`.

### Second run, manager job #3917 (the run quoted for conditions (i) and (ii))
Log `/data/mal/hunt-1008/ops/manager24/keyless-sim-1204b-job3917.txt` (sha256 21318a9ea6fff6f17968aa36062f9b47dc56e884cb3437cc501c933fbdadb79b); script `s16b_keyless_sim.py` sha256 b192f92796e44df5c81a97fa1a2e2ee8b4acc8e77841a35aaeca9be12249bf51 (the 1115 s16 script plus the simulateTransaction context slot, seller/pool booleans against the 6 open-position mint digests compared in-process, distinct buy pools). Quoted: `HEAD=b58c512e7aaeb2dac3c35a494274d1bfa0f07d74 dirty=0`; `open positions digested 6`; `run_utc 2026-12-04T20:22:15Z rpc public`; `blocks read 140; pools with a matching WSOL sell ... 66`; `age-checked 66; aged 24-200 h 14`; and the final line `KEYLESS-SIM sells 3 of 3 buys 3 of 3 err_null 6 of 6 rpc_calls 590 distinct_sell_pools 3 distinct_buy_pools 3 -> PASS`.
- **Condition (i), 3 distinct pools per side: MET as printed.** `distinct_sell_pools 3 distinct_buy_pools 3`; sell pool ages 33.5, 56.0, 43.7 h; buy pool ages 30.0, 29.6, 33.5 h.
- **Condition (ii), no lane position or wallet as seller, simulation slot above 477469970: MET as printed.** All six lines carry `sim_slot_gt_477469970 True` with sim_slot 477509573, 477509646, 477509686 (sells) and 477509689, 477509694, 477509698 (buys); all three sells `seller_is_lane_wallet False`; all six `pool_is_lane_open_position False`. (The buys print `buyer_is_lane_public_key True` by design: the buyer is the public lane key, never a seller.) The comparison is the manager's in-process one against 6 mint digests; this builder did not re-derive it.
- All six sims `err null`, shapes sells `33e685a4017f83ad` 24/24, buys `c62e1552b4d9e870` 25/26, `error_log_lines 0`.
- Disclosed limits (ruling): a simulation is not a landed send; all six pools were aged 43.1 to 178.9 h, so created by the OLD pump binary (nothing here on N1-N3).

## 4a. T4 plan (tax read)
`s37_t3_tax_idl_global.py` reads the pump Global account (PDA ["global"]) at a finalized slot AFTER the last sample block is fetched and prints `block0_tax_bps` (must be 0); `s39_tax_fields_cpi.py` checks tax and fee fields n of n in A and M; `s42` reads `tax_exempt_creator` on the BondingCurve of M's WSOL mints. Results in section 6.

## 5-7. Stage-1 results (bars table; each number from the named out file)

| Bar | Result | Status |
|---|---|---|
| A1: >= 120 blocks from D+150 | 240 blocks, slots 477470120 to 477516099 (`s05_plan_a1`) | MET |
| A1: >= 3 distinct UTC hours | 3 (18, 19, 20) (`s13`) | MET |
| A1: >= 6,000 successful pump/PumpSwap txs | 27,864 (all three programs; `s13`) | MET |
| A1: >= 1,000 WSOL Buy+Sell | 4,224 (`s24` / `s28`; pre 2,402) | MET |
| A1: CreateEvent >= 10 | 40 | MET |
| P: >= 100 blocks, >= 5 hours | 120 blocks, hours 14 to 18, 12,720 txs, ends slot 477469316 < D_swap-150 | MET |
| M / M_pre | 40 / 40 candidates kept, 34 WSOL each (bar 10 / 5 stage 1) | MET |
| Parity, 0 unexplained non-decode | N5 143 (137 cap-explained; 6 = `boost_buy_and_burn` BuyEvent, pre 3, plus 1 multi-hop tx post-only, `s21`); N2 14 and N4 14 = the pump_fees lines of item 4; 1128 had the same classes (N1 CPI-only 10 not seen now) | MET (as 1128, item 4 scope) |
| C3' PumpSwap prefix parity, every event type | 0 inequalities in `fields_compared` Buy 4480, Sell 4317, Trade 3033; types in P absent from A1: ExtendAccountEvent (named, not failed); SweepPoolFeeEvent only post | MET |
| Trailing counts | see disclosures above | MET |
| 8-byte field 0 (WSOL-only) | 0 nonzero of 4,223; other quote 17 nonzero (Prewe… quote) | MET on WSOL/native, disclosed on other quote (ADD1 item 2; partition made post hoc, after the count was seen) |
| pump TradeEvent `quote_transfer_fee` (ADD1 item 2) | nonzero 17 of 3033, ALL on other-quote curves (other quote nonzero 17, zero 497); WSOL/native 0 of 2,519 (`s46_quote_transfer_fee_by_quote_post.json`, manager trace derived from s39; partition post hoc) | MET on WSOL/native, disclosed on other quote |
| Reserves / virtual reserves (s11 first-print V) | post median 0, max 17584505332; pre median 0, max 17584506093 | MET |
| Token-2022 + WSOL mint owner | base mints Token-2022 (TokenzQd..., extensions 18, 19) post and pre, quote WSOL owner TokenkegQ (`s08`, `s41`) | MET |
| (c1) successful WSOL shapes | post buy_exact_quote_in len25/26 accounts 545, len24/26 771; sell 24/24 885; pre 391 / 336 / 610; PDA positions equal executor 653 of 660 (buy), 556 of 571 (sell) on new pools (`s18`, `s38`) | MET (>= 20 + 20), variants disclosed |
| (c1) failed share ex-slippage (6004 sell, 6040 buy) | sell post 0.2545 (n 1222) vs pre 0.2182; by hour post 18Z 0.097, 19Z 0.328, 20Z 0.309; pre 14Z-18Z 0.136, 0.219, 0.160, 0.338, 0.066. Buy post 0.0502 vs pre 0.0829 (`s30`) | reported, +3.6 points on sells |
| F4 pfee CPI share | get_fees(_with_quote_mint) CPI on 2717 post and 1723 pre swap txs, shapes equal in kind (`s27`, `s29`) | MET (reading) |
| F5 fee triples | 0 outside R'; 4 post triples (20,5,0; 20,5,23; 20,5,25; 20,5,28) in R' but not in P + M_pre; total bps above R' max 320: 0 events; mean 95.33 post vs 94.51 pre (+0.82 bps <= 5) (`s24`, `s28`) | MET |
| ADD1 C CompleteEvent | post 8 kept, pre 5 kept, field inequalities 0, blob 144 B, trailing 0, unknown disc 0 (`s22`) | MET |
| N1 pools | post 10 WSOL pools: owner, len 301, disc, creator set, mayhem byte equals event, canonical address 10 of 10; pre 34 of 34 canonical (`s41`) | MET |
| N2 third-party swaps on new-binary pools | success buy_exact_quote_in 660 on 51 pools, sell 571 on 53 pools (`s38`) | MET |
| N3 failed share, NEW vs OLD pools | sell NEW 0.2994 (ex-slip 0.1969) vs OLD 0.3418 (0.3366); buy NEW 0.1417 (0.0449) vs OLD 0.1037 (0.0553); per hour in `s38` | MET (as numbers) |
| N4 >= 20 mints | 67 new-binary pools (one mint per pool; 179 distinct pools in the swap sample, `s38`) | MET |
| T1, T2, T3 | docs unchanged; IDL sha equal pins; no diff | MET |
| T4 | block0_tax_bps 100 (Global sha256 bc556ef5…, slot 477523382; W1 read 0 through 2026-12-04T07:30:01Z, so T_tax undated, conservative 2026-12-04T07:30:01Z); TradeEvent block0_fee nonzero 0 of 3033 | NOT MET as written; resolved as a disclosed regime change under QP-RULING-1128 W1 by QP-RULING-1204 ADD1 item 1 (not a FLOOR-resume blocker; stage-2 adds dating, tax counts, F5 on newer blocks, Global re-read; W1 FAIL at 12-05T07:30Z = notebook entry, no FLOOR stop; W1 rebaseline PR due 12-07T00:00Z) |
| T6 CPI program set, post vs pre (ADD1) | the same 8 programs post and pre, none new: System 1762/1831, pump 1271/638, ATokenGP 285/307, MAyhSm 15/35, Tokenkeg 659/405, TokenzQd 2676/1812, pAMMBay6 122/130, pfeeUxB6 346/171 (`s39` post vs `s39_tax_fields_cpi_pre.json`, manager run over cached P, offline). Top-level pump ix seen post and not in P: `sweep_protocol_fee` 125, `claim_cashback` 1, `distribute_creator_fees` 4 (IDL unchanged, so existing instructions; none on a create or migrate path) | MET (no QP referral) |
| (c3) >= 12 aged 24-200 h pre-deploy WSOL pools re-read on the new binary (ADD1 item 3) | manager job #3919 at b58c512e (script `keyless-sim/s16c_c3_pool_reread.py` sha256 048c2b021af8b42f887879ff703c32b92981051c65e9cf0a570ef9838951aeb4; log `keyless-sim/c3-reread-1204-job3919.txt` sha256 e87515598588a3cb81ddc607762ab90b6035ae9efee381d0eb352ce2bcca271d, run_utc 2026-12-04T21:29:34Z, public RPC): 29 distinct pools (one per key of the discovered-pool map), ages 24.1-180.7 h, every one read_slot > 477469970, owner PumpSwap, len 301, disc f19a6d0411b16dbc, is_mayhem_mode False, parse ok, base mint = discovered mint, quote WSOL, canonical pool = address: 29 of 29 all true; 0 mayhem; lane open positions excluded by in-process mint digest (6 loaded, 0 met). The builder's earlier s11 re-read (24 pools about 20 days old) stays as a disclosure | MET |
| Write enumeration | exactly 1 write each (job #3914) | MET |
| (c2) keyless sim | #3917 6 of 6, (i), (ii) as printed | MET |
| Pins diff | exactly 8 changed values: pump and PumpSwap deploy_slot, deploy_utc, sha256 each, plus pinned_utc, pinned_at_slot (data_len equal so not in the diff; the ruling's "10 values" counts it); `unexpected: []`. Pins file committed. `pytest -q tools/test_pump_structure_monitor.py tools/test_a3_redeploy_check.py`: 244 passed | MET |
| Failed-sell oddity (report-only) | 29 failed sells with Custom=13 on ONE new pool (Token-2022 mint, `s44`) | reported |
| M economics (D2 item 1, 3, 4) | MET; item 2 see item 4 | see above |

SHORT (S) allowances used: none needed; M 40, ADD1 C 8, N2 well above the stage-1 floors.

Stage 2 (declared in section 3, due 2026-12-05T15:00:00Z) is unchanged; item 3 (c3) and item 1 (T4 re-read after A2) must be addressed there or by QP.

Not checked: tape, ledger, book, fills, P&L; any FLOOR file; the lane's open pools; the write enumeration was the manager's job.

## QP-RULING-1204-a3-repin-dual-ADD1 and the stage-1 verdict (manager edit, 2026-12-04)

Addendum: `/data/mal/hunt-1008/ops/QP-RULING-1204-a3-repin-dual-ADD1.md`, sha256 3c302e69950f05e752a807e5ccdbd9fc0b763875d817c689e477893574a3ab7d. Its CLEAN conditions: (a) #3919 meets item 3: yes (29 of 29, >= 12, 0 mayhem);

#3919 log lines quoted verbatim (from `keyless-sim/c3-reread-1204-job3919.txt`):

```
C3 shapes {"len 301 disc f19a6d0411b16dbc mayhem False": 29}
C3 aged 24-200 h pools re-read 29, all checks true 29, lane open skipped 0, age-checked 107, rpc_calls 875 -> MET (bar >= 12)
```

Lane open-position count at the #3919 submit (2026-12-04T21:29:33Z), from a source other than the bridge log: the lane's own daily report (`tools.lane_daily_report` with the live config, run inside the manager's hourly jobs) printed `2026-12-04 floor-lane-1: sends 9 landed 6 failed 3 (cost 0.000000000 SOL), exits 4, realized 0.726599024 SOL after all fees, open 6 (basis 4.510043040 SOL)` in job #3918 (2026-12-04T20:42:45Z) and the same line in job #3920 (21:51:05Z); no buy or sell landed between them (v4 bridge kinds unchanged: buy_landed 10, sell_landed 4 in both). So the lane count at submit is 6, and it EQUALS the 6 digests the job loaded (`lane open-position mint digests loaded: 6`). (b) the T6 pre/post table is in with no QP referral open: yes (same 8 programs post and pre); (c) this edit; (d) QP OK and REVIEWER APPROVE at the new head (pending).

Pins file `tools/pump_structure_pins.json` sha256 ac3fb8d14c7117cbdf8aceeb1a411bf2418167c1f7824ff6faf32a0e1d7ee28e (the s02 read at slot 477523506, after the last A1 block 477516099; 8 changed values, `unexpected: []`).

Resume-record items owed by ADD1: block0_tax_bps 100 at slot 477523382 (Global sha256 bc556ef5…); T_tax undated, conservative 2026-12-04T07:30:01Z; W1 state (last OK_ZERO 2026-12-04T07:30:01Z; FAIL expected at 12-05T07:30Z = notebook entry, no FLOOR stop); the item-1 labels; the #3919 line above.

**Verdict line:** STAGE 1 CLEAN on every declared bar; T4 (block0_tax_bps 100) resolved as a disclosed regime change under QP-RULING-1128 W1 by QP-RULING-1204-a3-repin-dual-ADD1 item 1; quote_transfer_fee and the PumpSwap 8-byte field MET on WSOL/native and disclosed on other quote (ADD1 item 2, partition post hoc, said plainly); (c3) MET by job #3919 (ADD1 item 3); D2 item 2 MET under the 1128 ADD1 §3 scope (ADD1 item 4)

## Stage 2 results (QP-RULING-1204 Q2, ADD1 items 1, 2, 5)

**TRIGGER (STOP-class, ADD1 item 1(3)): 4 pump TradeEvents with `block0_fee` nonzero sit in transactions that have a PumpSwap top-level instruction and no pump top-level instruction (`out_stage2/s49_stage2_coverage_triggers.json`, `stop_class_trades_pumpswap_top_level_no_pump_top_level`; sigs 3aAmi6LZ..., 3G4ZL1Sf..., 4KjsyF4w... all slot 477522319, WSOL/native; 3SiQNjr1... slot 477564131, other quote). The trigger is met as written; the original counts stand. **Reclassified by QP-RULING-1205-stage2-multihop-stop** `/data/mal/hunt-1008/ops/QP-RULING-1205-stage2-multihop-stop.md` (sha256 `2ef5b794dcc92ae37b63a18765856b2dbfdecf80461f0409d53a7c3921bdb7c0`): the 4 rows are leg 1 of `pump_amm:multi_hop_swap` curve-to-curve routes; the leg-2 mint (EoTuP4S5… in tx 4mvAS5uW…, slot 477522319; C3sTMfTt… in tx kVc52AD6…, slot 477564131) is created in the trade's slot. s49's class (`not_creation_slot`, created_at_slot 477521504 and 477555845) is by the event's own (leg-1) mint only. The manager placed the lane STOP file at 2026-12-05T04:33:13Z (job #3943) and removed it at 04:44:13Z (job #3949) under that ruling's S1-S6.**

**Disclosure (B), s49 hand re-run (QP-RULING-1205 V5).** `s49_stage2_coverage_triggers.py` was edited after the scripted run (9ba0b5be -> 31eaee77; the edit adds only the trigger-row list `stop_rows` and the output key `stop_class_trades_pumpswap_top_level_no_pump_top_level`) and re-run by hand at 04:27:54Z (`stage2logs/s49b.log`; it repeats the one public `getMultipleAccounts`). Every count equals `s49.log` (04:25:34Z, the `run_stage2.sh` run). The committed out file is from the hand re-run.

**Disclosure (A), other routers (QP-RULING-1205 V2).** 4 more nonzero `block0_fee` rows sit in txs with neither a pump nor a PumpSwap top-level instruction: EorhCAcr…, 4yBS2qi3… (router haqqqMGN…) and C5fydpz6…, 2bTqGUzw… (Jupiter JUP6LkbZ… + DiTJQkwJ…). They are pump `buy_exact_quote_in` legs, each in its own mint's creation slot, at 100 bps. QP: 28 of 28 nonzero rows in A2 are in a route creation slot, 0 outside.

Also QP-same-day class: 20 pump_fees unknown-discriminator instructions (`228edb706d368517`, top level, 9 bytes) in 3 txs (`out_stage2/s40_unknown_fees_disc.json`): `tx_contains_pump` 0, `tx_contains_pump_amm` 0 (outside pump and PumpSwap txs, so within the 1128 ADD1 section 3 scope); pre sample 0 txs (1128 text says "present pre at a like rate": not shown by this P sample).

Stage-2 method: `run_stage2.sh` (committed) ran as a plain background process on research-0 (setsid nohup), NOT a MiScusi job (deviation from CLAUDE.md "long jobs are MiScusi jobs"; public RPC, 0 credits, offline mostly). `s48` builds symlink bases (s2a = A1 + A2 + M + M2, s2b = A2 only, s2m = M2 only); outputs `out_stage2/` (A1 + A2), `out_stage2_a2/` (A2 only = all post-T_tax), `out_stage2_m2/`. Fetch: manager job #3939. A2 plan `out/s05_plan_a2.json` (24 anchors, slots 477517090..477637305, 240 blocks, 29,136 txs), M2 `out/s10_migrate_sample_m2.json` (40 kept, 34 WSOL, slots 477483199..477501950).

**T_tax (manager job #3940, `out/s47_tax_dating.json`):** `set_block0_tax_bps` as an inner instruction of a Squads multisig tx, slot 477516894, 2026-12-04T21:00:13Z (route via Global's authority signer, deviation disclosed in the s47 docstring). A1 (last 477516099) is entirely pre-T_tax; A2 (first 477517090) entirely post (`s49`: both true).

| Bar | Value | Status | Out file |
| --- | --- | --- | --- |
| Coverage A1 + A2 >= 240 blocks, >= 10 distinct UTC hours post D through 03Z | 480 blocks (240 + 240); 11 distinct hours (18Z to 04Z, 10 of them <= 03Z); 57,000 successful pump/PumpSwap/fees txs (27,864 + 29,136); WSOL-only Buy+Sell events 8,459 (A2 alone 4,232); CreateEvent 70 (pre 45) | MET | `out_stage2/s49`, `s28`, `s06_parity.json` |
| Prefix parity, every PumpSwap event type | fields compared Buy 8836, Sell 8907, pump Trade 5795, 0 unmatched; CompleteEvent 8 n / 40 fields, Migration 80 n / 720 fields, CreatePool 82 n / 246 fields, 0 unequal, 0 frozen None (`s24`); SweepPoolFeeEvent post only (named) | MET | `out_stage2/s06_parity.json`, `s24`, `s17` |
| Trailing counts | Buy 9105 / Sell 9174 / Withdraw 5 all 8; every other type 0 (pre equal); only deviation note: SweepPoolFeeEvent no pre event | MET | `out_stage2/s17_pumpswap_events.json` |
| Non-decode | N1 116 (all log-truncated CPI-only; pre 20, same class), N2 20 + N4 20 = the pump_fees lines above, N5 289 = 268 cap-explained + 21 `boost_buy_and_burn` BuyEvent (pre 3; `s21`, re-run offline, not in the committed out list beyond `out_stage2/s21_n5_explain.json`) | MET as stage 1 except the pump_fees QP-same-day line | `out_stage2/s06_parity.json`, `s21` |
| PumpSwap 8-byte field 0, WSOL-only Buy/Sell | 0 nonzero of 8,455 (5156 + 3299); other quote 18 nonzero (Buy 5, Sell 13; A2 alone 1); pre 0 nonzero | MET (WSOL), other quote disclosed | `out_stage2/s45_trail8_quote.json`, `s49` |
| Tax-like field names on PumpSwap events / migrate | none present in the IDL field names; 0 nonzero | MET | `out_stage2/s49` |
| pump `quote_transfer_fee` | WSOL/native 0 nonzero of 4,782; other quote 18 nonzero of 1,013 (A2 alone 1 of 499); pre 0 of 1,590 | MET (WSOL/native) | `out_stage2/s46_quote_transfer_fee_by_quote_post.json`, `_pre.json` |
| Token-2022 + WSOL mint owner | base mints Token-2022 (extensions 18, 19), 0 extension types post not in pre; WSOL owner TokenkegQ | MET | `out_stage2/s08_universe_split.json` |
| Reserves | first-print V (M2): median 0, max 17584506057 (n 11); pre median 0, max 17584506093 (n 8) | MET | `out_stage2_m2/s25_migration_bar_d.json` |
| F4 pfee CPI | get_fees(_with_quote_mint) CPI on 5,572 of 5,572 post swap txs, 1,723 of 1,723 pre; shapes the same kinds | MET | `out_stage2/s27_fees_cpi.json`, `s29` |
| F5 A1 + A2 | 8,459 WSOL events, 0 above R' max 320 (post max 125), 0 outside R', mean 90.88 vs P 94.51 (-3.63 bps) | MET | `out_stage2/s28_fee_totals.json`, `s24` |
| F5 A2 alone (post-T_tax) | 4,232 events, 0 above 320 (max 125), mean 86.42 vs P 94.51 (-8.09 bps) | MET (no F5 trigger) | `out_stage2_a2/s28_fee_totals.json` |
| (c1) successful WSOL shapes on post pools | buy_exact_quote_in on NEW pools 1,391 (exact 25 B / 26 accts 795), sell 1,291 (exact 24/24 1,275); fixed positions equal executor 1,391 and 1,291; PDA positions equal 1,370 and 1,261; so at least 774 + 1,245 exact-shape-and-PDA (lower bound, joint count not computed) | MET (>= 20 + 20), variants disclosed | `out_stage2/s38_new_pool_swaps.json`, `s18` |
| (c1) failed share, 1121a form | sell overall 889/2934 = 0.3030 (ex-6004: 758/2803 = 0.2704), buy 610/3141 = 0.1942 (ex-6040 193/2724 = 0.0709); pre sell 0.4317 (ex-slip 0.2182), buy 0.4350 (0.0829); per hour in the file (sell 22Z 0.663, 3 other hours >= 0.34) | reported | `out_stage2/s30_sell_failed_share_by_hour.json`, `s20` |
| N2 | 1,391 buy / 1,291 sell on NEW pools (106 / 113 pools) | MET (>= 10 + 10) | `out_stage2/s38` |
| N3 NEW vs OLD | sell NEW 0.2610 (ex-slip 0.2041) vs OLD 0.3676 (0.3643); buy NEW 0.2617 (0.0764) vs OLD 0.0931 (0.0640) | reported | `out_stage2/s38` |
| ADD1 C CompleteEvent | post 8 kept (K = 8; the same 8 as stage 1, oldest-first rule), pre 5; 0 inequalities, blob 144, trailing 0, 0 unknown | MET | `out_stage2/s22_complete_events_post.json`, `_pre.json` |
| Item 2 on A2: block0_fee | n 2,762; nonzero 28 (WSOL/native 21, other quote 7); A1 (pre-T_tax) 0 of 3,033. Class of the 28: in_create_tx 2, same_slot_create_event 22, not_creation_slot 4, undetermined 0 | trigger above (4) | `out_stage2/s49` |
| Item 2: s46 pre over P | block0_fee 0 of 1,590, quote_transfer_fee 0 of 1,590 (the 17 stage-1 other-quote nonzeros: 0 in pre) | reported | `out_stage2/s46_quote_transfer_fee_by_quote_pre.json` |
| T6 CPI set (A1 + A2 vs P) | 8 programs both, none new; unknown pump event discriminators 0 | MET | `out_stage2/s39_tax_fields_cpi_post.json`, `_pre.json` |
| Global re-read after last A2 block (ADD1 item 1(5)) | `block0_tax_bps` 100, sha256 bc556ef56844abf3580516e9b7f24b291ce4041328a9f2b7c6eea87f934a7e5b, slot 477640360, 2026-12-05T04:21:20Z | MET (100, sha unchanged) | `out_stage2/s50_global_reread.json` |
| M2 under D2 item 1 | 34 WSOL migrations, all 5 invariants 34 of 34 | MET | `out_stage2_m2/s26_check_m3_bar_d2.json` |
| D2 item 2 | Migration 40/360, CreatePool 40/120, 0 unequal, 0 undecodable | MET | `out_stage2_m2/s26` |
| D2 item 3 ranges | 1 MAYHEM migration sol_amount 13,393,449,908 above the union mayhem range top 12,563,593,233 (sig 5V9pxnoh...); non-mayhem all inside | NOT MET (no rule covers a mayhem value; 1128 ADD1 section 4 product test is non-mayhem only) | `out_stage2_m2/s26` |
| D2 medians equal pre (s25) and ADD1 section 4 product test | s25: sol_amount and initial_liquidity medians differ from pre's by 25.5 and 629 (not to the lamport); product test: 20 non-mayhem, max relative distance 4.79e-8 <= 1e-6, 20 of 20 within | s25 NOT MET as written; product test MET (as stage 1) | `out_stage2_m2/s25`, `s43` |
| D2 item 4 | 34 pools read, 0 mayhem-byte mismatches, 0 unreadable | MET | `out_stage2_m2/s26` |
| M2 curves created at or after T_tax | 0 of 34 (BondingCurve.created_at_slot all < 477516894): **D2 not yet tested on post-tax curves**; carried to the next A3 review, no fail | n/a | `out_stage2_m2/s42_tax_exempt_creator.json` |
| Unknown discriminators (1128 ADD1 section 3, s40) | pump_fees instruction 228edb70... 20 in 3 txs, none with pump or PumpSwap; event 83a3d170... 20 undecodable lines (s24) | QP-same-day class (disclosed scope) | `out_stage2/s40`, `s24` |

Notes and corrections: the CompleteEvent K = 8 reuse the stage-1 kept set because the rule is oldest-first over M then M2. `s46` in A2 was run on `s2b` (`out_stage2_a2/s46_...post.json`: nonzero 28, matches `s49`). `s11` prints a KeyError after writing its json (final print only; the file is complete). Scripts edited for UPGRADE_OUT/A3_BASE (s24, s30 tail, s40, s41-s45); no pin or tool file changed.

Not checked: tape, ledger, book, fills, P&L; any FLOOR file; why the 4 trades carry a pump TradeEvent with a PumpSwap-only top level (not traced); whether the 18 other-quote 8-byte and quote_transfer_fee values are the same txs; the mint creation slot for the 22 "same slot create event" rows is by the CreateEvent in the same sampled block, not by an independent read; joint exact-shape-and-PDA count (lower bound given); s21 N5 split beyond the counts above; pre rate of the pump_fees disc (0 in P).

QP-RULING-1205-stage2-multihop-stop `/data/mal/hunt-1008/ops/QP-RULING-1205-stage2-multihop-stop.md` (sha256 `2ef5b794dcc92ae37b63a18765856b2dbfdecf80461f0409d53a7c3921bdb7c0`) rules on ADD1 item 1(4), the pump_fees `228edb70` lines, D2 item 3 and the s25 medians.

**STAGE 2 CLEAN on every declared bar as ruled by QP-RULING-1205-stage2-multihop-stop: ADD1 item 1(3) trigger met as written by 4 PumpSwap multi_hop_swap curve-to-curve routes, block-0 fee charged in the destination curve's creation slot, not on FLOOR's path (lane STOP 04:33:13Z, released per that ruling); ADD1 item 1(4) rows reclassified to the route creation slot (0 of 28 outside); pump_fees 228edb70 disclosed under the 1128 ADD1 §3 scope; D2 item 3 mayhem range extreme disclosed; s25 medians within 1128 ADD1 §4 relative tolerance; D2 not yet tested on post-tax curves (carried); s49 hand re-run disclosed**
