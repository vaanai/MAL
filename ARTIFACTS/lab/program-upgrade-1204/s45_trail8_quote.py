"""8-byte trailing field of PumpSwap Buy/Sell/Withdraw events (ruling C3' 'the 8-byte field 0'): split nonzero vs zero by WSOL-only vs other quote, post (A1) and pre (P). Offline over cached blocks. Structure only."""
import collections, gzip, json, sys, os
from pathlib import Path
sys.argv = [sys.argv[0]]
exec(open("s17_pumpswap_events.py").read().split("res = {}")[0])
B = Path(os.environ.get("A3_BASE", "/data2/mal/scratch/a3-repin-1204"))
def txs_dir(root):
    idx = json.load(open(root / "sample_index.json"))["a"]
    for p in sorted((root / "blocks").glob("*.json.gz")):
        blk = json.loads(gzip.open(p).read())["r"]
        for tx in (blk or {}).get("transactions", []):
            if tx["transaction"]["signatures"][0] in idx: yield tx
res = {}
for side, root in (("post", B / "raw"), ("pre", B / "raw_pre")):
    c = collections.Counter(); nzq = collections.Counter()
    for tx in txs_dir(root):
        if (tx.get("meta") or {}).get("err") is not None: continue
        qm = quote_mints(tx); kind = "wsol_only" if qm == {WSOL} else "other_quote"
        for pid, blob in events_of(tx):
            if PNAME.get(pid) != "pump_amm" or len(blob) < 8: continue
            nm = EV_BY_PROG[pid].get(blob[:8])
            if nm not in ("BuyEvent", "SellEvent", "WithdrawEvent"): continue
            try: ev, end = parse_event("pump_amm", nm, blob)
            except Short: continue
            tr = blob[end:]
            nz = any(tr)
            c[f"{kind}|{nm}|{'nonzero' if nz else 'zero'}"] += 1
            if nz: nzq[",".join(sorted(qm))[:60]] += 1
    res[side] = {"counts": dict(sorted(c.items())), "nonzero_by_quote_set": dict(nzq)}
Path(os.environ.get("UPGRADE_OUT", "out") + "/s45_trail8_quote.json").write_text(json.dumps(res, indent=1))
print(json.dumps(res, indent=1))
