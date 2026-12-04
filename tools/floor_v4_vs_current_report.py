#!/usr/bin/env python3
"""floor_v4_vs_current_report: daily head-to-head of the live FLOOR lane against the two paper shadows (DEC-035 Am.16, owner condition 2026-12-01).

Live lane = l1-floor-v2 before the switch, l1-floor-v4 after it. Shadows = open-sim books osb-a (current rule v2, paper) and osb-ce1 (v4, paper), both replaying the same live tape.
PAPER / READ-ONLY. Reads exactly two inputs: the board JSON and ONE recon JSON (schema osb_recon.v1, written by scripts/research/osb_recon.py with --peer-book). It never reads the osb live
extract, never reads a pool, mint or signature (the recon rows carry none) and writes one markdown file (tmp + rename). Nothing here says any book makes money; the paper figures are SIM OFF
(recon FAIL) where the recon status says so, below decision-grade, not a gate read.

Inputs (defaults are the research-0 paths):
  --board  /home/claude/data/open-sim/board.json  (schema open_sim_board.v1; books[id] -> rows[stake_sol] -> trades, open, per_day, unpriced_entries)
  --recon  pre-switch  /data2/mal/scratch/floor-open-sim/recon/hourly/recon.json     (main book osb-a, live arm l1-floor-v2, peer osb-ce1)
           post-switch /data2/mal/scratch/floor-open-sim/recon/hourly-v4/recon.json  (main book osb-ce1, live arm l1-floor-v4, peer osb-a)
Fail closed (INCOMPLETE, exit 2, no number invented): a missing or malformed input; a recon whose live_arm / book_id / peer does not fit the day (pre/post is derived from the recon's live arm and
cross-checked against --switch-utc; a disagreement refuses); a recon whose extract as-of or window end is before the part's end + --lag-s.
Switch day: when --switch-utc falls inside the day the report is split at the switch in ONE file. Part A (before the switch) reads the v2 recon (--recon-v2: main osb-a, peer osb-ce1, live arm
l1-floor-v2); part B (from the switch) reads the v4 recon (--recon-v4: main osb-ce1, peer osb-a, live arm l1-floor-v4). Each part has its own sections 1-6 under a sub-heading.
Pairing: this tool does no time-window matching itself. Every pairing is recon's own: by default the live trade (or skipped signal) and its peer-book trade share the exact pool/trigger key inside osb_recon (post-switch recon may add near_key pairs, see below); this tool prints the
recon's peer_tid, peer_dt_s and peer_flag unchanged. A row with a flag other than ok is excluded from the matched-set sums and counted.
Post-switch only: the day and the cumulative matched sets are each printed twice. (i) The registered set: exact pool/trigger key (flag ok). (ii) A near-key widened set: flag ok or near_key (same pool,
peer decision within the recon's --peer-near-ms window, not after the live send), which can only tighten test 2: test 2 is TRIPPED if EITHER set shows live minus peer at the live stake < 0. near_key_ambiguous,
near_key_after_send and every other flag stay out and are counted. The near-key rule is recorded in DEC-035 Am.16 install record Erratum 1 (tightens test 2 only; window fixed at 2000 ms for the v4 recon). Pre-switch output is unchanged.
Booking: net SOL is booked on the exit (close) UTC day, like the board. Live net = recon net_live_sol (the lane ledger net after fees and rent). The recon row carries no live exit instant, so it is
derived: the main book's board exit instant (by tid) + recon exit_dt_ms (live close minus sim close); where either is missing the trade is listed as "closed, exit instant missing" and not booked.
Exit codes: 0 written; 2 missing / malformed / stale / disagreeing input (the report file says which); 3 an input needed by the checkpoint line was not given.
"""
import argparse, hashlib, json, os, statistics, sys, tempfile
from datetime import datetime, timezone

BOARD_SCHEMA, RECON_SCHEMA = "open_sim_board.v1", "osb_recon.v1"
DEFAULT_BOARD = "/home/claude/data/open-sim/board.json"
RECON_DIR = "/data2/mal/scratch/floor-open-sim/recon"
DEFAULT_RECON_PRE = RECON_DIR + "/hourly/recon.json"
DEFAULT_RECON_POST = RECON_DIR + "/hourly-v4/recon.json"
BOOK_V2, BOOK_V4 = "osb-a", "osb-ce1"
ARM_V2, ARM_V4 = "l1-floor-v2", "l1-floor-v4"
PAPER_STAKE = 0.25
LAG_S = 1800  # a recon's extract as-of and window end must be at or after (day end + this)
CHECKPOINT_N = 30
CHECKPOINT_UTC = "2026-12-12T00:00:00Z"
TEST1_FROM_UTC = "2026-12-04T00:00:00Z"  # DEC-035 Am.16 step-back test 1: first complete v4 UTC day (2026-12-03 is partial and excluded)
GHOST_REASONS = ("unexplained", "feed_gap_mismatch")  # recon sim_only reasons no executor word explains: NOT the host-open ghosts of section 4
EXIT_WORDS = ("tp_1.5x", "tp_1.3x", "time_24h", "time_stop", "time_stop_backstop", "sl_backstop")  # recon EXIT_VOCAB
# recon sim_only reason words (fixed list); executor:<word> -> category. The drain mechanism: the wallet-wide STOP / halt file refuses with `stop_file`, the lane STOP
# refuses with `lane_stop_file` (floor_lane_executor._lane_pre_buy). osb_recon's executor allow-list carries both words since this PR; a recon written by an older osb_recon shows a lane-STOP
# drain refusal as `unexplained` (disclosed in section 4).
EXEC_CATS = {"stop_file": "drain_stop", "lane_stop_file": "drain_stop", "halt_file": "drain_stop", "lane_full": "max_open", "lane_daily_stop": "daily_stop", "wallet_floor": "wallet_floor", "gap_hold": "gap_hold",
             "stale_decision": "stale_decision", "canary_expired": "canary_expired", "a3_pause": "a3_pause", "lane_budget": "lane_budget", "committed_loss_stop": "lane_budget", "entry_drift": "entry_drift", "latched": "latched"}
OTHER_REASONS = ("restart_lockout", "host_down_no_row", "unexplained", "feed_gap_mismatch", "timing_edge", "buy_not_landed", "superset_violation", "duplicate_key")
BANNER = ("paper sim; SIM OFF (recon FAIL) where the recon status says so; below decision-grade; not a gate read; "
          "no book has cleared the promotion gate")
DAY_MS = 86_400_000
HOUR_MS = 3_600_000
PEER_OK = "ok"
PEER_NEAR = "near_key"  # osb_recon near-key fallback join (same pool, decision within --peer-near-ms); counted in the post-switch binding test 2 matched set only


class Missing(Exception):
    pass


def sha256_file(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for c in iter(lambda: f.read(1 << 20), b""):
            h.update(c)
    return h.hexdigest()


def iso(ms):
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_iso(s):
    return int(datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp() * 1000)


def day_of_ms(ms):
    return iso(ms)[:10]


def day_bounds(day):
    d0 = int(datetime.strptime(day, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp() * 1000)
    return d0, d0 + DAY_MS


def load_json(path, what, schema):
    if not os.path.isfile(path):
        raise Missing("%s missing: %s" % (what, path))
    try:
        with open(path) as f:
            d = json.load(f)
    except (OSError, ValueError) as e:
        raise Missing("%s unreadable (%s): %s" % (what, type(e).__name__, path))
    if not isinstance(d, dict) or d.get("schema") != schema:
        raise Missing("%s has schema %r, expected %r" % (what, d.get("schema") if isinstance(d, dict) else None, schema))
    return d


def paper_book(board, book_id):
    for b in board.get("books", []):
        if b.get("id") == book_id:
            for r in b.get("rows", []):
                if abs(r.get("stake_sol", -1) - PAPER_STAKE) < 1e-9:
                    return b, r
            raise Missing("board book %s has no %.2f row" % (book_id, PAPER_STAKE))
    raise Missing("board has no book %s" % book_id)


def stats(trades):
    """trades: closed, any order. curve in exit order from 0; drawdown = largest peak-to-trough fall of the cumulative curve (peak includes the start 0)"""
    cl = sorted([t for t in trades if t["closed"]], key=lambda t: (t["exit_ms"], t["entry_ms"]))
    n = len(cl)
    if n == 0:
        return {"n": 0}
    nets = [t["net"] for t in cl]
    cum = peak = dd = 0.0
    for x in nets:
        cum += x
        peak = max(peak, cum)
        dd = max(dd, peak - cum)
    rets = [t["ret_pct"] for t in cl if t.get("ret_pct") is not None]
    presses = [t["net_press"] for t in cl if t.get("net_press") is not None]
    return {"n": n, "total": sum(nets), "per_trade": sum(nets) / n, "win_rate": sum(1 for x in nets if x > 0) / n,
            "median_hold_s": statistics.median([(t["exit_ms"] - t["entry_ms"]) / 1000 for t in cl]), "max_dd": dd,
            "ret_pct": sum(rets) / len(rets) if rets else None, "total_press": sum(presses) if len(presses) == n else None}


def scale(st, k):
    if st["n"] == 0:
        return st
    o = dict(st)
    for key in ("total", "per_trade", "max_dd", "total_press"):
        if o.get(key) is not None:
            o[key] = o[key] * k
    return o


def f6(x):
    return "n/a" if x is None else "%+.6f" % x


def fh(s):
    if s is None:
        return "n/a"
    s = int(round(s))
    return "%dh%02dm" % (s // 3600, (s % 3600) // 60)


def stat_cells(st, press=True):
    if st["n"] == 0:
        return "0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a"
    return "%d | %s | %s | %.1f%% | %s | %s | %s | %s" % (st["n"], f6(st["total"]), f6(st["per_trade"]), 100 * st["win_rate"], fh(st["median_hold_s"]), "%.6f" % st["max_dd"],
                                                          "n/a" if st["ret_pct"] is None else "%+.2f%%" % st["ret_pct"], f6(st["total_press"]) if press else "n/a")


HDR = "| series | n closed | total SOL | SOL/trade | win rate | median hold | max drawdown SOL | return %/trade | total SOL (pressure leg) |\n|---|---|---|---|---|---|---|---|---|"





def reason_word(raw):
    """a recon sim_only reason as (word of the fixed list, category); anything else is `other`"""
    r = str(raw or "")
    if r.startswith("executor:"):
        w = r[len("executor:"):]
        return (r, EXEC_CATS[w]) if w in EXEC_CATS else ("executor:other", "other")
    if r in OTHER_REASONS:
        return r, r
    return "other", "other"


def ghost_word(raw):
    """label of a host-open ghost's refusal: same mapping as the skip table; recon may carry `executor:<word>` already, a bare word gets the prefix once"""
    if not raw:
        return "-"
    r = str(raw)
    return reason_word(r if r.startswith("executor:") else "executor:" + r)[0]


def exit_word(raw):
    return None if raw is None else (raw if raw in EXIT_WORDS else "other")


def paper_trades(row):
    out = []
    for t in row.get("trades", []):
        out.append({"tid": t["tid"], "entry_ms": parse_iso(t["entry_utc"]), "exit_ms": parse_iso(t["exit_utc"]), "net": t["net_sol_flat"], "net_press": t.get("net_sol_press"),
                    "ret_pct": t.get("ret_pct"), "reason": t.get("exit_reason"), "stake": row["stake_sol"], "closed": True})
    for o in row.get("open", []):
        out.append({"tid": o["tid"], "entry_ms": parse_iso(o["entry_utc"]), "exit_ms": None, "net": None, "net_press": None, "ret_pct": None, "reason": "open",
                    "stake": row["stake_sol"], "closed": False})
    return sorted(out, key=lambda t: t["entry_ms"])


def board_row(board, book_id, stake):
    for b in board.get("books", []):
        if b.get("id") == book_id:
            for r in b.get("rows", []):
                if abs(r.get("stake_sol", -1) - stake) < 1e-9:
                    return r
    return None


def live_trades(recon_rows, main_paper):
    """live trades = recon matched rows (the live buy filled and the main book entered). status: closed (net_live_sol present), closed_no_net (live exit reason but no ledger net), open.
    exit_ms is derived (board exit of the row's tid + recon exit_dt_ms); None when either is missing."""
    by_tid = {t["tid"]: t for t in main_paper}
    out = []
    for r in recon_rows:
        if r.get("class") != "matched":
            continue
        net, stake = r.get("net_live_sol"), r.get("stake_sol")
        pt = by_tid.get(r.get("tid"))
        dt = r.get("exit_dt_ms")
        ex = pt["exit_ms"] + dt if (pt is not None and pt.get("exit_ms") is not None and isinstance(dt, (int, float))) else None
        status = "closed" if net is not None else ("closed_no_net" if r.get("exit_reason_live") else "open")
        closed = status == "closed" and ex is not None
        out.append({"order_id": r.get("order_id"), "tid": r.get("tid"), "entry_ms": parse_iso(r["entry_utc"]), "exit_ms": ex if closed else None, "stake": stake, "status": status,
                    "closed": closed, "net": net if closed else None, "ret_pct": (100.0 * net / stake) if (closed and stake) else None, "net_press": None,
                    "reason": exit_word(r.get("exit_reason_live")) or "open", "peer_tid": r.get("peer_tid"), "peer_dt_s": r.get("peer_dt_s"), "peer_flag": r.get("peer_flag"),
                    "peer_state": r.get("peer_state"), "peer_net": r.get("peer_net_flat"), "peer_net_press": r.get("peer_net_press"), "peer_exit_utc": r.get("peer_exit_utc"),
                    "sim_net": r.get("net_sim_sol"),
                    "main25_net": pt["net"] if (pt is not None and pt.get("closed") and pt.get("net") is not None) else None, "exit_missing": status == "closed" and ex is None})
    return sorted(out, key=lambda t: t["entry_ms"])


def trade_line(t):
    lab = {"closed": "", "closed_no_net": "closed, ledger net missing", "open": "open"}[t["status"]]
    ex = iso(t["exit_ms"]) if t["exit_ms"] else ("closed, exit instant missing" if t.get("exit_missing") else lab or "open")
    return "| %s | %s | %s | %s | %.4f | %s | %s | %s | %s | %s |" % (t["order_id"] or "-", iso(t["entry_ms"]), ex, t["reason"] if t["status"] != "closed_no_net" else lab, t["stake"] or 0.0,
                                                                      f6(t["net"]), "n/a" if t["ret_pct"] is None else "%+.2f%%" % t["ret_pct"], t["tid"] or "-", t["peer_tid"] or "-",
                                                                      "%s (dt %s s)" % (t["peer_flag"], t["peer_dt_s"]))


def peer_cell(r):
    if not r.get("peer_tid"):
        return "no peer entry (%s)" % r.get("peer_flag")
    st = r.get("peer_state")
    out = "%s %s dt %s s, flag %s" % (r["peer_tid"], r.get("peer_entry_utc"), r.get("peer_dt_s"), r.get("peer_flag"))
    return out + (", %s flat / %s press SOL" % (f6(r.get("peer_net_flat")), f6(r.get("peer_net_press"))) if st == "closed" else ", %s (not valued)" % st)


def main_cell(r):
    return f6(r.get("net_sim_sol")) + " SOL" if r.get("net_sim_sol") is not None else "open or not valued"


def refuse(day, why):
    return "# FLOOR v4 vs current rule, %s: INCOMPLETE\n\nMISSING INPUT: %s\n\nNo number was invented. %s\n" % (day, why, BANNER), 2


def default_recon(day, switch_utc):
    d0, d1 = day_bounds(day)
    post = bool(switch_utc) and parse_iso(switch_utc) <= d0
    return DEFAULT_RECON_POST if post else DEFAULT_RECON_PRE


def build(args, now_utc=None):
    """returns (markdown, exit_code). Any parse / key error in an input becomes an INCOMPLETE report naming it."""
    try:
        return _build(args, now_utc)
    except Missing as e:
        return refuse(args.day, str(e))
    except (KeyError, ValueError, TypeError, AttributeError) as e:
        return refuse(args.day, "input malformed (%s: %s)" % (type(e).__name__, str(e)[:80]))


def _build(args, now_utc):
    day = args.day
    d0, d1 = day_bounds(day)
    board = load_json(args.board, "board", BOARD_SCHEMA)
    switch_ms = parse_iso(args.switch_utc) if args.switch_utc else None
    if switch_ms is not None and d0 < switch_ms < d1:
        # switch day: two parts in one file, each against its own recon. Both paths must be given: no default is used on a switch day
        if not (args.recon_v2 and args.recon_v4):
            raise Missing("switch day %s: both --recon-v2 and --recon-v4 must be given (no default recon is used on a switch day); got recon-v2 %s, recon-v4 %s" % (
                day, args.recon_v2 or "absent", args.recon_v4 or "absent"))
        a_lines, a_rc = _part(args, board, day, d0, switch_ms, False, switch_ms, pick_recon(args, False), now_utc, True)
        b_lines, b_rc = _part(args, board, day, switch_ms, d1, True, switch_ms, pick_recon(args, True), now_utc, True)
        gen = now_utc or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        head = ["# FLOOR v4 vs current rule, UTC day %s: SWITCH DAY, split at %s" % (day, args.switch_utc), "", "**%s.**" % BANNER, "",
                "- generated_utc: %s. The switch %s falls inside this day, so the day is two parts in this one file: **Part A** [%s, %s) is the live v2 rule read from the v2 recon (main %s, peer %s, live arm %s); "
                "**Part B** [%s, %s) is the live v4 rule read from the v4 recon (main %s, peer %s, live arm %s). Each part has its own sections 1 to 6. The parts are not added together." % (
                    gen, args.switch_utc, iso(d0), iso(switch_ms), BOOK_V2, BOOK_V4, ARM_V2, iso(switch_ms), iso(d1), BOOK_V4, BOOK_V2, ARM_V4), ""]
        return "\n".join(head + ["## Part A: before the switch (v2), %s to %s" % (iso(d0), iso(switch_ms)), ""] + a_lines + ["", "## Part B: from the switch (v4), %s to %s" % (iso(switch_ms), iso(d1)), ""] + b_lines) + "\n", max(a_rc, b_rc)
    post = switch_ms is not None and switch_ms <= d0
    lines, rc = _part(args, board, day, d0, d1, post, switch_ms, pick_recon(args, post), now_utc, False)
    return "\n".join(lines) + "\n", rc


def pick_recon(args, post):
    """the recon path for a part: --recon (single-recon override) wins; else --recon-v4 / --recon-v2; else the default for that side"""
    if args.recon:
        return args.recon
    return (args.recon_v4 or DEFAULT_RECON_POST) if post else (args.recon_v2 or DEFAULT_RECON_PRE)


def _part(args, board, day, d0, d1, post, switch_ms, recon_path, now_utc, nested):
    """one report part over [d0, d1) (the whole day, or one side of the switch) -> (lines, rc). d0 / d1 are the part bounds."""
    full_day = (d0, d1) == day_bounds(day)
    args = argparse.Namespace(**dict(vars(args), recon=recon_path))
    recon = load_json(args.recon, "recon", RECON_SCHEMA)
    arm = recon.get("live_arm")
    if arm not in (ARM_V2, ARM_V4):
        raise Missing("recon carries no usable live_arm (got %r): cannot derive pre/post" % (arm,))
    if (arm == ARM_V4) != post:
        raise Missing("recon live arm %s disagrees with --switch-utc %s for day %s (post-switch=%s)" % (arm, args.switch_utc, day, post))
    main_id, peer_id = (BOOK_V4, BOOK_V2) if post else (BOOK_V2, BOOK_V4)
    if recon.get("book_id") != main_id:
        raise Missing("recon book_id is %r, expected %s %s the switch (live arm %s)" % (recon.get("book_id"), main_id, "after" if post else "before", arm))
    pinfo = recon.get("peer") or {}
    if pinfo.get("book_id") != peer_id:
        raise Missing("recon has no peer join for %s (peer.book_id %r): rerun osb_recon with --peer-book" % (peer_id, pinfo.get("book_id")))
    as_of = parse_iso(recon["extract_as_of_utc"])
    rwin_to = parse_iso(recon["window"]["to_utc"])
    rwin_from = parse_iso(recon["window"]["from_utc"])
    if rwin_from > d0:
        raise Missing("recon window starts at %s, after the part start %s: it does not cover the part" % (recon["window"]["from_utc"], iso(d0)))
    need = d1 + args.lag_s * 1000
    if as_of < need or rwin_to < need:
        raise Missing("recon is stale for %s%s: extract as-of %s, window end %s, needs both at or after %s (part end + %d s)" % (day, "" if full_day else " [%s, %s)" % (iso(d0), iso(d1)), recon["extract_as_of_utc"], recon["window"]["to_utc"], iso(need), args.lag_s))
    gen = now_utc or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    rm = board_row(board, main_id, PAPER_STAKE)
    rp = board_row(board, peer_id, PAPER_STAKE)
    if rm is None or rp is None:
        raise Missing("board lacks the %.2f row of %s or %s" % (PAPER_STAKE, main_id, peer_id))
    bm = next(b for b in board["books"] if b["id"] == main_id)
    bp = next(b for b in board["books"] if b["id"] == peer_id)
    pm, pp = paper_trades(rm), paper_trades(rp)
    recon_rows = recon.get("rows", [])
    live = live_trades(recon_rows, pm)
    L = []
    w = L.append
    if not nested:
        w("# FLOOR v4 vs current rule, UTC day %s" % day)
        w("")
        w("**%s.**" % BANNER)
        w("")
    w("## 1. Header")
    w("")
    w("- %s: %s; generated_utc: %s; this file is the CURRENT report for the day as of generated_utc; a later rerun (the wrapper reruns the last 3 days) replaces it and resolves pending outcomes." % ("day" if full_day else "part [%s, %s) of day" % (iso(d0), iso(d1)), day, gen))
    w("- live rule on this day: %s (derived from the recon's live arm %s; --switch-utc %s agrees). Main paper book %s, peer paper book %s." % (
        "l1-floor-v4, post-switch" if post else "l1-floor-v2, PRE-SWITCH", arm, args.switch_utc or "absent", main_id, peer_id))
    w("- board: %s sha256 %s; generated_utc %s; tape_through_utc %s; board_version %s" % (args.board, sha256_file(args.board), board.get("generated_utc"), board.get("tape_through_utc"), board.get("board_version")))
    w("- recon: %s sha256 %s; status %s; generated_utc %s; window %s to %s; extract as-of %s; book_id %s; live_arm %s; peer %s (flag counts %s; peer entries with no usable time, whole peer book not only the window: %s)" % (
        args.recon, sha256_file(args.recon), recon.get("status"), recon.get("generated_utc"), recon["window"].get("from_utc"), recon["window"].get("to_utc"), recon["extract_as_of_utc"],
        recon.get("book_id"), arm, peer_id, json.dumps(pinfo.get("flag_counts"), sort_keys=True), pinfo.get("peer_skipped_no_time")))
    w("- inputs read: the board and this one recon JSON only. The osb live extract is not read. Live net, exit reason and stake come from recon rows.")
    sim_off = recon.get("status") != "PASS"
    w("- paper status: recon %s%s. Paper books %s (main) and %s (peer), 0.25 row; live stake is the recon row's stake_sol (mix stated in section 5)." % (
        recon.get("status"), " = SIM OFF: not decision-grade" if sim_off else "", main_id, peer_id))
    tape = board.get("tape_through_utc")
    complete = tape is not None and parse_iso(tape) >= d1 + 90 * 60 * 1000
    w("- day coverage: board tape through %s; the day is %s (the board counts a day complete 90 min after its end)." % (tape, "complete on the tape" if complete else "PARTIAL: figures can still change"))
    w("- booking: net SOL on the exit (close) UTC day, like the board. Live exit instant is derived (board exit of the tid + recon exit_dt_ms). Paper = flat 15% fail leg unless marked pressure.")
    if post:
        w("- pairing: recon's own join (peer_tid, peer_dt_s, peer_flag printed per row): exact pool/trigger key (flag ok) or near_key = same pool, peer decision within the recon's --peer-near-ms window and not after the live send (DEC-035 Am.16 install record Erratum 1). The registered set sums rows flagged %s only; the near-key widened set sums rows flagged %s or %s; near_key_ambiguous, near_key_after_send, peer_taken and every other flag are left out of both." % (PEER_OK, PEER_OK, PEER_NEAR))
    else:
        w("- pairing: recon's own pool-key join (peer_tid, peer_dt_s, peer_flag printed per row); no time-window matching here. Rows whose flag is not %s are left out of the matched-set sums." % PEER_OK)
    w("- board unpriced_entries: %s %s, %s %s (counted, not valued)" % (main_id, rm.get("unpriced_entries"), peer_id, rp.get("unpriced_entries")))
    for bid, r, pt in ((main_id, rm, pm), (peer_id, rp, pp)):
        if not full_day:
            w("- cross-check %s per_day[%s]: skipped, this is part of a switch day and the board's per-day figure covers the whole day" % (bid, day))
            continue
        pd = [x for x in r.get("per_day", []) if x.get("day") == day]
        mine = sum(t["net"] for t in pt if t["closed"] and day_of_ms(t["exit_ms"]) == day)
        n_mine = sum(1 for t in pt if t["closed"] and day_of_ms(t["exit_ms"]) == day)
        if pd:
            ok = abs(pd[0]["net_sol_flat"] - mine) < 1e-9 and pd[0]["n"] == n_mine
            w("- cross-check %s per_day[%s] vs summed trades: %s (board n %s net %s; summed n %d net %s)" % (bid, day, "OK" if ok else "DIFF", pd[0]["n"], f6(pd[0]["net_sol_flat"]), n_mine, f6(mine)))
        else:
            w("- cross-check %s per_day[%s]: no board row for the day (summed n %d net %s)" % (bid, day, n_mine, f6(mine)))
    w("")
    # ---- 2 live trades
    closed_day = [t for t in live if t["closed"] and d0 <= t["exit_ms"] < d1]
    opened_day = [t for t in live if d0 <= t["entry_ms"] < d1]
    w("## 2. Live trades (%s)" % ("v4 after the switch" if post else "v2, pre-switch"))
    w("")
    th = "| order_id | entry (decision) | exit | exit reason | stake SOL | net SOL after fees | return %% | %s tid | peer tid | peer pairing |\n|---|---|---|---|---|---|---|---|---|---|" % main_id
    w("Closed on %s (booked on the exit day): %d, total %s SOL" % (day, len(closed_day), f6(sum(t["net"] for t in closed_day))))
    w("")
    w("\n".join([th] + [trade_line(t) for t in closed_day]) if closed_day else "(none)")
    w("")
    w("Opened on %s: %d (still open: %d; closed, ledger net missing: %d; closed, exit instant missing: %d)" % (
        day, len(opened_day), sum(1 for t in opened_day if t["status"] == "open"), sum(1 for t in opened_day if t["status"] == "closed_no_net"), sum(1 for t in opened_day if t["exit_missing"])))
    w("")
    w("\n".join([th] + [trade_line(t) for t in opened_day]) if opened_day else "(none)")
    w("")
    fl = {}
    for t in live:
        fl[t["peer_flag"]] = fl.get(t["peer_flag"], 0) + 1
    w("Pairing audit over all %d live trades in the recon window: peer_flag counts %s. Mis-pair rate against the true same-signal peer trade is unmeasured beyond recon's own flags." % (len(live), json.dumps(fl, sort_keys=True)))
    w("")
    # ---- 3 skipped
    skipped = [r for r in recon_rows if r.get("class") == "sim_only" and d0 <= parse_iso(r["entry_utc"]) < d1]
    w("## 3. Skipped signals (%d)" % len(skipped))
    w("")
    cats = {}
    for r in skipped:
        c = reason_word(r.get("reason"))[1]
        cats[c] = cats.get(c, 0) + 1
    w("Source: recon %s sim_only rows (the main book entered, the live lane did not fill). By reason: %s" % (main_id, ", ".join("%s %d" % (k, v) for k, v in sorted(cats.items())) or "none"))
    w("Would-have outcome = the main book's own trade (recon net_sim_sol, 0.25 rung) and the peer book's trade joined by recon (flat leg, 0.25 stake). `open or not valued` resolves on a later rerun. A drain day (STOP written, no new entries) appears as reason executor:stop_file or executor:lane_stop_file (category drain_stop): those rows are the drain skips.")
    drain = [r for r in skipped if reason_word(r.get("reason"))[1] == "drain_stop"]
    w("")
    w("Drain skips (STOP-file refusals) in this part: %d. Would-have, %s: %s SOL over %d valued; %s (peer): %s SOL over %d valued; the rest are open or not valued." % (
        len(drain), main_id, f6(sum(r["net_sim_sol"] for r in drain if r.get("net_sim_sol") is not None)), sum(1 for r in drain if r.get("net_sim_sol") is not None),
        peer_id, f6(sum(r["peer_net_flat"] for r in drain if r.get("peer_net_flat") is not None)), sum(1 for r in drain if r.get("peer_net_flat") is not None)))
    w("")
    if skipped:
        w("| signal instant | reason | category | %s would-have | %s (peer) would-have |\n|---|---|---|---|---|" % (main_id, peer_id))
        for r in skipped:
            wd, c = reason_word(r.get("reason"))
            w("| %s | %s | %s | %s %s | %s |" % (r["entry_utc"], wd, c, r.get("tid") or "-", main_cell(r), peer_cell(r)))
    else:
        w("(none)")
    w("")
    po = [x for x in recon.get("peer_only", []) if x.get("entry_utc") and d0 <= parse_iso(x["entry_utc"]) < d1]
    w("Peer-only entries on the day (%s entered, %s took no row on that key): %d" % (peer_id, main_id, len(po)))
    w("")
    if po:
        w("| peer tid | entry | exit | state | net flat | net press |\n|---|---|---|---|---|---|")
        for x in po:
            w("| %s | %s | %s | %s | %s | %s |" % (x.get("tid"), x.get("entry_utc"), x.get("exit_utc") or "-", x.get("state"), f6(x.get("net_flat")), f6(x.get("net_press"))))
        w("")
    other_live = [r for r in recon_rows if r.get("class") == "live_only" and d0 <= parse_iso(r["entry_utc"]) < d1]
    w("Live-only rows on the day (host entry with no %s entry): %d" % (main_id, len(other_live)))
    w("")
    # ---- 4 ghosts
    gh = recon.get("host_open_ghosts")
    hr = recon.get("host_slot_hourly")
    if gh is None or hr is None:
        raise Missing("recon has no host_open_ghosts / host_slot_hourly: rerun osb_recon with --peer-book")
    day_hours = [h for h in hr if parse_iso(h["hour_utc"]) + HOUR_MS > d0 and parse_iso(h["hour_utc"]) < d1]
    w("## 4. Host-open ghosts (%d open at the recon's extract as-of %s)" % (len(gh), recon["extract_as_of_utc"]))
    w("")
    w("A host-open ghost is a host entry the executor never filled (a refusal row or no fill) that the host still counts as open for its 24 h hold, so it takes a max_open slot. Source: recon host_open_ghosts (a snapshot at the as-of instant, not a per-day list) and host_slot_hourly. A ghost with no host exit row is counted closed once its 24 h hold has run out: that is an assumption (assumed_closed_24h), not a host exit.")
    w("")
    w("Ghosts counted closed only by the 24 h assumption (recon host_assumed_closed_ghosts, whole recon window): %s. Hours of this day with such a ghost in the slot count: %s." % (
        "not in this recon (older osb_recon)" if recon.get("host_assumed_closed_ghosts") is None else str(len(recon["host_assumed_closed_ghosts"])),
        "n/a" if not day_hours or "ghost_open_assumed_24h" not in day_hours[0] else sum(1 for h in day_hours if h.get("ghost_open_assumed_24h"))))
    w("")
    if gh:
        w("| order_id | host entry | host open until | sent | executor refusal word | host exit row |\n|---|---|---|---|---|---|")
        for g in gh:
            w("| %s | %s | %s | %s | %s | %s |" % (g.get("order_id"), g.get("entry_utc"), g.get("host_open_until_utc"), g.get("sent"), ghost_word(g.get("refused_why")), g.get("host_exit_row")))
    else:
        w("(none open at the as-of instant)")
    w("")
    w("Slot occupancy by UTC hour on %s (ghost spans / executor-filled spans overlapping the hour):" % day)
    w("")
    if day_hours:
        w("| hour | ghost slots | executor-filled slots |\n|---|---|---|")
        for h in day_hours:
            w("| %s | %s | %s |" % (h["hour_utc"], h["ghost_open"], h["filled_open"]))
    else:
        w("(recon window has no hour of this day)")
    w("")
    unx = [r for r in skipped if r.get("reason") in GHOST_REASONS]
    w("Separate class, not host-open ghosts: recon sim_only rows no executor word explains (reason %s) on the day: %d; recon executor_unlisted over its whole window: %s. "
      "The lane STOP refusal word `lane_stop_file` is in osb_recon's allow-list since this PR; a recon written by an older osb_recon shows a lane-STOP drain refusal here as `unexplained`." % ("/".join(GHOST_REASONS), len(unx), recon.get("executor_unlisted")))
    w("")
    if unx:
        w("| signal instant | recon reason | %s would-have | peer would-have |\n|---|---|---|---|" % main_id)
        for r in unx:
            w("| %s | %s | %s %s | %s |" % (r["entry_utc"], r.get("reason"), r.get("tid") or "-", main_cell(r), peer_cell(r)))
        w("")
    # ---- 5 head to head
    w("## 5. Head-to-head")
    w("")
    common = max(parse_iso(bm["start_instant_utc"]), parse_iso(bp["start_instant_utc"]))
    since = switch_ms if post else common
    label = "since switch %s" % args.switch_utc if post else "PRE-SWITCH, from the later paper start %s (common window)" % iso(common)
    live_rule = "live v4" if post else "live v2 (pre-switch)"
    sk_cache = {}

    def rows_of(stake):
        if stake not in sk_cache:
            sk_cache[stake] = (board_row(board, main_id, stake), board_row(board, peer_id, stake))
        return sk_cache[stake]

    def window_rows(ts, lo_ms, hi_ms, by_entry):
        out = []
        for t in ts:
            if not t["closed"]:
                continue
            if by_entry:
                if t["entry_ms"] < lo_ms or t["exit_ms"] >= hi_ms:
                    continue
            elif not (lo_ms <= t["exit_ms"] < hi_ms):
                continue
            out.append(t)
        return out

    def table(title, lo, hi, by_entry):
        w("### %s" % title)
        w("")
        w("Same window, not signal-matched: each series is its own trade set (live trades vs every paper trade the book took), so totals differ by signals, not only by rule.")
        w("")
        w(HDR)
        lw = window_rows(live, lo, hi, by_entry)
        sl, sm, sp = stats(lw), stats(window_rows(pm, lo, hi, by_entry)), stats(window_rows(pp, lo, hi, by_entry))
        mix = {}
        for t in lw:
            k = "%.4g" % t["stake"] if t["stake"] is not None else "missing"
            mix[k] = mix.get(k, 0) + 1
        w("| %s (stake mix %s) | %s |" % (live_rule, json.dumps(mix, sort_keys=True), stat_cells(sl, press=False)))
        w("| %s paper (0.25) | %s |" % (main_id, stat_cells(sm)))
        w("| %s paper (0.25) | %s |" % (peer_id, stat_cells(sp)))
        for stake in (0.5, 1.0):
            a, b = rows_of(stake)
            for bid, r in ((main_id, a), (peer_id, b)):
                st = stats(window_rows(paper_trades(r), lo, hi, by_entry)) if r else {"n": 0}
                w("| %s paper board row %.2g (priced by the board, impact per board) | %s |" % (bid, stake, stat_cells(st)))
        w("| %s x3, linear scaling, impact not modelled | %s |" % (main_id, stat_cells(scale(sm, 3))))
        w("| %s x3, linear scaling, impact not modelled | %s |" % (peer_id, stat_cells(scale(sp, 3))))
        w("")
        return sl, sm, sp

    tid_nets = {}

    def book_nets(bid, stake):
        k = (bid, stake)
        if k not in tid_nets:
            r = board_row(board, bid, stake)
            tid_nets[k] = None if r is None else {x["tid"]: x["net_sol_flat"] for x in r.get("trades", [])}
        return tid_nets[k]

    def board_value(bid, tid, stake, net25):
        """(value, kind) of book `bid`'s trade `tid` at `stake`. kind: rung (a board row at the stake), interp (linear in stake between the two board rows bracketing it, the tid closed in both),
        fallback (closed 0.25 net x stake/0.25 when a bracketing row or trade is missing). (None, 'fallback') when nothing is available."""
        stakes = sorted({r["stake_sol"] for b in board.get("books", []) if b.get("id") == bid for r in b.get("rows", [])})
        ex = next((x for x in stakes if abs(x - stake) < 1e-9), None)
        if ex is not None:
            n = (book_nets(bid, ex) or {}).get(tid)
            if n is not None:
                return n, "rung"
        lo = max([x for x in stakes if x < stake - 1e-9], default=None)
        hi = min([x for x in stakes if x > stake + 1e-9], default=None)
        if lo is not None and hi is not None:
            nl, nh = (book_nets(bid, lo) or {}).get(tid), (book_nets(bid, hi) or {}).get(tid)
            if nl is not None and nh is not None:
                return nl + (nh - nl) * (stake - lo) / (hi - lo), "interp"
        if net25 is None:
            return None, "fallback"
        return net25 * stake / PAPER_STAKE, "fallback"

    def matched_set(title, lo, hi, by_entry, near=False):
        """live trades closed with a recon peer (flag ok, peer closed) and a main-book sim net: the same signals, summed over the same set"""
        allr = window_rows(live, lo, hi, by_entry)
        ts, n_nopeer, n_peeropen, n_nostake, n_nomain, n_amb, n_late = [], 0, 0, 0, 0, 0, 0
        for t in allr:
            if t["peer_flag"] != PEER_OK and not (near and t["peer_flag"] == PEER_NEAR) or not t["peer_tid"]:
                n_nopeer += 1
                if near and t["peer_flag"] == "near_key_ambiguous":
                    n_amb += 1
                if near and t["peer_flag"] == "near_key_after_send":
                    n_late += 1
            elif t["peer_state"] != "closed" or t["peer_net"] is None:
                n_peeropen += 1
            elif not t["stake"]:
                n_nostake += 1
            else:
                ts.append(t)
        # value at the live stake. Main: recon's net_sim_sol where the stake is a sim rung; else interpolated between the board's rows that bracket the stake (same tid, closed in both),
        # else the closed 0.25 net x stake/0.25 (linear fallback). Peer: the same, from the peer book's board rows (the recon peer net is the 0.25 value used for the fallback).
        cm = {"recon": 0, "rung": 0, "interp": 0, "fallback": 0}
        cp = {"rung": 0, "interp": 0, "fallback": 0}
        kept, vm, vp = [], [], []
        for t in ts:
            if t["sim_net"] is not None:
                mv, mk = t["sim_net"], "recon"
            else:
                mv, mk = board_value(main_id, t["tid"], t["stake"], t.get("main25_net"))
            if mv is None:
                n_nomain += 1
                continue
            pv, pkind = board_value(peer_id, t["peer_tid"], t["stake"], t["peer_net"])
            cm[mk] += 1
            cp[pkind] += 1
            kept.append(t)
            vm.append(mv)
            vp.append(pv)
        ts = kept
        skipped_n = len(allr) - len(ts)
        n_near = sum(1 for t in ts if t["peer_flag"] == PEER_NEAR)
        sl = sum(t["net"] for t in ts)
        sm = sum(vm)
        pk = sum(t["peer_net"] for t in ts)
        ps = sum(vp)
        lab = "interpolated between the board's impact-priced rows (fees and impact per board)"
        w("- %s, matched set (live trade vs its peer by recon peer_tid; flag %s, peer closed, main-book partner closed): n %d (closed live trades left out: %d; no peer %d%s, peer open %d, stake missing %d, main sim net missing %d). %s %s SOL (live stake mix); "
          "%s sim at the live stake (recon rung value where the stake is a sim rung, else %s; main: recon rung %d, board rung (exact stake) %d, interpolated %d, linear fallback %d; fallback = closed 0.25 net x stake/0.25, fixed costs counted stake/0.25 times and size impact not counted) %s SOL; "
          "%s peer at 0.25 %s SOL, peer at the live stake (%s; board rung (exact stake) %d, interpolated %d, linear fallback %d) %s SOL; live minus main sim %s; live minus peer at live stake %s." % (
              title, PEER_OK if not near else "%s or %s (near-key widened set, tightens only)" % (PEER_OK, PEER_NEAR), len(ts), skipped_n, n_nopeer, ", of which near_key_ambiguous %d, near_key_after_send %d" % (n_amb, n_late) if near else "", n_peeropen, n_nostake, n_nomain, live_rule, f6(sl), main_id, lab, cm["recon"], cm["rung"], cm["interp"], cm["fallback"], f6(sm),
              peer_id, f6(pk), lab, cp["rung"], cp["interp"], cp["fallback"], f6(ps), f6(sl - sm), f6(sl - ps)))
        return len(ts), sl, sm, ps, cm, cp, (len(ts) - n_near, n_near, n_amb, n_late)

    table("Day %s (rows closed that UTC day)" % day, d0, d1, False)
    matched_set("day %s%s" % (day, ", registered set (exact pool/trigger key)" if post else ""), d0, d1, False)
    if post:
        matched_set("day %s, near-key widened set" % day, d0, d1, False, near=True)
    w("")
    # post-switch only: a recon window that starts after the switch leaves out v4 trades entered in [switch, window start), so every since-switch figure is refused
    since_refused = post and rwin_from > since
    if since_refused:
        w("Cumulative %s: not computable (recon window starts %s, after the switch %s); no cumulative table or matched-set line is printed" % (label, iso(rwin_from), iso(since)))
        w("")
        _w, w = w, (lambda _s: None)
    sl, sm, sp = table("Cumulative %s; entries at or after the start, closed by the end of %s" % (label, day), since, d1, True)
    nm, ml, mm, mp, cmm, cpp, nsplit = matched_set("cumulative, registered set (exact pool/trigger key)" if post else "cumulative", since, d1, True)
    if post:
        nw, wl, wm, wp, _cw, _pw, wsplit = matched_set("cumulative, near-key widened set", since, d1, True, near=True)
    if since_refused:
        w = _w
    w("")
    # ---- 6 checkpoint
    w("## 6. Checkpoint line (values only, no decision)")
    w("")
    rc_code = 0
    left_days = (parse_iso(CHECKPOINT_UTC) - d1) / DAY_MS
    if not post:
        w("- v4 live closed trades: n/a (pre-switch); days to %s from the end of %s: %.2f" % (CHECKPOINT_UTC, day, left_days))
        w("- step-back tests: not yet applicable (pre-switch). Values below are PRE-SWITCH comparisons of the same kind, for reference only:")
    else:
        if since_refused:
            w("- v4 live closed trades: not computable (recon window starts %s, after the switch %s); days to %s from the end of %s: %.2f" % (iso(rwin_from), iso(since), CHECKPOINT_UTC, day, left_days))
        else:
            w("- v4 live closed trades: %d/%d; days to %s from the end of %s: %.2f" % (sl["n"], CHECKPOINT_N, CHECKPOINT_UTC, day, left_days))
    span_days = max((d1 - since) / DAY_MS, 1e-9)
    if post:
        v4_per_day = sl.get("total", 0.0) / span_days
        t1_from = parse_iso(TEST1_FROM_UTC)
        n_days = int((d1 - t1_from) // DAY_MS) if d1 > t1_from else 0
        PROXY = "- test 1 PROXY (recon-matched closed live rows; NOT the binding numerator)"
        if n_days <= 0:
            w("- test 1 PROXY: NO COMPLETE DAY yet (from 2026-12-04T00Z); not computable. The binding numerator is the lane daily report realized SOL after all fees (floor-lane-1 ... realized).")
        elif since_refused or rwin_from > t1_from:
            w("- test 1 PROXY: not computable (recon window starts %s, after %s)" % (iso(rwin_from), "the switch %s" % iso(since) if since_refused else "2026-12-04T00Z"))
        else:
            lw1 = [t for t in window_rows(live, t1_from, d1, False) if t["entry_ms"] >= switch_ms]
            bt = stats(lw1)
            btot = bt.get("total") or 0.0
            bper = btot / n_days
            n_nonet = sum(1 for t in live if t["entry_ms"] >= switch_ms and t["entry_ms"] < d1 and t["status"] == "closed_no_net")
            n_noexit = sum(1 for t in live if t["entry_ms"] >= switch_ms and t["entry_ms"] < d1 and t.get("exit_missing"))
            n_liveonly = sum(1 for r in recon_rows if r.get("class") == "live_only" and switch_ms <= parse_iso(r["entry_utc"]) < d1)
            n_notland = sum(1 for r in recon_rows if "buy_not_landed" in str(r.get("reason") or "") and switch_ms <= parse_iso(r["entry_utc"]) < d1)
            base_txt = ("baseline %s SOL/day; difference %s" % (f6(args.baseline_sol_per_day), f6(bper - args.baseline_sol_per_day))) if args.baseline_sol_per_day is not None else "baseline MISSING (--baseline-sol-per-day not given)"
            w("%s: complete UTC days %s to %s, exit-day booking, only trades entered at or after --switch-utc: n_days %d; live v4 total %s SOL (n %d); per day %s SOL/day; %s. "
              "The binding numerator is the sum of the lane daily reports' realized SOL after all fees over EVERY complete UTC day from 2026-12-04 to the checkpoint-day start, divided by the number of those days (DEC-035 Am.16 install record); the lane reports control on any difference. "
              "The proxy leaves out (counted, entries at or after the switch, before %s): closed rows dropped for a missing ledger net %d; closed rows dropped for a missing exit instant %d; live_only rows %d; buy_not_landed rows %d (failed-buy costs, writeoffs and unmatched fee rows are not in recon). "
              "The omitted failed-buy costs and writeoffs can only raise the proxy; the dropped closed rows can move it either way." % (PROXY, TEST1_FROM_UTC, iso(d1), n_days, f6(btot), bt["n"], f6(bper), base_txt, iso(d1), n_nonet, n_noexit, n_liveonly, n_notland))
        if since_refused:
            w("- test 1 reference (total since switch): not computable (recon window starts %s, after the switch %s)" % (iso(rwin_from), iso(since)))
            if args.baseline_sol_per_day is None:
                rc_code = 3
        elif args.baseline_sol_per_day is None:
            w("- test 1 reference (includes the switch day, total since switch / fractional days; not the binding test): live v4 %s SOL/day over %.3f days; baseline MISSING (--baseline-sol-per-day not given)" % (f6(v4_per_day), span_days))
            rc_code = 3
        else:
            w("- test 1 reference (includes the switch day, total since switch / fractional days; not the binding test): live v4 %s SOL/day over %.3f days; baseline %s SOL/day; difference %s" % (
                f6(v4_per_day), span_days, f6(args.baseline_sol_per_day), f6(v4_per_day - args.baseline_sol_per_day)))
    else:
        w("- test 1: n/a pre-switch (baseline given: %s)" % (f6(args.baseline_sol_per_day) if args.baseline_sol_per_day is not None else "not given"))
    la, a3 = sl.get("total"), sm.get("total")
    if since_refused:
        w("- test 2: not computable (recon window starts %s, after the switch %s)" % (iso(rwin_from), iso(since)))
        w("- reference, not test 2: not computable (recon window starts %s, after the switch %s)" % (iso(rwin_from), iso(since)))
    elif post:
        w("- test 2 binding, registered set (exact pool/trigger key; %s, the peer book, on the matched same-signal set vs live v4; cumulative since the switch): n %d; live v4 total %s SOL; %s at the live stake %s SOL; live minus peer at live stake %s SOL (positive = live v4 ahead; test 2 trips when the peer is ahead, i.e. this is negative)." % (
            peer_id, nm, f6(ml), peer_id, f6(mp), f6(ml - mp if ml is not None and mp is not None else None)))
        w("- test 2, near-key widened set (tightens only; same pool, peer decision within the recon's --peer-near-ms window and not after the live send; DEC-035 Am.16 install record Erratum 1): n %d (exact %d, near-key %d; left out: near_key_ambiguous %d, near_key_after_send %d); live v4 total %s SOL; %s at the live stake %s SOL; live minus peer at live stake %s SOL." % (
            nw, wsplit[0], wsplit[1], wsplit[2], wsplit[3], f6(wl), peer_id, f6(wp), f6(wl - wp if wl is not None and wp is not None else None)))
        d_reg = ml - mp if ml is not None and mp is not None else None
        d_wid = wl - wp if wl is not None and wp is not None else None
        w("- test 2 result: %s (TRIPPED if EITHER the registered set or the near-key widened set has live minus peer at live stake < 0; registered %s, widened %s)." % (
            "TRIPPED" if any(x is not None and x < 0 for x in (d_reg, d_wid)) else "not tripped" if d_reg is not None or d_wid is not None else "not computable", f6(d_reg), f6(d_wid)))
        w("- reference, not test 2 (live %s vs %s, same window, NOT signal-matched): live %s SOL (n %d); %s 0.25 %s SOL (n %d), x3 %s SOL (linear). Matched-set line above (main side: recon rung %d, board rung (exact stake) %d, interpolated %d, linear fallback %d; peer side: board rung (exact stake) %d, interpolated %d, linear fallback %d; live minus main sim %s)." % (
            "v4", main_id, f6(la), sl["n"], main_id, f6(a3), sm["n"], f6(a3 * 3 if a3 is not None else None), cmm["recon"], cmm["rung"], cmm["interp"], cmm["fallback"], cpp["rung"], cpp["interp"], cpp["fallback"], f6(ml - mm)))
    else:
        w("- test 2 (live %s vs %s, same window, NOT signal-matched): live %s SOL (n %d); %s 0.25 %s SOL (n %d), x3 %s SOL (linear). Signal-matched version: the matched-set line above (n %d; main side: recon rung %d, board rung (exact stake) %d, interpolated %d, linear fallback %d; peer side: board rung (exact stake) %d, interpolated %d, linear fallback %d; live minus main sim %s)." % (
            "v4" if post else "v2", main_id, f6(la), sl["n"], main_id, f6(a3), sm["n"], f6(a3 * 3 if a3 is not None else None), nm, cmm["recon"], cmm["rung"], cmm["interp"], cmm["fallback"], cpp["rung"], cpp["interp"], cpp["fallback"], f6(ml - mm)))
    ct, at = sp.get("total"), sm.get("total")
    w("- test 3 (%s vs %s, same window, not signal-matched, 0.25 row): %s %s SOL (n %d); %s %s SOL (n %d); difference %s" % (
        peer_id, main_id, peer_id, f6(ct), sp["n"], main_id, f6(at), sm["n"], f6(ct - at if ct is not None and at is not None else None)))
    w("")
    w("Not read: the osb live extract, exit-time order books, impact at live size (the x3 rows are linear), anything on a live dir or the wallet. %s" % BANNER)
    if nested:
        L = ["#" + x if x.startswith("#") else x for x in L]
    return L, rc_code


def atomic_write(path, text):
    d = os.path.dirname(os.path.abspath(path))
    fd, tmp = tempfile.mkstemp(dir=d, prefix=".fv4rep.", suffix=".tmp")
    with os.fdopen(fd, "w") as f:
        f.write(text)
    os.replace(tmp, path)


class _ArgError(Exception):
    pass


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        raise _ArgError(message)


def _incomplete_text(day, why):
    return refuse(day or "unknown day", why)[0]


def _safe_write(out, text):
    try:
        atomic_write(out, text)
        return True
    except OSError as e:
        print("cannot write the report file: %s" % type(e).__name__, file=sys.stderr)
        return False


def main(argv=None):
    ap = _Parser(description=__doc__.split("\n")[0])
    ap.add_argument("--day", required=True, help="UTC day YYYY-MM-DD")
    ap.add_argument("--switch-utc", default=None, help="ISO instant of the v2 -> v4 live switch; absent = pre-switch. Cross-checked against the recon's live arm: disagreement refuses")
    ap.add_argument("--out", required=True)
    ap.add_argument("--baseline-sol-per-day", type=float, default=None, help="live v2 SOL/day over the 7 complete days before the drain start")
    ap.add_argument("--board", default=DEFAULT_BOARD)
    ap.add_argument("--recon", default=None, help="single-recon override for one side (default: recon/hourly/recon.json before the switch, recon/hourly-v4/recon.json when --switch-utc is at or before the day start). Refused on a switch day: give --recon-v2 and --recon-v4")
    ap.add_argument("--recon-v2", default=None, help="the pre-switch recon (main osb-a, peer osb-ce1, live arm l1-floor-v2); default %s (not used on a switch day)" % DEFAULT_RECON_PRE)
    ap.add_argument("--recon-v4", default=None, help="the post-switch recon (main osb-ce1, peer osb-a, live arm l1-floor-v4); default %s (not used on a switch day)" % DEFAULT_RECON_POST)
    ap.add_argument("--lag-s", type=int, default=LAG_S, help="the recon's extract as-of and window end must be at or after day end + this")
    ap.add_argument("--generated-utc", default=None, help="test hook")
    argv_l = list(sys.argv[1:] if argv is None else argv)
    # the day and out are needed to name a reason even when argparse fails: pick them out by hand
    def _pick(flag):
        for k, v in enumerate(argv_l):
            if v == flag and k + 1 < len(argv_l):
                return argv_l[k + 1]
            if v.startswith(flag + "="):
                return v.split("=", 1)[1]
        return None
    day_hint, out_hint = _pick("--day"), _pick("--out")
    try:
        try:
            a = ap.parse_args(argv_l)
        except _ArgError as e:
            print("argument error: %s" % e, file=sys.stderr)
            if out_hint:
                _safe_write(out_hint, _incomplete_text(day_hint, "argument error (%s)" % str(e)[:160]))
            return 2
        except SystemExit as e:
            if e.code not in (0, None) and out_hint:
                _safe_write(out_hint, _incomplete_text(day_hint, "argument error (argparse exit %s)" % e.code))
            return e.code if isinstance(e.code, int) else 2
        try:
            d0, d1 = day_bounds(a.day)
            sw = parse_iso(a.switch_utc) if a.switch_utc else None
        except ValueError:
            msg = "bad --day or --switch-utc (day %r, switch %r)" % (a.day, a.switch_utc)
            print(msg, file=sys.stderr)
            _safe_write(a.out, _incomplete_text(a.day, msg))
            return 2
        if a.recon is not None and sw is not None and d0 < sw < d1:
            msg = "--recon cannot serve a switch day: give --recon-v2 and --recon-v4"
            print(msg, file=sys.stderr)
            _safe_write(a.out, _incomplete_text(a.day, msg))
            return 2
        text, code = build(a, a.generated_utc)
    except Exception as e:  # last resort: never leave an empty file
        msg = "tool failed (%s: %s)" % (type(e).__name__, str(e)[:120])
        print(msg, file=sys.stderr)
        if out_hint:
            _safe_write(out_hint, _incomplete_text(day_hint, msg))
        return 2
    if not _safe_write(a.out, text):
        return 2
    if code:
        print("exit %d: the reason is in the output file" % code, file=sys.stderr)
    return code


if __name__ == "__main__":
    sys.exit(main())
