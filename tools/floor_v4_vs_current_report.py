#!/usr/bin/env python3
"""floor_v4_vs_current_report: daily head-to-head of the live FLOOR lane against the two paper shadows (DEC-035 Am.16, owner condition 2026-12-01).

Live lane = l1-floor-v2 before the switch, l1-floor-v4 after it. Shadows = open-sim books osb-a (current rule v2, paper) and osb-ce1 (v4, paper), both replaying the same live tape.
PAPER / READ-ONLY. Reads four files, writes one markdown file (tmp + rename). Never writes under a live dir, never contacts a host, never prints a pool, mint or signature.
Nothing here says any book makes money; the paper figures are SIM OFF (recon FAIL) where the recon status says so, below decision-grade, not a gate read.

Inputs (defaults are the research-0 paths):
  --board    /home/claude/data/open-sim/board.json   (writer scripts/research/osb_board.py, schema open_sim_board.v1; books[id] -> rows[stake_sol] -> trades, open, per_day, unpriced_entries)
  --recon    /data2/mal/scratch/floor-open-sim/recon/hourly/recon.json   (writer scripts/research/osb_recon.py, schema osb_recon.v1; rows[].class matched | live_only | sim_only)
  --extract  /data2/mal/scratch/floor-open-sim/live-extract/osb-live-extract.jsonl (+ .meta.json beside it)   (writer scripts/ops/osb_live_extract.py, osb-live-extract-v1; the source osb_recon reads
             for the live bot: order rows with entry/exit/ledger net and entry_refused words, gap_refusal rows)
Booking: net SOL is booked on the exit (close) UTC day, like the board. Live net = the lane ledger net (after fees and rent), led_net_lamports.
Match rule (paper partner of a live trade or skipped signal): the board and recon carry no mint (never exposed), so the partner is the paper trade of that book at the 0.25 row whose entry instant
is nearest to the signal instant within +-MATCH_WINDOW_S seconds (same tape, same signal: an exact second is the normal case). No partner in the window = "no paper entry". A recon sim_only row is
matched to osb-a by its own tid, and joined to a live refusal when the refusal's decision second is within +-JOIN_WINDOW_S of the row's entry second.
Exit codes: 0 written; 2 missing or malformed input (the report file, if the path is writable, says which); 3 an input needed by the checkpoint line was not given.
"""
import argparse, bisect, hashlib, json, math, os, statistics, sys, tempfile
from datetime import datetime, timedelta, timezone

BOARD_SCHEMA, RECON_SCHEMA, EXTRACT_SCHEMA = "open_sim_board.v1", "osb_recon.v1", "osb-live-extract-v1"
DEFAULT_BOARD = "/home/claude/data/open-sim/board.json"
DEFAULT_RECON = "/data2/mal/scratch/floor-open-sim/recon/hourly/recon.json"
DEFAULT_EXTRACT = "/data2/mal/scratch/floor-open-sim/live-extract/osb-live-extract.jsonl"
BOOK_V2, BOOK_V4 = "osb-a", "osb-ce1"
PAPER_STAKE = 0.25
LIVE_STAKE_SCALE = 3  # 0.75 live / 0.25 paper row
MATCH_WINDOW_S = 5
JOIN_WINDOW_S = 2
CHECKPOINT_N = 30
CHECKPOINT_UTC = "2026-12-12T00:00:00Z"
GHOST_REASONS = ("unexplained", "feed_gap_mismatch")  # recon: executor_unlisted / sim-only with no executor reason
BANNER = ("paper sim; SIM OFF (recon FAIL) where the recon status says so; below decision-grade; not a gate read; "
          "no book has cleared the promotion gate")
DAY_MS = 86_400_000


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


def load_extract(path):
    if not os.path.isfile(path):
        raise Missing("live extract missing: %s" % path)
    meta_path = path[:-len(".jsonl")] + ".meta.json" if path.endswith(".jsonl") else path + ".meta.json"
    rows = []
    try:
        with open(path) as f:
            for i, line in enumerate(f):
                if line.strip():
                    rows.append(json.loads(line))
    except (OSError, ValueError) as e:
        raise Missing("live extract unreadable (%s): %s" % (type(e).__name__, path))
    hdr = [r for r in rows if r.get("kind") == "header"]
    if not hdr or hdr[0].get("schema") != EXTRACT_SCHEMA:
        raise Missing("live extract has no header with schema %r" % EXTRACT_SCHEMA)
    return rows, hdr[0], meta_path


def paper_book(board, book_id):
    for b in board.get("books", []):
        if b.get("id") == book_id:
            for r in b.get("rows", []):
                if abs(r.get("stake_sol", -1) - PAPER_STAKE) < 1e-9:
                    return b, r
            raise Missing("board book %s has no %.2f row" % (book_id, PAPER_STAKE))
    raise Missing("board has no book %s" % book_id)


def paper_trades(row):
    out = []
    for t in row.get("trades", []):
        out.append({"tid": t["tid"], "entry_ms": parse_iso(t["entry_utc"]), "exit_ms": parse_iso(t["exit_utc"]), "net": t["net_sol_flat"], "net_press": t.get("net_sol_press"),
                    "ret_pct": t.get("ret_pct"), "reason": t.get("exit_reason"), "stake": row["stake_sol"], "closed": True})
    for o in row.get("open", []):
        out.append({"tid": o["tid"], "entry_ms": parse_iso(o["entry_utc"]), "exit_ms": None, "net": None, "net_press": None, "ret_pct": None, "reason": "open",
                    "stake": row["stake_sol"], "closed": False})
    return sorted(out, key=lambda t: t["entry_ms"])


def live_trades(rows, recon_by_oid):
    """sent orders with a fill. closed = ledger close (or sell landed) and a ledger net. entry = landed instant, else send, else decision."""
    out = []
    for r in rows:
        if r.get("kind") != "order" or not r.get("sent") or not r.get("stake_lamports"):
            continue
        entry = r.get("landed_ms") or r.get("send_ms") or r.get("decision_ms")
        ex = r.get("sell_landed_ms") or r.get("led_close_ms") or r.get("exit_ms")
        net = r.get("led_net_lamports")
        closed = ex is not None and net is not None
        stake = r["stake_lamports"] / 1e9
        rc = recon_by_oid.get(r.get("order_id"), {})
        reason = rc.get("exit_reason_live") or r.get("sell_reason_bridge") or r.get("exit_reason")
        out.append({"order_id": r.get("order_id"), "tid": rc.get("tid"), "entry_ms": entry, "exit_ms": ex if closed else None, "net": net / 1e9 if closed else None,
                    "stake": stake, "ret_pct": 100.0 * net / r["stake_lamports"] if closed else None, "reason": reason if closed else "open", "closed": closed,
                    "fees": r.get("led_fees_lamports")})
    return sorted(out, key=lambda t: t["entry_ms"])


def nearest(trades, t_ms, window_s=MATCH_WINDOW_S):
    """trades sorted by entry_ms; the one whose entry is nearest t_ms within the window, else None"""
    keys = [t["entry_ms"] for t in trades]
    i = bisect.bisect_left(keys, t_ms)
    best = None
    for j in (i - 1, i):
        if 0 <= j < len(trades):
            d = abs(trades[j]["entry_ms"] - t_ms)
            if d <= window_s * 1000 and (best is None or d < best[0]):
                best = (d, trades[j])
    return best[1] if best else None


def refusal_word(why):
    w = str(why or "").split(":")[0]
    cat = w
    if w in ("stop_file", "stop", "drain", "lane_stop") or "drain" in w:
        cat = "drain_stop"
    elif w.startswith("lane_budget") or w == "committed_loss_stop":
        cat = "lane_budget"
    elif w == "lane_full":
        cat = "max_open"
    elif w == "lane_daily_stop":
        cat = "daily_stop"
    elif w.startswith("a3_pause"):
        cat = "a3_pause"
    return w, cat


def skipped_signals(rows, recon_rows):
    """one entry per distinct skipped signal: recon sim_only rows (joined to the live refusal at the same second), live refusals with no sim_only row, host gap refusals"""
    refused = [r for r in rows if r.get("kind") == "order" and not r.get("sent") and r.get("refused_why")]
    used = set()
    sigs = []
    for rr in recon_rows:
        if rr.get("class") != "sim_only":
            continue
        t = parse_iso(rr["entry_utc"])
        hit = None
        for k, r in enumerate(refused):
            if k not in used and abs(r["decision_ms"] // 1000 * 1000 - t) <= JOIN_WINDOW_S * 1000:
                hit = k
                break
        if hit is not None:
            used.add(hit)
            w, cat = refusal_word(refused[hit]["refused_why"])
            sigs.append({"t_ms": t, "tid": rr["tid"], "reason": w, "cat": cat, "source": "live refusal + recon sim_only", "recon_reason": rr.get("reason"), "ghost": rr.get("reason") in GHOST_REASONS, "net_sim_sol": rr.get("net_sim_sol")})
        else:
            rs = rr.get("reason") or "unexplained"
            ghost = rs in GHOST_REASONS
            if rs.startswith("executor:"):
                w, cat = refusal_word(rs[len("executor:"):])
            elif rs == "restart_lockout":
                w = cat = rs
            else:
                w = cat = rs
            sigs.append({"t_ms": t, "tid": rr["tid"], "reason": w, "cat": cat, "source": "recon sim_only", "recon_reason": rs, "ghost": ghost, "net_sim_sol": rr.get("net_sim_sol")})
    for k, r in enumerate(refused):
        if k in used:
            continue
        w, cat = refusal_word(r["refused_why"])
        sigs.append({"t_ms": r["decision_ms"], "tid": None, "reason": w, "cat": cat, "source": "live refusal (no osb-a sim_only row)", "recon_reason": None})
    seen_slots = set()
    for r in rows:
        if r.get("kind") == "gap_refusal":
            key = (r.get("trig_slot"), r.get("reason"))
            if key in seen_slots:
                continue
            seen_slots.add(key)
            sigs.append({"t_ms": r["trig_ms"], "tid": None, "reason": "feed_gap:" + str(r.get("reason")), "cat": "feed_gap", "source": "host gap refusal", "recon_reason": None})
    return sorted(sigs, key=lambda s: s["t_ms"])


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


def trade_line(t):
    return "| %s | %s | %s | %s | %.4f | %s | %s | %s |" % (t.get("order_id") or t.get("tid") or "-", iso(t["entry_ms"]), iso(t["exit_ms"]) if t["exit_ms"] else "open", t["reason"],
                                                           t["stake"], f6(t["net"]), "n/a" if t["ret_pct"] is None else "%+.2f%%" % t["ret_pct"], t["tid"] or "-")


def paper_cell(t):
    if t is None:
        return "no paper entry"
    if not t["closed"]:
        return "%s %s open" % (t["tid"], iso(t["entry_ms"]))
    return "%s %s -> %s %s %s SOL (flat leg, 0.25 stake)" % (t["tid"], iso(t["entry_ms"]), iso(t["exit_ms"]), t["reason"], f6(t["net"]))


def build(args, now_utc=None):
    """returns (markdown, exit_code)"""
    day = args.day
    d0, d1 = day_bounds(day)
    missing = []
    try:
        board = load_json(args.board, "board", BOARD_SCHEMA)
        recon = load_json(args.recon, "recon", RECON_SCHEMA)
        xrows, xhdr, xmeta_path = load_extract(args.extract)
        ba, ra = paper_book(board, BOOK_V2)
        bc, rc = paper_book(board, BOOK_V4)
    except Missing as e:
        return "# FLOOR v4 vs current rule, %s: INCOMPLETE\n\nMISSING INPUT: %s\n\nNo number was invented. %s\n" % (day, e, BANNER), 2
    switch_ms = parse_iso(args.switch_utc) if args.switch_utc else None
    post = switch_ms is not None and d1 > switch_ms
    gen = now_utc or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    pa, pc = paper_trades(ra), paper_trades(rc)
    recon_rows = recon.get("rows", [])
    by_oid = {r["order_id"]: r for r in recon_rows if r.get("order_id")}
    live = live_trades(xrows, by_oid)
    L = []
    w = L.append
    w("# FLOOR v4 vs current rule, UTC day %s" % day)
    w("")
    w("**%s.**" % BANNER)
    w("")
    w("## 1. Header")
    w("")
    w("- day: %s; generated_utc: %s; live rule on this day: %s" % (day, gen, "l1-floor-v4 (after switch %s)" % args.switch_utc if post else "l1-floor-v2 (PRE-SWITCH%s)" % ("" if switch_ms else ", no --switch-utc given")))
    w("- board: %s sha256 %s; generated_utc %s; tape_through_utc %s; board_version %s" % (args.board, sha256_file(args.board), board.get("generated_utc"), board.get("tape_through_utc"), board.get("board_version")))
    w("- recon: %s sha256 %s; status %s; generated_utc %s; window %s to %s; book_id %s" % (args.recon, sha256_file(args.recon), recon.get("status"), recon.get("generated_utc"),
                                                                                       (recon.get("window") or {}).get("from_utc"), (recon.get("window") or {}).get("to_utc"), recon.get("book_id")))
    mp = xmeta_path if os.path.isfile(xmeta_path) else None
    w("- live extract: %s sha256 %s; as_of_utc %s; header arm %s%s" % (args.extract, sha256_file(args.extract), iso(xhdr["as_of_ms"]) if xhdr.get("as_of_ms") else "n/a", xhdr.get("arm"),
                                                                     "; meta sha256 %s" % sha256_file(mp) if mp else "; meta file missing"))
    sim_off = recon.get("status") != "PASS"
    w("- paper status: recon %s%s. Paper books: %s (%s, start %s) and %s (%s, start %s), 0.25 row; live stake is 0.75." % (recon.get("status"), " = SIM OFF: not decision-grade" if sim_off else "", BOOK_V2, "v2 current rule",
                                                                                                                           ba.get("start_instant_utc"), BOOK_V4, "v4", bc.get("start_instant_utc")))
    tape = board.get("tape_through_utc")
    complete = tape is not None and parse_iso(tape) >= d1 + 90 * 60 * 1000
    w("- day coverage: board tape through %s; the day is %s (the board counts a day complete 90 min after its end)." % (tape, "complete on the tape" if complete else "PARTIAL: figures can still change"))
    rwin = (recon.get("window") or {}).get("to_utc")
    w("- recon covers the day: %s" % ("yes" if rwin and parse_iso(rwin) >= d1 else "NO, recon window ends %s; sim_only reasons for later signals are not yet known" % rwin))
    w("- booking: net SOL on the exit (close) UTC day, like the board. Live net = lane ledger net after fees and rent. Paper = flat 15%% fail leg unless marked pressure. Match rule: paper partner by nearest entry instant within +-%d s (no mint is exposed by the board or recon); unmatched = said so." % MATCH_WINDOW_S)
    w("- board unpriced_entries: %s %s, %s %s (counted, not valued)" % (BOOK_V2, ra.get("unpriced_entries"), BOOK_V4, rc.get("unpriced_entries")))
    # cross-check of my day sums against the board per_day rows
    for bid, r, pt in ((BOOK_V2, ra, pa), (BOOK_V4, rc, pc)):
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
    th = "| order_id | entry | exit | exit reason | size SOL | net SOL after fees | return % | osb-a tid |\n|---|---|---|---|---|---|---|---|"
    w("Closed on %s (booked on the exit day): %d, total %s SOL" % (day, len(closed_day), f6(sum(t["net"] for t in closed_day))))
    w("")
    if closed_day:
        w(th)
        for t in closed_day:
            w(trade_line(t))
    else:
        w("(none)")
    w("")
    w("Opened on %s: %d (of which still open now: %d)" % (day, len(opened_day), sum(1 for t in opened_day if not t["closed"])))
    w("")
    if opened_day:
        w(th)
        for t in opened_day:
            w(trade_line(t))
    else:
        w("(none)")
    w("")
    # ---- 3 skipped
    sigs = [s for s in skipped_signals(xrows, recon_rows) if d0 <= s["t_ms"] < d1]
    w("## 3. Skipped signals (%d)" % len(sigs))
    w("")
    cats = {}
    for s in sigs:
        cats[s["cat"]] = cats.get(s["cat"], 0) + 1
    w("By reason: %s" % (", ".join("%s %d" % (k, v) for k, v in sorted(cats.items())) or "none"))
    w("Would-have outcome = the paper trade of that book (0.25 stake, flat leg) with the nearest entry within +-%d s. osb-a = v2 paper, osb-ce1 = v4 paper. A drain day appears as reason drain_stop (stop_file, STOP, drain)." % MATCH_WINDOW_S)
    w("")
    if sigs:
        w("| signal instant | reason | source | osb-a (v2 paper) | osb-ce1 (v4 paper) |\n|---|---|---|---|---|")
        for s in sigs:
            a = next((t for t in pa if t["tid"] == s["tid"]), None) if s["tid"] else None
            a = a or nearest(pa, s["t_ms"])
            c = nearest(pc, s["t_ms"])
            w("| %s | %s | %s | %s | %s |" % (iso(s["t_ms"]), s["reason"], s["source"], paper_cell(a), paper_cell(c)))
    else:
        w("(none)")
    w("")
    # ---- 4 ghosts
    ghosts = [s for s in sigs if s.get("ghost")]
    w("## 4. Host-only ghosts (%d)" % len(ghosts))
    w("")
    w("Rows the host booked in the paper book that no executor reason explains (recon sim_only with reason %s; recon executor_unlisted total %s over its whole window). They are listed so the books stay comparable." % ("/".join(GHOST_REASONS), recon.get("executor_unlisted")))
    w("")
    if ghosts:
        w("| tid | entry | recon reason | osb-a paper outcome | osb-ce1 paper outcome |\n|---|---|---|---|---|")
        for s in ghosts:
            a = next((t for t in pa if t["tid"] == s["tid"]), None)
            w("| %s | %s | %s | %s | %s |" % (s["tid"], iso(s["t_ms"]), s["recon_reason"], paper_cell(a), paper_cell(nearest(pc, s["t_ms"]))))
    else:
        w("(none)")
    w("")
    # ---- 5 head to head
    w("## 5. Head-to-head")
    w("")
    common = max(parse_iso(ba["start_instant_utc"]), parse_iso(bc["start_instant_utc"]))  # window common to both paper books
    since = switch_ms if post else common
    label = "since switch %s" % args.switch_utc if post else "PRE-SWITCH, from the later paper start %s (common window)" % iso(common)
    live_rule = "live v4" if post else "live v2 (pre-switch)"

    def window_rows(ts, lo_ms, hi_ms, by_entry=False):
        out = []
        for t in ts:
            if not t["closed"]:
                continue
            if by_entry:
                if t["entry_ms"] < (lo_ms or 0) or t["exit_ms"] >= hi_ms:
                    continue
            elif not (lo_ms <= t["exit_ms"] < hi_ms):
                continue
            out.append(t)
        return out

    def table(title, lo, hi, by_entry):
        w("### %s" % title)
        w("")
        w(HDR)
        sl, sa, sc = (stats(window_rows(x, lo, hi, by_entry)) for x in (live, pa, pc))
        w("| %s (0.75) | %s |" % (live_rule, stat_cells(sl, press=False)))
        w("| osb-a v2 paper (0.25) | %s |" % stat_cells(sa))
        w("| osb-ce1 v4 paper (0.25) | %s |" % stat_cells(sc))
        w("| osb-a x3, linear scaling, impact not modelled | %s |" % stat_cells(scale(sa, LIVE_STAKE_SCALE)))
        w("| osb-ce1 x3, linear scaling, impact not modelled | %s |" % stat_cells(scale(sc, LIVE_STAKE_SCALE)))
        w("")
        return sl, sa, sc

    table("Day %s (rows closed that UTC day)" % day, d0, d1, False)
    lo = since
    sl, sa, sc = table("Cumulative %s; entries at or after the start, closed by the end of %s" % (label, day), lo, d1, True)
    # ---- 6 checkpoint
    w("## 6. Checkpoint line (values only, no decision)")
    w("")
    rc_code = 0
    left_days = (parse_iso(CHECKPOINT_UTC) - d1) / DAY_MS
    if not post:
        w("- v4 live closed trades: n/a (pre-switch); days to %s from the end of %s: %.2f" % (CHECKPOINT_UTC, day, left_days))
        w("- step-back tests: not yet applicable (pre-switch). Values below are PRE-SWITCH comparisons of the same kind, for reference only:")
    else:
        w("- v4 live closed trades: %d/%d; days to %s from the end of %s: %.2f" % (sl["n"], CHECKPOINT_N, CHECKPOINT_UTC, day, left_days))
    span_days = max((d1 - since) / DAY_MS, 1e-9)
    if post:
        v4_per_day = sl.get("total", 0.0) / span_days
        if args.baseline_sol_per_day is None:
            w("- test 1 (live v4 SOL/day vs the v2 7-complete-day baseline before the drain start): live v4 %s SOL/day over %.3f days; baseline MISSING (--baseline-sol-per-day not given)" % (f6(v4_per_day), span_days))
            rc_code = 3
        else:
            w("- test 1 (live v4 SOL/day vs the v2 7-complete-day baseline before the drain start): live v4 %s SOL/day over %.3f days; baseline %s SOL/day; difference %s" % (
                f6(v4_per_day), span_days, f6(args.baseline_sol_per_day), f6(v4_per_day - args.baseline_sol_per_day)))
    else:
        w("- test 1: n/a pre-switch (baseline given: %s)" % (f6(args.baseline_sol_per_day) if args.baseline_sol_per_day is not None else "not given"))
    la, a3 = sl.get("total"), sa.get("total")
    w("- test 2 (live %s vs osb-a shadow, same window and same signals): live %s SOL (n %d); osb-a 0.25 %s SOL (n %d), x3 %s SOL; live minus osb-a x3 %s" % (
        "v4" if post else "v2", f6(la), sl["n"], f6(a3), sa["n"], f6(a3 * LIVE_STAKE_SCALE if a3 is not None else None), f6(la - a3 * LIVE_STAKE_SCALE if la is not None and a3 is not None else None)))
    ct, at = sc.get("total"), sa.get("total")
    w("- test 3 (osb-ce1 vs osb-a, same window, 0.25 row): osb-ce1 %s SOL (n %d); osb-a %s SOL (n %d); difference %s" % (f6(ct), sc["n"], f6(at), sa["n"], f6(ct - at if ct is not None and at is not None else None)))
    w("")
    w("Not read: exit-time order books, impact at 0.75 (the x3 rows are linear), anything on a live dir or the wallet. %s" % BANNER)
    return "\n".join(L) + "\n", rc_code


def atomic_write(path, text):
    d = os.path.dirname(os.path.abspath(path))
    fd, tmp = tempfile.mkstemp(dir=d, prefix=".fv4rep.", suffix=".tmp")
    with os.fdopen(fd, "w") as f:
        f.write(text)
    os.replace(tmp, path)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--day", required=True, help="UTC day YYYY-MM-DD")
    ap.add_argument("--switch-utc", default=None, help="ISO instant of the v2 -> v4 live switch; absent = pre-switch")
    ap.add_argument("--out", required=True)
    ap.add_argument("--baseline-sol-per-day", type=float, default=None, help="live v2 SOL/day over the 7 complete days before the drain start")
    ap.add_argument("--board", default=DEFAULT_BOARD)
    ap.add_argument("--recon", default=DEFAULT_RECON)
    ap.add_argument("--extract", default=DEFAULT_EXTRACT)
    ap.add_argument("--generated-utc", default=None, help="test hook")
    a = ap.parse_args(argv)
    try:
        d0, _ = day_bounds(a.day)
        if a.switch_utc:
            parse_iso(a.switch_utc)
    except ValueError:
        print("bad --day or --switch-utc", file=sys.stderr)
        return 2
    text, code = build(a, a.generated_utc)
    try:
        atomic_write(a.out, text)
    except OSError as e:
        print("cannot write %s: %s" % (a.out, type(e).__name__), file=sys.stderr)
        return 2
    if code:
        print("exit %d: see the report text (%s)" % (code, a.out), file=sys.stderr)
    return code


if __name__ == "__main__":
    sys.exit(main())
