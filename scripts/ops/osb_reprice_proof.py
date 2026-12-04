#!/usr/bin/env python3
"""osb_reprice_proof: manager-run equivalence proof for tools/osb_reprice.py (stake-impact design 2026-12-02 A1; QP-RULING-1202-stake-impact, PR-1). Paper; counts and md5 only.

For every trade or excluded row of a book's ledger, and every rung of the manifest's stakes_sol that the same position has a ledger row at, re-price the source row at that
rung with osb_reprice.reprice (the row's own stack block as cfg) and compare with the ledger's net_lamports (flat and press leg) at that rung. An excluded ledger row is the
value None. The own-rung comparison (source stake = rung) and the cross-rung comparison (a row re-priced at the other rungs) are both counted.

Reads the ledger the way the board does: a snapshot of the complete lines of <book>/ledger/*/trades-*.jsonl (osb_board.snapshot_ledger) into a private temp dir, then the same row
grouping as floor_nov_pnl.main (trade rows by position and stake, excluded rows by position and stake). No other path is opened.

Usage: osb_reprice_proof.py --book <out_root>/book --manifest MANIFEST.json [--rule total] [--lat 1p9] [--snap-root DIR]
Prints ONLY counts and two md5s (the sorted tuples (position_id, source_stake, stake, leg, repr(net)), ledger side and re-priced side). Never a price, reserve, pool, mint or net.
Exit 0 iff every comparison is equal, there is at least one priced row, and no row is refused; 1 otherwise; 2 on a usage or read error.
"""
import argparse
import collections
import glob
import hashlib
import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts" / "research"))
from tools import osb_reprice as R  # noqa: E402

LEGS = ("flat", "press")


def read_rows(ledger_dir):
    """-> (trades {pid: {stake: row}}, excl {pid: {stake: row}}, n_open); same grouping as floor_nov_pnl.main; unparseable lines are counted by the caller via n_bad"""
    trades, excl = collections.defaultdict(dict), collections.defaultdict(dict)
    n_open = n_bad = 0
    for f in sorted(glob.glob(os.path.join(ledger_dir, "*", "trades-*.jsonl"))):
        with open(f) as fh:
            for line in fh:
                try:
                    r = json.loads(line)
                except ValueError:
                    n_bad += 1
                    continue
                k = r.get("kind") if isinstance(r, dict) else None
                if k == "open":
                    n_open += 1
                elif k == "trade":
                    trades[r["position_id"]][r["stake_sol"]] = r
                elif k == "excluded":
                    excl[r["position_id"]][r["stake_sol"]] = r
    return trades, excl, n_open, n_bad


def _num(x):
    return None if x is None else float(x)


def compare(trades, excl, stakes, rule, lat):
    """-> summary dict (counts, md5s). Pure over the grouped rows."""
    c = collections.Counter()
    ledger_t, repriced_t = [], []
    for pid in sorted(set(trades) | set(excl)):
        srcs = {}
        for s, r in trades.get(pid, {}).items():
            srcs[s] = r
        for s, r in excl.get(pid, {}).items():
            srcs.setdefault(s, r)
        for ss, src in sorted(srcs.items()):
            c["rows"] += 1
            if src.get("kind") == "trade" and src.get("calc"):
                c["priced"] += 1
            else:
                c["excluded" if src.get("kind") == "excluded" else "trade_unpriced"] += 1
            for s in stakes:
                tgt_t, tgt_x = trades.get(pid, {}).get(s), excl.get(pid, {}).get(s)
                if tgt_t is None and tgt_x is None:
                    continue
                try:
                    out = R.reprice(src, s, rule, lat)
                except (KeyError, TypeError, ValueError):
                    out = {"flat": "REFUSED", "press": "REFUSED"}
                    c["refused"] += 1
                for leg in LEGS:
                    led = None if tgt_t is None else _num(tgt_t["legs"][rule][f"{leg}_{lat}"]["net_lamports"])
                    got = out[leg] if out[leg] == "REFUSED" else _num(out[leg])
                    cell = "%s:%s:%s" % (s, leg, "own" if ss == s else "cross")
                    ok = led == got
                    c[("equal" if ok else "differ", cell)] += 1
                    c[("equal" if ok else "differ", "%s:%s" % (s, leg))] += 1
                    c["equal" if ok else "differ"] += 1
                    ledger_t.append((pid, ss, s, leg, repr(led)))
                    repriced_t.append((pid, ss, s, leg, repr(got)))
    md = lambda t: hashlib.md5("\n".join(repr(x) for x in sorted(t)).encode()).hexdigest()  # noqa: E731
    return {"counts": c, "md5_ledger": md(ledger_t), "md5_repriced": md(repriced_t), "n_comparisons": len(ledger_t)}


def render(summary, n_open, n_bad, stakes):
    c = summary["counts"]
    lines = ["rows=%d priced=%d excluded=%d trade_unpriced=%d open_rows=%d bad_lines=%d refused=%d" % (c["rows"], c["priced"], c["excluded"], c["trade_unpriced"], n_open, n_bad, c["refused"]),
             "comparisons=%d equal=%d differ=%d" % (summary["n_comparisons"], c["equal"], c["differ"])]
    for s in stakes:
        for leg in LEGS:
            k = "%s:%s" % (s, leg)
            lines.append("stake=%s leg=%s equal=%d differ=%d" % (s, leg, c[("equal", k)], c[("differ", k)]))
    lines.append("md5_ledger=%s" % summary["md5_ledger"])
    lines.append("md5_repriced=%s" % summary["md5_repriced"])
    ok = c["differ"] == 0 and c["refused"] == 0 and c["priced"] > 0 and summary["md5_ledger"] == summary["md5_repriced"]
    lines.append("RESULT %s" % ("PASS" if ok else "FAIL"))
    return ok, "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--book", required=True, help="the run dir holding ledger/ (<out_root>/book)")
    ap.add_argument("--manifest", required=True)
    ap.add_argument("--rule", default="total")
    ap.add_argument("--lat", default="1p9")
    ap.add_argument("--snap-root", default=None, help="parent dir for the private ledger snapshot (default: the system temp dir)")
    a = ap.parse_args(argv)
    try:
        import osb_board as B
        m = json.loads(Path(a.manifest).read_text())
        stakes = [float(x) for x in m["stakes_sol"]]
        with tempfile.TemporaryDirectory(prefix="osb-reprice-proof-", dir=a.snap_root) as d:
            led = os.path.join(d, "ledger")
            if B.snapshot_ledger(os.path.realpath(a.book), led) == 0:
                print("no ledger files", file=sys.stderr)
                return 2
            trades, excl, n_open, n_bad = read_rows(led)
    except (OSError, ValueError, KeyError) as e:
        print("read error: %s" % type(e).__name__, file=sys.stderr)
        return 2
    summary = compare(trades, excl, stakes, a.rule, a.lat)
    ok, text = render(summary, n_open, n_bad, stakes)
    print(text)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
