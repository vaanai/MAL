#!/usr/bin/env python3
"""osb_reprice_proof: manager-run equivalence proof for tools/osb_reprice.py (stake-impact design 2026-12-02 A1; QP-RULING-1202-stake-impact, PR-1). Paper; counts and md5 only.

For every trade or excluded row of a book's ledger, for EVERY rule and EVERY latency tag present in the ledger's trade rows, and every rung of the manifest's stakes_sol that the same
position has a ledger row at: re-price the source row at that rung with osb_reprice.reprice (the row's own stack block as cfg) and compare with the ledger, field by field:
flat and press net_lamports, state, pnl_nofail, filled, strand, e1_extra, p (= calc[lat].by_rule[rule].p_press_provisional). A ledger excluded row is None in every field.
Own-rung (source stake = rung) and cross-rung (a row re-priced at the other rungs) are both counted. Ledger keys that are not compared are listed as not_compared=[...].
Counts: equal_priced (both sides priced and equal), both_unpriced (None on both sides; not in the md5), differ (anything else, incl. one side None). Also checked: each row's
stack.send equals the manifest's send_lamports (the board's delta-0 assumption); the git blob ids of tools/arena_paper.py and tools/arena_stack.py that were imported.

Reads the ledger the way the board does: a snapshot of the complete lines of <book>/ledger/*/trades-*.jsonl (osb_board.snapshot_ledger) into a private temp dir, then the same row
grouping as floor_nov_pnl.main. No other path is opened.

Usage: osb_reprice_proof.py --book <out_root>/book --manifest MANIFEST.json [--rule R] [--lat L] [--snap-root DIR]   (--rule / --lat restrict; default every one in the ledger)
Prints ONLY counts, manifest stakes, rule / latency / field names, code blob ids and two md5s (sorted tuples (position_id, source_stake, stake, rule, lat, field, repr(value)) over the
priced comparisons, ledger side and re-priced side). Never a price, reserve, pool, mint or value.
Exit 0 iff no priced comparison differs, at least one priced comparison is equal, no row is refused, no line is unparseable and no stack.send differs from the manifest or stack.exit_lag_s / stack.guard from the engine constants; 1 otherwise;
2 on a usage or read error, or a rule / latency / key the ledger rows do not have.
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

FIELDS = ("flat", "press", "state", "state_press", "state_by_rule", "pnl_nofail", "filled", "strand", "e1_extra", "p")
LEG_KEYS_COMPARED = {"state", "net_lamports"}  # state is compared on the flat leg, the press leg and by_rule (fields state, state_press, state_by_rule)
BY_RULE_KEYS_COMPARED = {"pnl_nofail", "filled", "state", "strand", "e1_extra", "p_press_provisional"}


def blob_id(path):
    data = Path(path).read_bytes()
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def read_rows(ledger_dir):
    """-> (trades {pid: {stake: row}}, excl {pid: {stake: row}}, n_open, n_bad); same grouping as floor_nov_pnl.main"""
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
    return float(x) if isinstance(x, (int, float)) and not isinstance(x, bool) else x


def ledger_fields(row, rule, lat):
    """-> {field: value} of a ledger row (None for an excluded row or a row without calc[lat]); raises KeyError when a trade row lacks the rule / latency legs"""
    if row.get("kind") != "trade" or not isinstance(row.get("calc"), dict) or lat not in row["calc"]:
        return {f: None for f in FIELDS}
    leg, press = row["legs"][rule]["flat_%s" % lat], row["legs"][rule]["press_%s" % lat]
    br = row["calc"][lat]["by_rule"][rule]
    return {"flat": _num(leg["net_lamports"]), "press": _num(press["net_lamports"]), "state": leg["state"], "state_press": press["state"], "state_by_rule": br["state"], "pnl_nofail": _num(br["pnl_nofail"]), "filled": br["filled"],
            "strand": br["strand"], "e1_extra": _num(br["e1_extra"]), "p": _num(br["p_press_provisional"])}


def reprice_fields(src, stake, rule, lat, rungs):
    out = R.reprice(src, stake, rule, lat, None, rungs=rungs)
    if out["state"] == R.UNPRICED:
        return {f: None for f in FIELDS}
    out = dict(out, state_press=out["state"], state_by_rule=out["state"])  # the engine writes one state to all three places
    return {f: _num(out[f]) for f in FIELDS}


def not_compared(trades):
    keys = set()
    for by in trades.values():
        for r in by.values():
            for rule, legs in (r.get("legs") or {}).items():
                for leg in legs.values():
                    keys |= {"legs.%s" % k for k in leg} - {"legs.%s" % k for k in LEG_KEYS_COMPARED}
            for cl in (r.get("calc") or {}).values():
                for br in (cl.get("by_rule") or {}).values():
                    keys |= {"by_rule.%s" % k for k in br} - {"by_rule.%s" % k for k in BY_RULE_KEYS_COMPARED}
    return sorted(keys)


def compare(trades, excl, stakes, rules, lats):
    """-> summary dict. Pure over the grouped rows. Raises KeyError / TypeError when a trade row lacks a requested rule / latency."""
    c = collections.Counter()
    ledger_t, repriced_t = [], []
    for pid in sorted(set(trades) | set(excl)):
        srcs = dict(trades.get(pid, {}))
        for s, r in excl.get(pid, {}).items():
            srcs.setdefault(s, r)
        for ss, src in sorted(srcs.items()):
            c["rows"] += 1
            if src.get("kind") == "trade" and isinstance(src.get("calc"), dict) and all(lat in src["calc"] for lat in lats):
                c["priced"] += 1
            else:
                c["excluded" if src.get("kind") == "excluded" else "trade_unpriced"] += 1
            for s in stakes:
                tgt = trades.get(pid, {}).get(s) or excl.get(pid, {}).get(s)
                if tgt is None:
                    continue
                for rule in rules:
                    for lat in lats:
                        led = ledger_fields(tgt, rule, lat)
                        try:
                            got = reprice_fields(src, s, rule, lat, stakes)
                        except (KeyError, TypeError, ValueError):
                            got = {f: "REFUSED" for f in FIELDS}
                            c["refused"] += 1
                        for f in FIELDS:
                            ok = led[f] == got[f]
                            kind = "both_unpriced" if (led[f] is None and got[f] is None) else "equal_priced" if ok else "differ"
                            for key in ("all", "rl:%s:%s" % (rule, lat), "f:%s:%s:%s" % (rule, lat, f), "s:%s:%s:%s:%s" % (rule, lat, s, f), "o:%s" % ("own" if ss == s else "cross")):
                                c[(kind, key)] += 1
                            if kind != "both_unpriced":
                                ledger_t.append((pid, ss, s, rule, lat, f, repr(led[f])))
                                repriced_t.append((pid, ss, s, rule, lat, f, repr(got[f])))
    md = lambda t: hashlib.md5("\n".join(repr(x) for x in sorted(t)).encode()).hexdigest()  # noqa: E731
    return {"counts": c, "md5_ledger": md(ledger_t), "md5_repriced": md(repriced_t), "n_priced": len(ledger_t)}


def render(summary, n_open, n_bad, stakes, rules, lats, n_send_mismatch, n_stack_mismatch, nc, code_ids):
    c = summary["counts"]
    g = lambda kind, key: c[(kind, key)]  # noqa: E731
    lines = ["rows=%d priced=%d excluded=%d trade_unpriced=%d open_rows=%d bad_lines=%d refused=%d send_mismatch=%d stack_mismatch=%d" % (c["rows"], c["priced"], c["excluded"], c["trade_unpriced"], n_open, n_bad, c["refused"], n_send_mismatch, n_stack_mismatch),
             "rules=%s lats=%s stakes=%s" % (list(rules), list(lats), list(stakes)),
             "priced_comparisons=%d equal_priced=%d differ=%d both_unpriced=%d" % (summary["n_priced"], g("equal_priced", "all"), g("differ", "all"), g("both_unpriced", "all")),
             "own equal_priced=%d differ=%d; cross equal_priced=%d differ=%d" % (g("equal_priced", "o:own"), g("differ", "o:own"), g("equal_priced", "o:cross"), g("differ", "o:cross")),
             "not_compared=%s" % nc, "code arena_paper=%s arena_stack=%s" % code_ids]
    for rule in rules:
        for lat in lats:
            lines.append("rule=%s lat=%s equal_priced=%d both_unpriced=%d differ=%d" % (rule, lat, g("equal_priced", "rl:%s:%s" % (rule, lat)), g("both_unpriced", "rl:%s:%s" % (rule, lat)), g("differ", "rl:%s:%s" % (rule, lat))))
            for f in FIELDS:
                k = "f:%s:%s:%s" % (rule, lat, f)
                lines.append("rule=%s lat=%s field=%s equal_priced=%d both_unpriced=%d differ=%d" % (rule, lat, f, g("equal_priced", k), g("both_unpriced", k), g("differ", k)))
            for s in stakes:
                for f in ("flat", "press"):
                    k = "s:%s:%s:%s:%s" % (rule, lat, s, f)
                    lines.append("rule=%s lat=%s stake=%s leg=%s equal_priced=%d both_unpriced=%d differ=%d" % (rule, lat, s, f, g("equal_priced", k), g("both_unpriced", k), g("differ", k)))
    lines.append("md5_ledger=%s" % summary["md5_ledger"])
    lines.append("md5_repriced=%s" % summary["md5_repriced"])
    ok = (g("differ", "all") == 0 and g("equal_priced", "all") > 0 and c["refused"] == 0 and n_bad == 0 and n_send_mismatch == 0 and n_stack_mismatch == 0
          and summary["md5_ledger"] == summary["md5_repriced"])
    lines.append("RESULT %s" % ("PASS" if ok else "FAIL"))
    return ok, "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--book", required=True, help="the run dir holding ledger/ (<out_root>/book)")
    ap.add_argument("--manifest", required=True)
    ap.add_argument("--rule", default=None, help="restrict to one rule (default: every rule in the ledger)")
    ap.add_argument("--lat", default=None, help="restrict to one latency tag (default: every tag in the ledger)")
    ap.add_argument("--snap-root", default=None, help="parent dir for the private ledger snapshot (default: the system temp dir)")
    a = ap.parse_args(argv)
    try:
        import osb_board as B
        m = json.loads(Path(a.manifest).read_text())
        stakes = [float(x) for x in m["stakes_sol"]]
        send = m.get("send_lamports")
        with tempfile.TemporaryDirectory(prefix="osb-reprice-proof-", dir=a.snap_root) as d:
            led = os.path.join(d, "ledger")
            if B.snapshot_ledger(os.path.realpath(a.book), led) == 0:
                print("no ledger files", file=sys.stderr)
                return 2
            trades, excl, n_open, n_bad = read_rows(led)
        rules = sorted({r for by in trades.values() for x in by.values() for r in (x.get("legs") or {})})
        lats = sorted({l for by in trades.values() for x in by.values() for l in (x.get("calc") or {})})
        if a.rule is not None:
            if a.rule not in rules:
                print("refused: rule not in the ledger rows (%s)" % a.rule, file=sys.stderr)
                return 2
            rules = [a.rule]
        if a.lat is not None:
            if a.lat not in lats:
                print("refused: latency not in the ledger rows (%s)" % a.lat, file=sys.stderr)
                return 2
            lats = [a.lat]
        if not rules or not lats:
            print("refused: no trade rows with legs and calc", file=sys.stderr)
            return 2
        n_send_mismatch = sum(1 for by in trades.values() for x in by.values() if (x.get("stack") or {}).get("send") != send)
        n_stack_mismatch = sum(1 for by in trades.values() for x in by.values() if (x.get("stack") or {}).get("exit_lag_s") != R.AP.F.EXIT_LAG_S or (x.get("stack") or {}).get("guard") != R.AP.F.GUARD)
        summary = compare(trades, excl, stakes, rules, lats)
        nc = not_compared(trades)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        print("refused: %s" % type(e).__name__, file=sys.stderr)
        return 2
    code_ids = (blob_id(ROOT / "tools" / "arena_paper.py"), blob_id(ROOT / "tools" / "arena_stack.py"))
    ok, text = render(summary, n_open, n_bad, stakes, rules, lats, n_send_mismatch, n_stack_mismatch, nc, code_ids)
    print(text)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
