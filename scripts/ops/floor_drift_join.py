#!/usr/bin/env python3
"""floor_drift_join: pinned READ-ONLY reader that prices the FLOOR entry-drift guard's refusals with book A (paper model).

Reads two local files, opens nothing else, no network, no wallet or key, writes only to stdout:
  --bridge-log PATH  jsonl bridge log. Rows kind=entry_refused whose `why` or `reason` is `entry_drift` (tools/floor_lane_executor.py
                     `_handle_entry_lane`: order_id, ts_ms, decision_ms, drift_bps, limit_bps, seq, lane_bot_id, mode). Every other kind and every
                     other refusal reason is ignored. A repeated order_id counts once (first row).
  --recon PATH       recon JSON (scripts/research/osb_recon.py, schema rows[] and window). Only `class == sim_only` rows are read.
  --since / --until  optional ISO instants (e.g. 2026-11-30T00:00:00Z); refusals are kept when since <= t < until, t = decision_ms else ts_ms.

JOIN KEY. The recon joins live to book A on (pool, trigger slot, trigger ms), but its output rows are allow-listed and carry none of those
three. An unsent host entry (which is what an entry_drift refusal is) becomes a sim_only row with order_id null (osb_recon classify, the
`sim_keys` loop at L515); only a live order that WAS sent but did not fill carries its order_id on a sim_only row (reasons buy_not_landed /
unexplained, L477/L479). recon does not tag entry_drift (it is not in its executor allow-list, so such a row reads `sim_only` reason
`unexplained` and counts in recon's `executor_unlisted`). So the join is, in this order:
  1. order_id: a sim_only recon row whose order_id equals the refusal's order_id (never present today; used if recon ever carries it).
  2. time: the refusal's decision_ms to the recon row's `entry_utc` (the book A trigger instant, whole seconds), for sim_only rows with reason
     `unexplained` or `executor:entry_drift` only. Pairs are taken nearest first, one recon row per refusal, within --tol-s (default 10 s,
     osb_recon.TIMING_EDGE_MS). A refusal with a second candidate inside the tolerance is flagged `ambiguous` (still matched to the nearest).
A refusal with no recon row (or outside the recon window) is `unmatched`, listed and never dropped; with --since/--until a refusal with no
timestamp is kept and listed as `no_ts`.
A time match is a PROXY, not a key: it can pair a refusal with another trigger's row. So every time match prints its |gap| in seconds
(per row, and median/max), every matched pair is listed, recon's own `executor_unlisted` and `unexplained` figures are printed beside
n_refused, and any `unexplained` recon row left unmatched is listed.

PRICING. recon values sim_only rows at book A's 0.25 stake: net_sim_sol (flat 15% fail model) and net_sim_press_sol (pressure-fail model).
A matched row with net_sim_sol null is `open_or_unvalued` (open, gap-excluded, no 0.25 rung or duplicate: the rows do not say which; recon's
aggregate split for `unexplained` rows, missed.by_reason, is printed beside it when recon.json carries it, whole recon window). Matched but no
press figure: flat counts, the row is listed as press_unpriced. Own-stake units = SOL / 0.25 (per 1.0 SOL staked). The 0.75 figure is
own-stake x 0.75 and is labelled DERIVED: it is not a book A figure and not a live fill.

These are paper-model figures for refused orders (what book A made on trades the guard stopped the live lane taking). They are not P&L of
the live lane, not a gate read, and not a claim that the guard or FLOOR makes money. Exit 0 on success, 2 on an unreadable input.
"""
import argparse
import json
import statistics
import sys
from datetime import datetime, timezone

BOOK_STAKE = 0.25
DERIVED_STAKE = 0.75
TOL_S_DEFAULT = 10.0
JOIN_REASONS = ("unexplained", "executor:entry_drift")


def parse_iso(s):
    t = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    if t.tzinfo is None:
        t = t.replace(tzinfo=timezone.utc)
    return int(t.timestamp() * 1000)


def utc_full(ms):
    return None if ms is None else datetime.fromtimestamp(ms / 1000, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def utc_day(ms):
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).strftime("%Y-%m-%d")


def isnum(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def read_refusals(path):
    out, seen = [], set()
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if not isinstance(r, dict) or r.get("kind") != "entry_refused":
                continue
            if "entry_drift" not in (r.get("why"), r.get("reason")):
                continue
            oid = r.get("order_id")
            if oid is not None:
                if oid in seen:
                    continue
                seen.add(oid)
            t = r.get("decision_ms") if isnum(r.get("decision_ms")) else r.get("ts_ms")
            out.append({"order_id": oid, "t_ms": t if isnum(t) else None, "drift_bps": r.get("drift_bps") if isnum(r.get("drift_bps")) else None,
                        "limit_bps": r.get("limit_bps") if isnum(r.get("limit_bps")) else None})
    return out


def read_recon(path):
    with open(path, "r", encoding="utf-8") as f:
        rec = json.load(f)
    rows = [r for r in rec.get("rows", []) if isinstance(r, dict) and r.get("class") == "sim_only"]
    for r in rows:
        try:
            r["_t_ms"] = parse_iso(r["entry_utc"])
        except (KeyError, ValueError, TypeError):
            r["_t_ms"] = None
    w = rec.get("window") or {}
    try:
        win = (parse_iso(w["from_utc"]), parse_iso(w["to_utc"]))
    except (KeyError, ValueError, TypeError):
        win = None
    mr = (rec.get("missed") or {}).get("by_reason") or {}
    un = mr.get("unexplained") if isinstance(mr.get("unexplained"), dict) else None
    meta = {"executor_unlisted": rec.get("executor_unlisted") if isnum(rec.get("executor_unlisted")) else None,
            "unexplained_split": {k: un.get(k) for k in ("n", "n_valued", "n_open", "n_gap_excluded", "n_other", "n_duplicate")} if un else None}
    return rows, win, meta


def join(refusals, rows, win, tol_ms):
    """-> list of result dicts, one per refusal, in refusal order"""
    res = [{"order_id": r["order_id"], "t_ms": r["t_ms"], "drift_bps": r["drift_bps"], "limit_bps": r["limit_bps"], "status": None, "via": None,
            "tid": None, "gap_s": None, "recon_entry_utc": None, "flat": None, "press": None, "ambiguous": False, "why": None} for r in refusals]
    used = set()
    for i, r in enumerate(res):  # 1. order_id
        if r["order_id"] is None:
            continue
        for j, x in enumerate(rows):
            if j not in used and x.get("order_id") == r["order_id"]:
                used.add(j)
                r["_j"], r["via"] = j, "order_id"
                break
    cand = []  # 2. time, nearest first
    for i, r in enumerate(res):
        if "_j" in r:
            continue
        if r["t_ms"] is None:
            r["status"], r["why"] = "unmatched", "no_ts"
            continue
        if win is not None and not (win[0] - 1000 <= r["t_ms"] < win[1]):
            r["status"], r["why"] = "unmatched", "outside_recon_window"
            continue
        near = [(abs(x["_t_ms"] - r["t_ms"]), j) for j, x in enumerate(rows) if x["_t_ms"] is not None and x.get("reason") in JOIN_REASONS
                and j not in used and abs(x["_t_ms"] - r["t_ms"]) <= tol_ms + 1000]  # entry_utc is floored to whole seconds
        if len(near) > 1:
            r["ambiguous"] = True
        for d, j in near:
            cand.append((d, i, j))
    for d, i, j in sorted(cand):
        if "_j" in res[i] or j in used:
            continue
        used.add(j)
        res[i]["_j"], res[i]["via"] = j, "time"
        res[i]["gap_s"] = d / 1000.0
    for r in res:
        if r["status"] == "unmatched":
            continue
        if "_j" not in r:
            r["status"], r["why"] = "unmatched", "no_recon_row"
            continue
        x = rows[r.pop("_j")]
        r["tid"] = x.get("tid")
        r["recon_entry_utc"] = x.get("entry_utc")
        if isnum(x.get("net_sim_sol")):
            r["status"], r["flat"] = "matched", x["net_sim_sol"]
            if isnum(x.get("net_sim_press_sol")):
                r["press"] = x["net_sim_press_sol"]
            else:
                r["why"] = "press_unpriced"
        else:
            r["status"], r["why"] = "open_or_unvalued", "sim_not_closed_or_unvalued"
    return res, used


def figures(rs):
    fl = sum(r["flat"] for r in rs if r["flat"] is not None)
    pr = sum(r["press"] for r in rs if r["press"] is not None)
    return {"n_priced_flat": sum(1 for r in rs if r["flat"] is not None), "n_priced_press": sum(1 for r in rs if r["press"] is not None),
            "flat_sol_at_0.25": fl, "press_sol_at_0.25": pr,
            "flat_sol_per_1.0_own_stake": fl / BOOK_STAKE, "press_sol_per_1.0_own_stake": pr / BOOK_STAKE,
            "flat_sol_at_0.75_DERIVED": fl / BOOK_STAKE * DERIVED_STAKE, "press_sol_at_0.75_DERIVED": pr / BOOK_STAKE * DERIVED_STAKE}


def counts(rs):
    return {"n_refused": len(rs), "n_matched": sum(1 for r in rs if r["status"] in ("matched", "open_or_unvalued")),
            "n_open_or_unvalued": sum(1 for r in rs if r["status"] == "open_or_unvalued"), "n_unmatched": sum(1 for r in rs if r["status"] == "unmatched"),
            "n_press_unpriced": sum(1 for r in rs if r["status"] == "matched" and r["press"] is None),
            "n_ambiguous": sum(1 for r in rs if r["ambiguous"])}


def build(refusals, rows, win, tol_s=TOL_S_DEFAULT, since=None, until=None, meta=None):
    if since is not None:  # a refusal with no timestamp is kept (listed as no_ts), never dropped
        refusals = [r for r in refusals if r["t_ms"] is None or r["t_ms"] >= since]
    if until is not None:
        refusals = [r for r in refusals if r["t_ms"] is None or r["t_ms"] < until]
    res, used = join(refusals, rows, win, int(tol_s * 1000))
    meta = meta or {}
    gaps = [r["gap_s"] for r in res if r["gap_s"] is not None]
    left = [x for j, x in enumerate(rows) if j not in used and x.get("reason") == "unexplained"
            and (since is None or (x["_t_ms"] is not None and x["_t_ms"] >= since)) and (until is None or (x["_t_ms"] is not None and x["_t_ms"] < until))]
    sp = meta.get("unexplained_split")
    ds = [r["drift_bps"] for r in res if r["drift_bps"] is not None]
    days = {}
    for r in res:
        days.setdefault(utc_day(r["t_ms"]) if r["t_ms"] is not None else "unknown", []).append(r)
    out = {"model": "book A paper model at 0.25 (flat 15% fail leg; pressure-fail leg) for refused entry_drift orders; not live P&L, not a gate read",
           "join": "order_id if recon carries it, else nearest book A trigger instant (recon entry_utc) to the refusal decision_ms within tol_s, "
                   "sim_only rows with reason unexplained or executor:entry_drift",
           "tol_s": tol_s, "book_stake": BOOK_STAKE, "total": {**counts(res), **figures(res)},
           "drift_bps": {"n": len(ds), "n_missing": len(res) - len(ds), "median": statistics.median(ds) if ds else None, "max": max(ds) if ds else None},
           "days": {d: {**counts(v), **figures(v)} for d, v in sorted(days.items())},
           "time_gap_s": {"n": len(gaps), "median": statistics.median(gaps) if gaps else None, "max": max(gaps) if gaps else None,
                          "n_via_order_id": sum(1 for r in res if r["via"] == "order_id"), "n_via_time": len(gaps)},
           "pairs": [{"order_id": r["order_id"], "decision_utc": utc_full(r["t_ms"]), "recon_entry_utc": r["recon_entry_utc"], "gap_s": r["gap_s"], "via": r["via"],
                      "tid": r["tid"], "status": r["status"]} for r in res if r["via"] is not None],
           "recon_crosscheck": {"scope": "whole recon window (not clipped by --since/--until)", "recon_executor_unlisted": meta.get("executor_unlisted"),
                                "n_refused": len(res), "unexplained_split": sp,
                                "open_or_unvalued_split": sp if sp else "split not available in recon",
                                "unmatched_unexplained_recon_rows": [{"tid": x.get("tid"), "entry_utc": x.get("entry_utc"), "net_sim_sol": x.get("net_sim_sol")} for x in left]},
           "unlisted": [{k: r[k] for k in ("order_id", "t_ms", "drift_bps", "limit_bps", "status", "why", "tid", "ambiguous", "gap_s")}
                        for r in res if r["status"] != "matched" or r["why"] or r["ambiguous"]]}
    return out


def fmt(x):
    return "n/a" if x is None else f"{x:+.4f}"


def text(o):
    t, d = o["total"], o["drift_bps"]
    L = [f"entry_drift refusals joined to book A (paper model, 0.25 stake; not live P&L, not a gate read)",
         f"n refused {t['n_refused']}, matched {t['n_matched']} (of which open_or_unvalued {t['n_open_or_unvalued']}), "
         f"unmatched/unpriced {t['n_unmatched'] + t['n_open_or_unvalued']} (unmatched {t['n_unmatched']}, open_or_unvalued {t['n_open_or_unvalued']}), "
         f"priced flat {t['n_priced_flat']} / pressure {t['n_priced_press']}, press unpriced {t['n_press_unpriced']}, ambiguous join {t['n_ambiguous']}",
         f"drift_bps median {d['median'] if d['median'] is not None else 'n/a'} max {d['max'] if d['max'] is not None else 'n/a'} (n {d['n']}, missing {d['n_missing']})"]
    def line(lbl, v):
        return (f"{lbl}: flat {fmt(v['flat_sol_at_0.25'])} / pressure {fmt(v['press_sol_at_0.25'])} SOL at 0.25; own-stake per 1.0 SOL "
                f"flat {fmt(v['flat_sol_per_1.0_own_stake'])} / pressure {fmt(v['press_sol_per_1.0_own_stake'])}; "
                f"at 0.75 DERIVED flat {fmt(v['flat_sol_at_0.75_DERIVED'])} / pressure {fmt(v['press_sol_at_0.75_DERIVED'])}")
    for day, v in o["days"].items():
        L.append(line(f"{day} (refused {v['n_refused']}, matched {v['n_matched']}, open_or_unvalued {v['n_open_or_unvalued']}, unmatched {v['n_unmatched']})", v))
    L.append(line("TOTAL", t))
    g, c = o["time_gap_s"], o["recon_crosscheck"]
    na = lambda v: "n/a" if v is None else v
    L.append(f"join: via order_id {g['n_via_order_id']}, via time {g['n_via_time']} (a proxy, not a key); |time gap| s median {na(g['median'])} max {na(g['max'])}")
    for p in o["pairs"]:
        L.append(f"  pair: refusal {p['decision_utc']} <-> recon entry_utc {p['recon_entry_utc']} via {p['via']} gap {'n/a' if p['gap_s'] is None else '%.3f' % p['gap_s']} s tid {p['tid']} {p['status']}")
    L.append(f"recon cross-check ({c['scope']}): recon executor_unlisted {na(c['recon_executor_unlisted'])} vs n_refused {c['n_refused']}; "
             f"unexplained rows not matched to a refusal {len(c['unmatched_unexplained_recon_rows'])}")
    L.append("recon split of unexplained rows (open / gap-excluded / no-0.25-rung / duplicate): " + (
        "n %(n)s valued %(n_valued)s open %(n_open)s gap_excluded %(n_gap_excluded)s other %(n_other)s duplicate %(n_duplicate)s" % c["unexplained_split"]
        if c["unexplained_split"] else "split not available in recon"))
    for x in c["unmatched_unexplained_recon_rows"]:
        L.append(f"  leftover unexplained recon row: tid {x['tid']} entry_utc {x['entry_utc']} net_sim_sol {x['net_sim_sol']}")
    for u in o["unlisted"]:
        L.append(f"  listed: order {u['order_id']} t_ms {u['t_ms']} drift_bps {u['drift_bps']} status {u['status']} gap_s {u['gap_s']} {u['why'] or ''}{' ambiguous' if u['ambiguous'] else ''} tid {u['tid']}".rstrip())
    return "\n".join(L)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--bridge-log", required=True)
    ap.add_argument("--recon", required=True)
    ap.add_argument("--since")
    ap.add_argument("--until")
    ap.add_argument("--tol-s", type=float, default=TOL_S_DEFAULT)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    try:
        since = parse_iso(a.since) if a.since else None
        until = parse_iso(a.until) if a.until else None
        refusals = read_refusals(a.bridge_log)
        rows, win, meta = read_recon(a.recon)
    except (OSError, ValueError) as e:
        print(f"floor_drift_join: cannot read input: {type(e).__name__}", file=sys.stderr)
        return 2
    o = build(refusals, rows, win, a.tol_s, since, until, meta)
    print(json.dumps(o, indent=1, sort_keys=True) if a.json else text(o))
    return 0


if __name__ == "__main__":
    sys.exit(main())
