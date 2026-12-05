"""Stage 2 (QP-RULING-1204 Q2, ADD1 items 1(3), 1(4), 2): coverage, STOP-class / same-day-class trigger scans, and the block0_fee nonzero classification on A1 + A2.
Offline over the combined cache (A3_BASE = s2a, built by s48) plus ONE public-RPC getMultipleAccounts (0 credits) of the bonding-curve accounts of mints with a nonzero block0_fee
whose creation is not shown by the tx or block itself. Counts and structure only: no price, no amount, no P&L is saved.
Parts:
 coverage  blocks, distinct UTC hours (all, and <= 2026-12-05T03Z), successful pump / PumpSwap / pump_fees txs (sample_index), slots; split A1 (slot <= 477516099) and A2.
 triggers  (a) any pump_amm event field named like tax / block0 with a nonzero value, any such field on CompletePumpAmmMigrationEvent, and the pump_amm 8-byte trailing value
           (nonzero count by WSOL-only vs other quote) [STOP-class]; (b) pump TradeEvent block0_fee nonzero in a tx with a PumpSwap top-level instruction and no pump top-level
           instruction [STOP-class]; (c) WSOL/native quote_transfer_fee nonzero [QP same day]; (d) block0_fee nonzero outside a creation slot [QP same day].
 item 2    pump TradeEvent block0_fee: n, nonzero n, WSOL/native vs other quote, per source (A1 pre-T_tax slot, A2 post-T_tax slot); each nonzero: CreateEvent of the same mint in the tx
           (in_create_tx), else CreateEvent of the same mint in the same sampled block (same_slot_create_event), else BondingCurve.created_at_slot (account bytes 166..174, as s42) equal
           to the trade slot (creation_slot_by_account) or different (not_creation_slot), else undetermined (account closed or short): counted, not dropped.
T_tax slot 477516894 from out/s47_tax_dating.json."""
import collections, gzip, json, os, sys, time
from pathlib import Path
sys.argv = [sys.argv[0]]
exec(open("s06_parity.py").read().split("acc = dict(")[0])
from common import LClient, OUT
from solders.pubkey import Pubkey
import base64
BASE = Path(os.environ.get("A3_BASE", "/data2/mal/scratch/a3-repin-1204/s2a"))
T_TAX_SLOT = json.load(open(OUT / "s47_tax_dating.json")).get("T_tax_slot", 477516894) if (OUT / "s47_tax_dating.json").exists() else 477516894
A1_LAST = 477516099
AMM = PID["pump_amm"]; PUMP = PID["pump"]; WSOL = td.WSOL_MINT; ZERO = "11111111111111111111111111111111"
idx = json.load(open(BASE / "raw" / "sample_index.json"))["a"]
MIG = json.load(open(BASE / "raw" / "migrate_index.json"))
TAXNAME = lambda n: "tax" in n.lower() or "block0" in n.lower() or "block_0" in n.lower()
cov = {"A1": {"slots": [], "hours": collections.Counter(), "txs": 0, "txs_by_program": collections.Counter()}, "A2": {"slots": [], "hours": collections.Counter(), "txs": 0, "txs_by_program": collections.Counter()}}
tax_fields_seen = collections.defaultdict(int)   # "<idl>.<event>.<field>" -> events scanned
stop_rows = []; trig = collections.Counter(); trade_rows = []; creates = collections.defaultdict(set)   # slot -> mints with a CreateEvent
trail8 = collections.Counter()


def scan_tx(tx, slot, src, whole_migrate=False):
    meta = tx.get("meta") or {}
    if meta.get("err") is not None: return
    keys = keys_of(tx); msg = tx["transaction"]["message"]
    top_progs = {keys[i["programIdIndex"]] for i in msg["instructions"] if i["programIdIndex"] < len(keys)}
    qm = quote_mints(tx); wsol_only = qm == {WSOL}
    for pid, blob in log_events(meta.get("logMessages") or []):
        if pid not in PNAME or len(blob) < 8: continue
        nm = EV_BY_PROG[pid].get(blob[:8])
        if nm is None: continue
        try: ev, end = parse_event(PNAME[pid], nm, blob)
        except Short: continue
        if PNAME[pid] == "pump_amm" or nm == "CompletePumpAmmMigrationEvent":
            for f, v in ev.items():
                if TAXNAME(f):
                    tax_fields_seen[f"{PNAME[pid]}.{nm}.{f}"] += 1
                    if v not in (0, False, None): trig[f"STOP tax-like field nonzero {PNAME[pid]}.{nm}.{f}"] += 1
        if PNAME[pid] == "pump_amm" and nm in ("BuyEvent", "SellEvent", "WithdrawEvent"):
            tr = blob[end:]
            trail8[f"{'wsol_only' if wsol_only else 'other_quote'}|{nm}|{'nonzero' if any(tr) else 'zero'}"] += 1
            if any(tr) and wsol_only and nm in ("BuyEvent", "SellEvent"): trig["STOP pumpswap 8-byte field nonzero on WSOL-only Buy/Sell"] += 1
        if nm == "CreateEvent": creates[slot].add(ev["mint"])
        if PNAME[pid] == "pump" and nm == "TradeEvent":
            q = ev.get("quote_mint"); qk = "wsol_or_native" if q in (None, ZERO, WSOL) else "other_quote"
            trade_rows.append({"sig": tx["transaction"]["signatures"][0], "slot": slot, "src": src, "mint": ev["mint"], "q": qk, "b0": ev.get("block0_fee"), "qtf": ev.get("quote_transfer_fee"),
                               "amm_top": AMM in top_progs, "pump_top": PUMP in top_progs})


for p in sorted((BASE / "raw" / "blocks").glob("*.json.gz")):
    blk = json.loads(gzip.open(p).read())["r"]
    if not blk: continue
    slot = int(p.name.split(".")[0]); k = "A1" if slot <= A1_LAST else "A2"
    cov[k]["slots"].append(slot); cov[k]["hours"][time.strftime("%FT%HZ", time.gmtime(blk["blockTime"]))] += 1
    for tx in blk["transactions"]:
        sg = tx["transaction"]["signatures"][0]
        if sg in idx:
            cov[k]["txs"] += 1; keys = keys_of(tx); cov[k]["txs_by_program"].update(PNAME[x] for x in {a for a in keys if a in PNAME})
            scan_tx(tx, slot, k)
for r in MIG["post"]:   # migrate txs whole (M + M2): tax-like fields on CompletePumpAmmMigrationEvent
    pth = BASE / "raw" / "txs" / f"{r['sig']}.json.gz"
    if pth.exists():
        t = json.loads(gzip.open(pth).read())["r"]
        if t: scan_tx(t, r["slot"], "M")
# item 2
res_i2 = {}
need = sorted({t["mint"] for t in trade_rows if t["b0"] not in (0, None) and not any(t["mint"] in creates[s] for s in (t["slot"],))})
c = LClient(max_calls=40, min_interval=0.5); created_at = {}
bcs = {m_: str(Pubkey.find_program_address([b"bonding-curve", bytes(Pubkey.from_string(m_))], Pubkey.from_string(PUMP))[0]) for m_ in need}
lst = list(bcs.items())
for i in range(0, len(lst), 90):
    ch = lst[i:i + 90]; r = c.call("getMultipleAccounts", [[a for _, a in ch], {"encoding": "base64", "commitment": "finalized"}])
    for (m_, _), v in zip(ch, r["value"]):
        if v is None: created_at[m_] = None; continue
        b = base64.b64decode(v["data"][0]); created_at[m_] = int.from_bytes(b[166:174], "little") if len(b) >= 206 else None
tx_has_create = collections.defaultdict(set)
# tx-level CreateEvent of the same mint: re-scan the txs of nonzero trades
nz_sigs = {t["sig"] for t in trade_rows if t["b0"] not in (0, None)}
for p in sorted((BASE / "raw" / "blocks").glob("*.json.gz")):
    blk = json.loads(gzip.open(p).read())["r"]
    if not blk: continue
    for tx in blk["transactions"]:
        sg = tx["transaction"]["signatures"][0]
        if sg not in nz_sigs: continue
        for pid, blob in log_events((tx.get("meta") or {}).get("logMessages") or []):
            if PNAME.get(pid) == "pump" and len(blob) >= 8 and EV_BY_PROG[pid].get(blob[:8]) == "CreateEvent":
                try: ev, _ = parse_event("pump", "CreateEvent", blob); tx_has_create[sg].add(ev["mint"])
                except Short: pass
for src in ("A1", "A2", "M"):
    rows = [t for t in trade_rows if t["src"] == src]
    d = {"trade_events": len(rows), "block0_fee_n": sum(t["b0"] is not None for t in rows), "block0_fee_nonzero": 0, "quote_transfer_fee_n": sum(t["qtf"] is not None for t in rows),
         "block0_fee_nonzero_by_quote": collections.Counter(), "block0_fee_zero_by_quote": collections.Counter(), "quote_transfer_fee_nonzero_by_quote": collections.Counter(), "quote_transfer_fee_zero_by_quote": collections.Counter(),
         "nonzero_class": collections.Counter(), "nonzero_class_by_quote": collections.Counter(), "nonzero_top_level_program_shape": collections.Counter(), "nonzero_sigs_not_creation": []}
    for t in rows:
        if t["qtf"] is not None: d["quote_transfer_fee_nonzero_by_quote" if t["qtf"] else "quote_transfer_fee_zero_by_quote"][t["q"]] += 1
        if t["qtf"] and t["q"] == "wsol_or_native": trig["QP-same-day WSOL/native quote_transfer_fee nonzero"] += 1
        if t["b0"] is None: continue
        if not t["b0"]: d["block0_fee_zero_by_quote"][t["q"]] += 1; continue
        d["block0_fee_nonzero"] += 1; d["block0_fee_nonzero_by_quote"][t["q"]] += 1
        d["nonzero_top_level_program_shape"][f"pump_top={t['pump_top']}|amm_top={t['amm_top']}"] += 1
        if t["amm_top"] and not t["pump_top"]: stop_rows.append({"sig": t["sig"], "slot": t["slot"], "quote": t["q"], "src": t["src"], "mint_creation_class_filled_below": True}); trig["STOP block0_fee nonzero on a trade whose tx has a PumpSwap top-level ix and no pump top-level ix"] += 1
        if t["mint"] in tx_has_create.get(t["sig"], ()): cl = "in_create_tx"
        elif t["mint"] in creates.get(t["slot"], ()): cl = "same_slot_create_event"
        elif created_at.get(t["mint"]) is None: cl = "undetermined"
        elif created_at[t["mint"]] == t["slot"]: cl = "creation_slot_by_account"
        else: cl = "not_creation_slot"
        d["nonzero_class"][cl] += 1; d["nonzero_class_by_quote"][f"{t['q']}|{cl}"] += 1
        if cl == "not_creation_slot": d["nonzero_sigs_not_creation"].append({"sig": t["sig"], "slot": t["slot"], "created_at_slot": created_at.get(t["mint"]), "quote": t["q"]}); trig["QP-same-day block0_fee nonzero outside a creation slot"] += 1
    res_i2[src] = {k: (dict(v) if isinstance(v, collections.Counter) else v) for k, v in d.items()}
def covres(k):
    c_ = cov[k]; hrs = dict(sorted(c_["hours"].items()))
    return {"n_blocks": len(c_["slots"]), "slot_min": min(c_["slots"], default=None), "slot_max": max(c_["slots"], default=None), "hours": hrs, "n_distinct_hours": len(hrs),
            "n_successful_pump_pumpswap_fees_txs": c_["txs"], "txs_touching_program": dict(c_["txs_by_program"])}
allh = collections.Counter(); [allh.update(cov[k]["hours"]) for k in cov]
res = {"T_tax_slot": T_TAX_SLOT, "A1_last_slot": A1_LAST, "coverage": {"A1": covres("A1"), "A2": covres("A2")},
       "coverage_A1_plus_A2": {"n_blocks": len(cov["A1"]["slots"]) + len(cov["A2"]["slots"]), "n_distinct_hours": len(allh), "n_distinct_hours_le_2026-12-05T03Z": sum(1 for h in allh if h <= "2026-12-05T03Z"), "hours": dict(sorted(allh.items())),
                          "n_successful_txs": cov["A1"]["txs"] + cov["A2"]["txs"], "all_A2_slots_after_T_tax": all(s > T_TAX_SLOT for s in cov["A2"]["slots"]), "all_A1_slots_before_T_tax": all(s < T_TAX_SLOT for s in cov["A1"]["slots"])},
       "item2_block0_fee_by_source": res_i2, "pumpswap_trailing8_by_quote": dict(trail8), "tax_like_field_names_seen_on_pumpswap_or_migrate_events": dict(tax_fields_seen),
       "triggers": dict(trig), "stop_class_trades_pumpswap_top_level_no_pump_top_level": stop_rows, "rpc_attempts": c.total_calls, "bonding_curve_reads": len(need)}
(OUT / "s49_stage2_coverage_triggers.json").write_text(json.dumps(res, indent=1, sort_keys=True)); print(json.dumps(res, indent=1, sort_keys=True)[:6000])
