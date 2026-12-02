#!/usr/bin/env python3
"""JUP-ORGANIC step 2 PRICER (condition C5), QP-RULING-1202-jup-organic-step2 sections 2 to 4.

Prices the resolver's events (scripts/research/jup_organic_resolve.py: events.jsonl + mints/*.json) on the hard-link tapecopy of the research-0 hv7
tip tape. Subcommands:
  price   design (in-sample) run, or the single holdout read (--holdout --pick FILE --pick-sha256 HASH).
  pick    the fixed section 3.4 pick rule on a design report -> PICK file + its sha256 (written BEFORE any holdout pricing).

This module is a library first: every rule below is a function the tests call on SYNTHETIC rows. It was built and tested without opening any tape-* file.
Tape rows follow tools/arena_tape_schema.md (arena_tape_v1 plus tip-adapter keys, tools/arena_tip_adapter.py docstring): PumpSwap `trade` rows carry
`pool, side, sol_lamports, token_raw, quote_reserve, base_reserve` (PRE-trade, V excluded), `virtual_quote_reserves` (event V, PRE-trade), `block_time`, `slot`,
`tx_index`, `event_index`, `quote_mint`.

REUSED, not re-implemented (file:line at the base commit 12369aea):
  tools/arena_stack.py:147   round_trip        PumpSwap round trip with V in Q, fee tiers, guard, stranded/invalid states, haircuts
  tools/arena_stack.py:231   fail_legs         flat 15% and pressure-fail legs (intercept refit per cell, mean p = 0.289, slope scale 1)
  tools/arena_stack.py:247   boot_lo           1,000 draws, seed 1, 5th percentile
  tools/arena_stack.py:99-102 / 90-92           state convention: the state after the last print is derived with FINAL_FEE (mint_states QX/BX)
  tools/arena_stack.py:41-44 F.EXIT_LAG_S, F.FINAL_FEE
  tools/arena_pool_table.py:33-35 WSOL, FEE, V_LO, V_HI;  tools/arena_rule_l1.py:41-44 Q_STAR (0.5 SOL vault test), ALIVE_S, AGE_LO (FLOOR universe test)
  tools/arena_zst.py:59 open_zst (closed .zst hours)
  scripts/research/jup_organic_resolve.py     refusal() path rules, parse_iso_ms, day_of, complete_days, AGE_MS, REFRACTORY_MS, read_resolutions
  scripts/research/floor_nov_pnl.py:~26-36   (stats shape: ex-top-3 and per-day totals)

FLOOR overlap O1-O3 and K2 are built (tools/arena_rule_l1.py L1Rule._floor_option :154-175 and the on_row conditions :70-113, on the same tapecopy prints). The fee is taken
per leg from a schedule by block time (default: the lab tier table in every segment; see the schedule comment). Nothing here has been run on real data.

Seals: the pricer opens only files named tape-<hour>.jsonl[.zst] directly inside the tapecopy root (never a symlink), never an hour at or past the mode's
ceiling, never any path on the section 2.1 refusal list. Per-trade output stays under the scratch out dir; prints are aggregate and per-cell only.
"""
import argparse
import bisect
import collections
import hashlib
import json
import math
import os
import re
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import numpy as np  # noqa: E402
import jup_organic_resolve as J  # noqa: E402
from tools import arena_stack as A  # noqa: E402
from tools import arena_pool_table as PT  # noqa: E402
from tools import arena_rule_l1 as L1  # noqa: E402
from tools import arena_rule_l1_v4 as V4  # noqa: E402
from tools import arena_zst  # noqa: E402
import contextlib  # noqa: E402

TAPECOPY_ROOT = J.TAPECOPY_ROOT
OUT_ROOT = J.OUT_ROOT
HOUR_MS = 3_600_000
DAY_MS = 86_400_000
D0_MIN_MS = J.parse_iso_ms("2026-11-21T00:00:00Z")
DESIGN_EVENT_END_MS = J.parse_iso_ms("2026-12-01T00:00:00Z")      # events at/after are the buffer: never priced
DESIGN_TAPE_CEILING_MS = J.parse_iso_ms("2026-12-02T00:00:00Z")   # section 2.3: no tape hour >= this in design mode
HOLDOUT_START_MS = J.parse_iso_ms("2026-12-03T00:00:00Z")
HOLDOUT_CAP_MS = J.parse_iso_ms("2026-12-20T00:00:00Z")
HOLDOUT_TAIL_MS = 25 * HOUR_MS                                     # exits read tape up to end + 24 h; the ruling reads at end + 25 h

SLOT_S = 0.4                    # seconds per slot for the pressure features (arena slot; disclosed)
ENTRY_LEG_S = 6.9               # 5 s decision/build + 1.9 s landing (section 3.2)
ENTRY_WINDOW_S = 600
SENS_DELAYS_S = (0, 60, 300)    # primary, +60 s, +300 s (the sensitivity legs are not cells)
STAKES_SOL = (0.25, 0.75)       # 0.25 decides
DECIDING_STAKE = 0.25
SEND_REPORT_ONLY = A.SEND_FEE_DECIDING  # 505,000: report-only run (QP answer 1), never used for the PICK
SEND_LAMPORTS_DEFAULT = 160_000  # floor_nov_pnl.py docstring (rent correction 2026-11-12); arena_stack.SEND_FEE_DECIDING (505,000) is the older value
Q_STAR_LAMPORTS = L1.Q_STAR     # 0.5 SOL real-vault test (b: strictly above; a: at or below)
ALIVE_MS = L1.ALIVE_S * 1000
MIN_ELIGIBLE_N = 30
PICK_SCHEMA = "jup-organic-pick-v1"

# the 10 cells of section 3.3 (m = 10), fixed; nothing may be added after a priced output exists
EXITS_B = (("H1h", 3600.0, None), ("H1h_SL15", 3600.0, 0.15), ("H6h", 21600.0, None), ("H6h_SL15", 21600.0, 0.15))
EXIT_A = ("FLOORv2_TP1.5_24h", 86400.0, None)


def build_cells():
    cells = {}
    for ev in ("E1d", "E2d"):
        for name, hold, sl in EXITS_B:
            cells["b|%s|%s" % (ev, name)] = {"variant": "b", "type": ev, "hold_s": hold, "stop": sl, "tp": None}
        cells["a|%s|%s" % (ev, EXIT_A[0])] = {"variant": "a", "type": ev, "hold_s": EXIT_A[1], "stop": None, "tp": 1.5}
    return cells


CELLS = build_cells()
assert len(CELLS) == 10


class Refused(Exception):
    pass


# ---------------------------------------------------------------- fee schedule by block time (section 3.1)
# Segment boundaries (instants from DEC/DEC-035-live-learning-lane.md "Section 4 resume record, 2026-11-21" and "2026-11-26"):
#   2026-11-20T19:27:54Z  fees program upgrade (pump 19:28:03Z, PumpSwap 19:28:12Z): the tier table lives in the fees program, so its instant opens the segment.
#   2026-11-25T21:08:54Z  PumpSwap GlobalConfig UpdateFeeConfig (slot 473891616): the review PR #1502 byte diff is the 8 protocol-fee RECIPIENTS only; LP 20 bps, protocol 5 bps,
#                          creator 5 bps byte-identical.
# What the repo evidences about the RATES: ARTIFACTS/lab/a3-repin-2026-11-20-pump-pumpswap-fees-program-upgrade-review.md F5 (no post triple outside the pre set except one
# 0.0278% event, max total 125 bps in both, event-weighted mean total 103.36 pre vs 100.02 post, a mix effect) and the W1 watch (/data/mal/hunt-1008/ops/watch/pump-tax.jsonl:
# block0_tax_bps 0 on every line, GlobalConfig length 1104 and sha unchanged 11-28..12-02). So the DEFAULT schedule carries the lab's tier table (arena_stack.FEE_TIERS,
# max 125 bps) with extra_bps 0 in every segment. It is a schedule, not one constant: each leg uses the segment of ITS OWN block time, and a different table per segment
# is supplied with --fee-schedule FILE (QP question in the PR). The schedule's sha256 goes in the report.
SCHEDULE_BOUNDS = (("pre_2026-11-20T19:27:54Z", 0), ("fees_redeploy_2026-11-20T19:27:54Z", J.parse_iso_ms("2026-11-20T19:27:54Z")),
                   ("fee_config_2026-11-25T21:08:54Z", J.parse_iso_ms("2026-11-25T21:08:54Z")))


def default_schedule():
    return [{"name": n, "from_ms": f, "extra_bps": 0.0, "tiers": [list(t) for t in A.FEE_TIERS]} for n, f in SCHEDULE_BOUNDS]


def check_schedule(sch):
    if not sch or sch[0]["from_ms"] != 0 or any(a["from_ms"] >= b["from_ms"] for a, b in zip(sch, sch[1:])):
        raise Refused("fee schedule: segments must start at from_ms 0 and be strictly increasing")
    for g in sch:
        th = [t[0] for t in g["tiers"]]
        if not g["tiers"] or th != sorted(th) or th[0] != 0 or any(not (0 < t[1] < 1e6) for t in g["tiers"]):
            raise Refused("fee schedule: bad tier table in segment %s" % g.get("name"))
    return sch


def load_schedule(path, file_sha256=None):
    """The schedule file, pinned: the sha256 of its BYTES must equal file_sha256 (the PIN records it). The CLI requires the pin."""
    with open(path, "rb") as fh:
        raw = fh.read()
    if file_sha256 is None or hashlib.sha256(raw).hexdigest() != file_sha256:
        raise Refused("fee schedule file sha256 pin missing or not equal to the file")
    return check_schedule(json.loads(raw))


def schedule_sha256(sch):
    return hashlib.sha256(json.dumps(sch, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def segment_at(sch, bt_s):
    """the segment in force at block_time bt_s (seconds); a boundary instant belongs to the NEW segment"""
    t = bt_s * 1000
    seg = sch[0]
    for g in sch:
        if g["from_ms"] <= t:
            seg = g
    return seg


def fee_ppm_seg(seg, Q, B):
    """arena_stack.fee_ppm (tools/arena_stack.py:79-84) on the segment's table, plus its extra_bps (100 ppm per bp)"""
    th = np.array([t[0] for t in seg["tiers"]], float)
    pp = np.array([t[1] for t in seg["tiers"]], float)
    mcap = np.asarray(Q, float) / (np.asarray(B, float) * 1000.0) * 1e9
    idx = np.searchsorted(th, mcap + 1e-9, side="right") - 1
    return pp[np.clip(idx, 0, len(pp) - 1)] + seg.get("extra_bps", 0.0) * 100.0


@contextlib.contextmanager
def leg_fees(seg_entry, seg_exit):
    """arena_stack.round_trip calls fee_ppm exactly twice, buy leg first (`f = fee_ppm(Qe, Be)`, then the sell leg fee_ppm(Qa, Ba)). Route those two calls to the
    segment of each leg's own block time; any other call count is an error (a test pins it)."""
    segs = [seg_entry, seg_exit]
    orig = A.fee_ppm
    n = {"i": 0}

    def fee(Q, B):
        if n["i"] >= 2:
            raise RuntimeError("round_trip called fee_ppm more than twice")
        g = segs[n["i"]]
        n["i"] += 1
        return fee_ppm_seg(g, Q, B)
    A.fee_ppm = fee
    try:
        yield n
    finally:
        A.fee_ppm = orig
    if n["i"] != 2:
        raise RuntimeError("round_trip called fee_ppm %d times, expected 2" % n["i"])


DEFAULT_SCHEDULE = default_schedule()


# ---------------------------------------------------------------- windows, ceilings, the PICK lock
def check_window(start_ms, end_ms, holdout=False, pick=None):
    """Return the tape ceiling (ms, exclusive) for the run, or raise Refused.
    design: events in [start, end) inside [2026-11-21, 2026-12-01); tape ceiling 2026-12-02T00Z (hard).
    holdout: needs a loaded PICK record; events inside [2026-12-03, 2026-12-20], whole UTC days; tape ceiling end + 25 h."""
    if end_ms <= start_ms:
        raise Refused("empty window")
    if not holdout:
        if pick is not None:
            raise Refused("a PICK record is only for --holdout")
        if start_ms < D0_MIN_MS:
            raise Refused("design window starts before 2026-11-21T00Z")
        if end_ms > DESIGN_EVENT_END_MS:
            raise Refused("design window must end by 2026-12-01T00Z: later events are the buffer/holdout and are never priced in design mode")
        return DESIGN_TAPE_CEILING_MS
    if pick is None:
        raise Refused("holdout events need the PICK record (--pick FILE --pick-sha256 HASH)")
    if start_ms < HOLDOUT_START_MS or end_ms > HOLDOUT_CAP_MS:
        raise Refused("holdout window must lie in [2026-12-03T00Z, 2026-12-20T00Z]")
    if (start_ms % DAY_MS) or (end_ms % DAY_MS):
        raise Refused("holdout window must be whole UTC days")
    return end_ms + HOLDOUT_TAIL_MS


def event_allowed(known_ms, start_ms, end_ms):
    return isinstance(known_ms, int) and not isinstance(known_ms, bool) and start_ms <= known_ms < end_ms


def pick_digest(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        h.update(fh.read())
    return h.hexdigest()


def load_pick(path, sha256, out_root=OUT_ROOT):
    """The PICK lock: the file must exist under the out area, hash to the named sha256 and carry a valid cell. Returns the record."""
    if not path or not sha256:
        raise Refused("holdout needs --pick and --pick-sha256")
    why = J.refusal(path, (out_root,))
    if why:
        raise Refused(why)
    if not os.path.isfile(path):
        raise Refused("PICK record does not exist: %s" % path)
    got = pick_digest(path)
    if got != sha256:
        raise Refused("PICK sha256 mismatch")
    with open(path) as fh:
        rec = json.load(fh)
    if rec.get("schema") != PICK_SCHEMA or rec.get("cell") not in CELLS:
        raise Refused("PICK record is not a %s record with one of the 10 cells" % PICK_SCHEMA)
    if (rec.get("k2") or {}).get("kill"):
        raise Refused("PICK record carries a K2 kill: the holdout is never read")
    rec["_sha256"] = got
    return rec


# ---------------------------------------------------------------- tape reading (closed hours, tapecopy only)
HOUR_RE = re.compile(r"^tape-(\d{4}-\d{2}-\d{2}T\d{2})\.jsonl(\.zst)?$")


def hour_ms_of(name):
    m = HOUR_RE.match(name)
    return J.parse_iso_ms(m.group(1) + ":00:00Z") if m else None


def list_hours(root, ceiling_ms, lo_ms, hi_ms, stats=None):
    """Names only (os.scandir; nothing is opened): {hour_ms: path}. An hour at/after the ceiling is refused and counted, never opened.
    A symlink is refused (the tapecopy holds hard links). Both .jsonl and .jsonl.zst for one hour: the .jsonl wins (tape schema)."""
    stats = stats if stats is not None else collections.Counter()
    out = {}
    why = J.refusal(root, (root,))
    if why:
        raise Refused(why)
    for de in sorted(os.scandir(root), key=lambda d: d.name):
        h = hour_ms_of(de.name)
        if h is None:
            continue
        if h >= ceiling_ms:
            stats["hours_refused_ceiling"] += 1
            continue
        if h + HOUR_MS <= lo_ms or h >= hi_ms:
            continue
        if de.is_symlink():
            stats["hours_refused_symlink"] += 1
            continue
        why = J.refusal(de.path, (root,))
        if why:
            raise Refused(why)
        if h not in out or de.name.endswith(".jsonl"):
            out[h] = de.path
    return out


def iter_lines(path):
    if path.endswith(".zst"):
        rd = arena_zst.open_zst(path)
        buf = b""
        try:
            while True:
                chunk = rd.read()
                if not chunk:
                    break
                buf += chunk
                *lines, buf = buf.split(b"\n")
                for ln in lines:
                    yield ln
            if buf:
                yield buf
        finally:
            rd.close()
    else:
        with open(path, "rb") as fh:
            for ln in fh:
                yield ln


def iter_rows(path, stats):
    for ln in iter_lines(path):
        ln = ln.strip()
        if not ln:
            continue
        try:
            r = json.loads(ln)
        except ValueError:
            stats["bad_lines"] += 1
            continue
        if isinstance(r, dict):
            yield r


def _int(x):
    return x if isinstance(x, int) and not isinstance(x, bool) else None


def v_of(r):
    """Event V (lamports, signed, PRE-trade). Plural key per the tape schema; the singular is accepted only if the plural is absent. None = no V."""
    for k in ("virtual_quote_reserves", "virtual_quote_reserve"):
        if k in r:
            v = r[k]
            return v if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) else None
    return None


def parse_trade(r, pools, stats):
    """A PumpSwap WSOL trade row of a wanted pool -> print dict, else None (counted). A row without V is KEPT with v=None (the pricer refuses it where needed)."""
    if r.get("type") != "trade" or r.get("prog") != "pumpswap" or r.get("venue", "pumpswap") != "pumpswap":
        return None
    pool = r.get("pool")
    if pool not in pools:
        return None
    if r.get("quote_mint") != PT.WSOL:
        stats["refused_quote_not_wsol"] += 1
        return None
    bt, sl, so, tk, q, b = (_int(r.get(k)) for k in ("block_time", "slot", "sol_lamports", "token_raw", "quote_reserve", "base_reserve"))
    if None in (bt, sl, so, tk, q, b) or r.get("side") not in ("buy", "sell"):
        stats["refused_bad_row"] += 1
        return None
    v = v_of(r)
    if v is None:
        stats["refused_no_v"] += 1
    return {"pool": pool, "bt": bt, "slot": sl, "tx": _int(r.get("tx_index")) or 0, "ev": _int(r.get("event_index")) or 0, "buy": r["side"] == "buy",
            "sol": so, "tok": tk, "q": q, "b": b, "v": v}


def load_prints(root, windows, ceiling_ms, stats=None):
    """windows {pool: (lo_ms, hi_ms)} -> ({pool: [print]} sorted by (slot, tx, event), gaps [(from_ms, to_ms)], tape_end_ms, stats)."""
    stats = stats if stats is not None else collections.Counter()
    lo = min(w[0] for w in windows.values()) if windows else 0
    hi = max(w[1] for w in windows.values()) if windows else 0
    hours = list_hours(root, ceiling_ms, lo, hi, stats)
    prints = collections.defaultdict(list)
    gaps = []
    for h in sorted(hours):
        stats["hours_read"] += 1
        for r in iter_rows(hours[h], stats):
            if r.get("type") == "gap":
                a, b = _int(r.get("from_ms")), _int(r.get("to_ms"))
                if a is not None and b is not None:
                    gaps.append((a, b))
                continue
            p = parse_trade(r, windows, stats)
            if p is not None:
                w = windows[p["pool"]]
                if w[0] <= p["bt"] * 1000 < w[1]:
                    prints[p["pool"]].append(p)
    for pl in prints.values():
        pl.sort(key=lambda p: (p["slot"], p["tx"], p["ev"]))
    tape_end = (max(hours) + HOUR_MS) if hours else 0
    stats["tape_start_ms"] = min(hours) if hours else 0
    return prints, gaps, min(tape_end, ceiling_ms), stats


# ---------------------------------------------------------------- pool series: states with V, PRE-trade convention
class PoolSeries:
    """Prints of one pool. State i (0 <= i < n) is the PRE-trade state of print i; state n is derived after the last print with FINAL_FEE
    (the mint_states convention, tools/arena_stack.py:90-92). The state AFTER print j is therefore state j+1: apply the print, then our trade."""

    def __init__(self, prints):
        self.p = prints
        self.n = len(prints)
        self.bt = [x["bt"] for x in prints]
        self.slot = [x["slot"] for x in prints]
        self.rq = [x["q"] for x in prints]
        self.b = [x["b"] for x in prints]
        self.v = [x["v"] for x in prints]
        if self.n:
            x = prints[-1]
            self.rq.append(x["q"] + x["sol"] * (1 - A.FINAL_FEE) if x["buy"] else x["q"] - x["sol"] / (1 - A.FINAL_FEE))
            self.b.append(x["b"] - x["tok"] if x["buy"] else x["b"] + x["tok"])
            self.v.append(x["v"])
        buys = [1 if x["buy"] else 0 for x in prints]
        self.cib = [0]
        self.cbv = [0.0]
        for x, ib in zip(prints, buys):
            self.cib.append(self.cib[-1] + ib)
            self.cbv.append(self.cbv[-1] + (x["sol"] if ib else 0.0))

    def state(self, i):
        """(Q incl V, B, real quote) or None when the print behind it carries no V (never priced with V = 0)."""
        if i < 0 or i > self.n or self.v[i] is None:
            return None
        return (self.rq[i] + self.v[i], float(self.b[i]), float(self.rq[i]))

    def after(self, j):
        return self.state(j + 1)

    def first_at_or_after(self, t_ms):
        """first print index with block_time*1000 >= t_ms (bt is integer seconds)"""
        lo, hi = 0, self.n
        while lo < hi:
            mid = (lo + hi) // 2
            if self.bt[mid] * 1000 >= t_ms:
                hi = mid
            else:
                lo = mid + 1
        return lo

    def last_at_or_before(self, t_ms):
        return self.first_at_or_after(t_ms + 1) - 1

    def last_known_by(self, known_ms):
        """last print whose WHOLE second is over at known_at: (bt + 1) * 1000 <= known_ms. A print stamped with the second in which known_at falls may be up to 999 ms
        after it, so it is not known yet (QP N1)."""
        return self.first_at_or_after(known_ms - 999) - 1

    def pressure(self, e):
        """ssb = buys in the landing slot, nearby = buy lamports over slots [x - round(2/SLOT_S), x] (mint_states, tools/arena_stack.py:104-107)."""
        x = self.slot[e]
        w = int(round(A.NEARBY_WINDOW_S / SLOT_S))
        ix = bisect.bisect_left(self.slot, x)
        je = bisect.bisect_left(self.slot, x + 1)
        lo2 = bisect.bisect_left(self.slot, x - w)
        return float(self.cib[je] - self.cib[ix]), float(self.cbv[je] - self.cbv[lo2])


# ---------------------------------------------------------------- one event, one cell
def classify_variant(ps, known_ms):
    """-> ('b'|'a'|None, reason). Reserve state at the last print before known_at only (a reserve state, not an outcome).
    b: real quote vault > 0.5 SOL. a: FLOOR-universe pool: real vault <= 0.5 SOL, V in the band, alive (a print within 6 h), age >= 24 h (already an event filter)."""
    j = ps.last_known_by(known_ms)
    if j < 0:
        return None, "no_prior_print"
    st = ps.after(j)
    if st is None:
        return None, "v_missing"
    _, _, real = st
    if real > Q_STAR_LAMPORTS:
        return "b", None
    v = ps.v[j + 1]
    if not (PT.V_LO <= v <= PT.V_HI):
        return None, "not_floor_universe"
    if ps.bt[j] * 1000 < known_ms - ALIVE_MS:
        return None, "not_floor_universe"
    return "a", None


def simulate(ps, known_ms, cell, stake_sol, delay_s=0, send=SEND_LAMPORTS_DEFAULT, tape_end_ms=None, gaps=(), schedule=None, entry_leg_s=ENTRY_LEG_S):
    """One trade, or {'skip': reason}. Entry: first print with block_time >= ceil_s(known_at) + 6.9 s (+ delay); none within 600 s -> no_fill.
    The entry state is the state AFTER that print (print applied, then our trade). Costs and the guard are tools/arena_stack.round_trip, with the fee of each leg taken from
    the schedule segment of that leg's own block time (buy: entry print; sell: exit print)."""
    sch = schedule or DEFAULT_SCHEDULE
    ceil_s = -(-known_ms // 1000)
    t_entry_ms = int(round((ceil_s + entry_leg_s + delay_s) * 1000))
    e = ps.first_at_or_after(t_entry_ms)
    if e >= ps.n or ps.bt[e] * 1000 > t_entry_ms + ENTRY_WINDOW_S * 1000:
        return {"skip": "no_fill"}
    sj = ps.last_known_by(known_ms)
    spot_st = ps.after(sj) if sj >= 0 else None
    ent = ps.after(e)
    if spot_st is None or ent is None:
        return {"skip": "v_missing"}
    spot = spot_st[0] / spot_st[1]
    Qe, Be, _ = ent
    stake = stake_sol * 1e9
    seg_in = segment_at(sch, ps.bt[e])
    with leg_fees(seg_in, seg_in):
        pnl, filled = A.round_trip(stake, Qe, Be, spot, Qe, Be, send=send)
    ssb, nearby = ps.pressure(e)
    rec = {"entry_bt": ps.bt[e], "entry_slot": ps.slot[e], "ssb": ssb, "nearby": nearby, "fee_seg_in": seg_in["name"]}
    if not bool(filled):
        return dict(rec, pnl=float(pnl), filled=False, exit="guarded", label="guarded", exit_bt=ps.bt[e], exit_ms=ps.bt[e] * 1000)
    f = float(fee_ppm_seg(seg_in, Qe, Be))
    net = stake * (1 - f / 1e6)
    tok = Be * net / (Qe + net)
    mark0 = (Qe + net) / (Be - tok)
    due_ms = ps.bt[e] * 1000 + int(cell["hold_s"] * 1000)
    lag_ms = int(A.EXIT_LAG_S * 1000)
    trig, reason = None, None
    for i in range(e + 1, ps.n):
        if ps.bt[i] * 1000 >= due_ms:
            break
        st = ps.after(i)
        if st is None:
            continue                       # a print with no V is skipped for marks, never priced with V = 0
        if st[1] - tok <= 0:
            continue
        mark = (st[0] + net) / (st[1] - tok)
        if cell["stop"] is not None and mark <= (1 - cell["stop"]) * mark0:
            trig, reason = i, "stop"
            break
        if cell["tp"] is not None and mark >= cell["tp"] * mark0:
            trig, reason = i, "tp"
            break
    if trig is not None:
        t_exit = ps.bt[trig] * 1000 + lag_ms
    else:
        reason, t_exit = "time", due_ms + lag_ms
    k = ps.first_at_or_after(t_exit)
    while k < ps.n and ps.after(k) is None:
        k += 1                             # exit lands on the next print whose after-state carries V
    label = None
    if k >= ps.n:
        # no later print: mark at the last print (derived state after it), labelled
        xs = ps.state(ps.n)
        label = "open_at_ceiling" if (tape_end_ms is not None and t_exit + 2000 > tape_end_ms) else "marked_at_last_print"
        if xs is None:
            return dict(rec, skip="v_missing")
        exit_bt = ps.bt[-1]
    else:
        xs = ps.after(k)                   # the same convention as the entry: apply the print, THEN our sell (QP/reviewer 5); no sell lands before the print
        exit_bt = ps.bt[k]
    Qx, Bx, _ = xs
    seg_out = segment_at(sch, exit_bt)
    with leg_fees(seg_in, seg_out):
        pnl, filled = A.round_trip(stake, Qe, Be, spot, Qx, Bx, send=send)
    if any(a < exit_bt * 1000 and b > ps.bt[e] * 1000 for a, b in gaps):
        label = (label + "+gap_in_hold") if label else "gap_in_hold"
    return dict(rec, pnl=float(pnl), filled=bool(filled), exit=reason, label=label, exit_bt=exit_bt, exit_ms=t_exit, fee_seg_out=seg_out["name"])


# ---------------------------------------------------------------- events: filters, refractory
def select_events(events, recs, start_ms, end_ms, counts=None):
    """Window, known_at = fetch_ts only (key known_ms; no fallback to updatedAt / cycle start), resolver status, age >= 24 h, venue guard (pool present),
    then the 24 h refractory: the first event per mint wins, later ones inside 24 h are `repeat` and never priced. Returns events with pool/created."""
    c = counts if counts is not None else collections.Counter()
    out = []
    last = {}
    for e in sorted(events, key=lambda e: (e.get("known_ms") if isinstance(e.get("known_ms"), int) else -1, e.get("mint", ""), e.get("type", ""))):
        k = e.get("known_ms")
        if not event_allowed(k, 0, 1 << 62):
            c["refused_no_fetch_ts"] += 1
            continue
        if not event_allowed(k, start_ms, end_ms):
            c["outside_window"] += 1
            continue
        r = recs.get(e.get("mint"))
        if r is None or r.get("status") == "unresolved":
            c["unresolved"] += 1
            continue
        if r.get("status") != "graduated" or not r.get("pool"):
            c["not_graduated"] += 1
            continue
        if r.get("created_ms") is None or k - r["created_ms"] < J.AGE_MS:
            c["young"] += 1
            continue
        prev = last.get(e["mint"])
        if prev is not None and k - prev < J.REFRACTORY_MS:
            c["repeat"] += 1
            continue
        last[e["mint"]] = k
        out.append(dict(e, pool=r["pool"], created_ms=r["created_ms"]))
    c["events_final"] = len(out)
    return out


# ---------------------------------------------------------------- statistics
def leg_stats(leg_lamports, days, complete_days):
    x = np.asarray(leg_lamports, float) / 1e9
    n = len(x)
    if n == 0:
        return {"n": 0}
    srt = np.sort(x)[::-1]
    per_day = collections.defaultdict(float)
    for d, v in zip(days, x):
        if d in complete_days:
            per_day[d] += v
    pos = sum(1 for v in per_day.values() if v > 0)
    return {"n": n, "mean": float(x.mean()), "ci_lo": A.boot_lo(x), "total": float(x.sum()),
            "ex_top3_total": float(srt[3:].sum()) if n > 3 else None, "days_with_trades": len(per_day), "days_positive": pos,
            "majority_days_positive": bool(per_day) and pos * 2 > len(per_day)}


def cell_report(rows, complete_days, send):
    """rows: [{day, pnl, filled, ssb, nearby}] for one (cell, stake, delay) -> both legs."""
    if not rows:
        return {"n": 0}
    flat, press, c, p = A.fail_legs([r["pnl"] for r in rows], [r["filled"] for r in rows], [r["ssb"] for r in rows], [r["nearby"] for r in rows], send=send)
    days = [r["day"] for r in rows]
    return {"n": len(rows), "flat": leg_stats(flat, days, complete_days), "press": leg_stats(press, days, complete_days),
            "press_intercept": c, "press_mean_p": float(np.mean(p[np.asarray([r["filled"] for r in rows], bool)])) if any(r["filled"] for r in rows) else None}


def gate(rep):
    """K3 statistics on one cell report at 0.25, both legs (the gate lines of CLAUDE.md)."""
    out = {}
    for leg in ("flat", "press"):
        s = rep.get(leg, {})
        out[leg] = bool(s.get("n", 0) >= 100 and s.get("days_with_trades", 0) >= 5 and s.get("majority_days_positive")
                        and (s.get("ci_lo") or -1) > 0 and (s.get("ex_top3_total") or -1) > 0)
    out["both"] = out["flat"] and out["press"]
    return out


# ---------------------------------------------------------------- FLOOR overlap (section 4): O1, O2, O3
# FLOOR's trigger is the rule in tools/arena_rule_l1.py (L1Rule.on_row, lines 70-113), NOT the lane ledger. Reused here, not re-written:
#   tools/arena_rule_l1.py:154-175 L1Rule._floor_option (24 h volume >= 1 SOL, r6 < 0.80, alive within 6 h)  <- called as is, on a PoolPrints built from the tapecopy prints
#   tools/arena_pool_table.py:50-86 PoolPrints and spot_after (the kit's post-trade spot)
#   tools/arena_rule_l1.py:33-45 AGE_LO/AGE_HI (24-200 h), Q_STAR, TP 1.5, HOLD_S 86400, LEG_MS; arena_pool_table V_LO/V_HI, FEE
# Trigger = a SELL print on a WSOL pool with V in [V_LO, V_HI], age = bt - M in [24 h, 200 h], qpost = quote_reserve - sol / (1 - FEE) <= Q_STAR, and _floor_option not None
# (on_row lines 83-107). Differences from the host, all disclosed: M is the resolver's created_ms (the host takes the `complete` row's event_ts); the mayhem exclusion and the
# 60 s cooldown are not applied (the sequential one-open-position-per-pool rule is); the history hour index uses block_time (the host uses t_recv); the host's
# 201 h seed is replaced by the 49 h this reader loads before each event (events with less history in the tapecopy get o1/o2 = None and are counted, not guessed).
# The simulated FLOOR position uses this module's simulate with the FLOOR exit (TP 1.5 x post-buy mark, 24 h cap), entry leg FEED_D slots + 1.9 s, stake 0.25.
FLOOR_ENTRY_LEG_S = L1.FEED_D * SLOT_S + L1.LAT_DECIDING
FLOOR_CELL = {"variant": "a", "type": None, "hold_s": L1.HOLD_S, "stop": None, "tp": L1.TP}
FLOOR_HIST_MS = 49 * HOUR_MS
# FLOOR rule live per time segment (ruling section 4: "the rule live at the read (v2; plus v4/CE1 if installed by then)"). v4 = tools/arena_rule_l1_v4.py: the v2 on_row with
# Q_STAR 1.0 SOL (V4.Q_STAR_LAMPORTS) and a pinned TP (1.3 for CE1; V4.TP_ALLOWED). v4 goes live 2026-12-03T15:00Z. --floor-rule selects v2, v4 or `scheduled` (v2 before
# that instant, v4 from it).
FLOOR_RULES = {"v2": {"q_star": L1.Q_STAR, "tp": L1.TP}, "v4": {"q_star": float(V4.Q_STAR_LAMPORTS), "tp": 1.3}}
assert 1.3 in V4.TP_ALLOWED
FLOOR_V4_LIVE_MS = J.parse_iso_ms("2026-12-03T15:00:00Z")


def floor_rule_at(ms, mode="scheduled"):
    if mode in FLOOR_RULES:
        return mode
    if mode != "scheduled":
        raise Refused("floor rule must be v2, v4 or scheduled")
    return "v4" if ms >= FLOOR_V4_LIVE_MS else "v2"
O_ADDITIVE_MAX = 0.30
O_FILTER_MIN = 0.50


def floor_triggers(ps, created_ms, mode="v2"):
    """-> [print index] of the prints on which the FLOOR rule live at that print (v2 or v4, floor_rule_at) would trigger, in tape order."""
    pp = PT.PoolPrints()
    out = []
    for k, x in enumerate(ps.p):
        row = {"sol_lamports": x["sol"], "token_raw": x["tok"], "quote_reserve": x["q"], "base_reserve": x["b"], "virtual_quote_reserves": x["v"],
               "side": "buy" if x["buy"] else "sell"}
        hidx = x["bt"] * 1000 // HOUR_MS
        pp.add(x["bt"], float(x["sol"]), PT.spot_after(row), hidx)
        pp.trim(hidx - (PT.HIST_HOURS - 1))
        if x["buy"] or x["v"] is None or not (PT.V_LO <= x["v"] <= PT.V_HI):
            continue
        age = x["bt"] - created_ms // 1000
        if not (L1.AGE_LO <= age <= L1.AGE_HI):
            continue
        if not (x["q"] - x["sol"] / (1 - PT.FEE) <= FLOOR_RULES[floor_rule_at(x["bt"] * 1000, mode)]["q_star"]):
            continue
        if L1.L1Rule._floor_option(pp, x["bt"], hidx) is None:
            continue
        out.append(k)
    return out


def floor_positions(ps, triggers, lo_ms, hi_ms, send, tape_end_ms, gaps, schedule, mode="v2"):
    """Simulated FLOOR positions from the given trigger print indices that lie in [lo_ms, hi_ms): [(decision_ms, exit_ms or None-if-open-at-ceiling)], one open at a time.
    The exit multiple is the TP of the rule live at the trigger."""
    pos = []
    busy_until = -1
    for k in triggers:
        t_ms = ps.bt[k] * 1000
        if t_ms < lo_ms or t_ms >= hi_ms or t_ms < busy_until:
            continue
        cell = dict(FLOOR_CELL, tp=FLOOR_RULES[floor_rule_at(t_ms, mode)]["tp"])
        t = simulate(ps, t_ms, cell, L1.STAKE_SOL, 0, send, tape_end_ms, gaps, schedule, entry_leg_s=FLOOR_ENTRY_LEG_S)
        if "skip" in t or not t.get("filled"):
            continue
        end = None if (t.get("label") or "").startswith("open_at_ceiling") else t["exit_ms"]
        pos.append((t_ms, end))
        busy_until = end if end is not None else 1 << 62
    return pos


def overlaps(positions, entry_ms, exit_ms):
    return any(a < exit_ms and (b is None or b > entry_ms) for a, b in positions)


def overlap_report(rows, complete_days, send):
    """rows: stake 0.25 / delay 0 rows of one cell with o1/o2 set (None = FLOOR history short). O1, O2 shares and O3 (the O2-false subset) per section 4."""
    ok = [r for r in rows if r.get("o2") is not None]
    out = {"n_trades": len(rows), "n_with_floor_history": len(ok), "n_history_short": len(rows) - len(ok)}
    if not ok:
        return dict(out, o1_share=None, o2_share=None, o3={"n": 0}, additive=False, floor_filter=False)
    o1 = sum(1 for r in ok if r["o1"]) / len(ok)
    o2 = sum(1 for r in ok if r["o2"]) / len(ok)
    o3 = cell_report([r for r in ok if not r["o2"]], complete_days, send)
    pos_both = bool(o3.get("n")) and all((o3[leg].get("mean") or 0) > 0 for leg in ("flat", "press"))
    return dict(out, o1_share=o1, o2_share=o2, o3=o3, additive=bool(o2 <= O_ADDITIVE_MAX and pos_both), floor_filter=bool(o2 > O_FILTER_MIN))


# ---------------------------------------------------------------- holdout completeness (section 2.4: "read once ... when the last needed hour is linked")
def required_hours(start_ms, end_ms):
    """every hour from start - 49 h (FLOOR history) up to the hour holding end + 24 h (the last exit): hour starts in [start - 49 h, end + 24 h)"""
    t = (start_ms - FLOOR_HIST_MS) // HOUR_MS * HOUR_MS
    out = []
    while t < end_ms + 24 * HOUR_MS:
        out.append(t)
        t += HOUR_MS
    return out


def missing_hours(root, start_ms, end_ms):
    """names only (scandir); nothing is opened. -> hour starts that are not linked."""
    have = set()
    for de in os.scandir(root):
        h = hour_ms_of(de.name)
        if h is not None:
            have.add(h)
    return [h for h in required_hours(start_ms, end_ms) if h not in have]


def check_holdout_complete(root, start_ms, end_ms):
    why = J.refusal(root, (root,))
    if why:
        raise Refused(why)
    miss = missing_hours(root, start_ms, end_ms)
    if miss:
        raise Refused("holdout needs every tapecopy hour in [start - 49 h, end + 24 h): %d missing (first %s); nothing was read" % (
            len(miss), J.dt.datetime.fromtimestamp(miss[0] / 1000, J.dt.timezone.utc).strftime("%Y-%m-%dT%H")))


def check_pick_in_ledger(ledger_path, sha256):
    """the PICK sha256 must be named in the HOLDOUT_LEDGER row of this rule (an operator-supplied --pick-sha256 is not trusted by itself)"""
    with open(ledger_path) as fh:
        for line in fh:
            if "JUP-ORGANIC" in line and sha256 in line:
                return True
    raise Refused("PICK sha256 is not named in a JUP-ORGANIC row of %s" % ledger_path)


# ---------------------------------------------------------------- run
def price_run(events, recs, tapecopy_root, start_ms, end_ms, gaps_decl=(), holdout=False, pick=None, send=SEND_LAMPORTS_DEFAULT, stakes=STAKES_SOL, out_dir=None, schedule=None,
              floor_rule="scheduled"):
    sch = check_schedule(schedule) if schedule else DEFAULT_SCHEDULE
    ceiling = check_window(start_ms, end_ms, holdout, pick)
    if holdout:
        check_holdout_complete(tapecopy_root, start_ms, end_ms)         # refuses before any tape hour is opened: the single read is not spent on an incomplete tapecopy
    counts = collections.Counter()
    sel = select_events(events, recs, start_ms, end_ms, counts)
    cells = {pick["cell"]: CELLS[pick["cell"]]} if holdout else CELLS
    windows = {}
    for e in sel:
        lo, hi = e["known_ms"] - FLOOR_HIST_MS, e["known_ms"] + 25 * HOUR_MS
        w = windows.get(e["pool"])
        windows[e["pool"]] = (min(lo, w[0]), max(hi, w[1])) if w else (lo, hi)
    tstats = collections.Counter()
    prints, tape_gaps, tape_end, tstats = load_prints(tapecopy_root, windows, ceiling, tstats)
    series = {p: PoolSeries(v) for p, v in prints.items()}
    tape_start = tstats.get("tape_start_ms", 0)
    cdays = set(J.complete_days(start_ms, end_ms, J.parse_gaps(gaps_decl)))
    rows = collections.defaultdict(list)            # (cell, stake, delay) -> rows
    rows_alt = collections.defaultdict(list)        # cell -> report-only rows at SEND_REPORT_ONLY (0.25, primary entry)
    open_until = collections.defaultdict(dict)      # cell -> pool -> real exit instant (ms) of the last filled position
    trades_out = []
    for e in sel:
        ps = series.get(e["pool"])
        if ps is None or ps.n == 0:
            counts["no_prior_print"] += 1
            continue
        var, why = classify_variant(ps, e["known_ms"])
        if var is None:
            counts[why] += 1
            continue
        counts["variant_" + var] += 1
        hist_ok = e["known_ms"] - FLOOR_HIST_MS >= tape_start
        fp, o1 = [], None
        if hist_ok:
            lo, hi = e["known_ms"] - 24 * HOUR_MS, e["known_ms"] + 24 * HOUR_MS + 1
            trig = floor_triggers(ps, e["created_ms"], floor_rule)
            tin = [k for k in trig if lo <= ps.bt[k] * 1000 < hi]
            o1 = bool(tin)                                               # O1 is TRIGGERS in the window, not filled positions
            fp = floor_positions(ps, trig, lo, hi, send, tape_end, tape_gaps, sch, floor_rule)
        else:
            counts["floor_history_short"] += 1
        decision_ms = (-(-e["known_ms"] // 1000)) * 1000 + 5000
        for cid, cell in cells.items():
            if cell["variant"] != var or cell["type"] != e["type"]:
                continue
            prev_exit = open_until[cid].get(e["pool"])
            if prev_exit is not None and decision_ms < prev_exit:
                counts["same_pool_open"] += 1                            # section 1.2: refused for every stake and delay leg of this cell, never priced
                continue
            for delay in SENS_DELAYS_S:
                for stake in stakes:
                    t = simulate(ps, e["known_ms"], cell, stake, delay, send, tape_end, tape_gaps, sch)
                    if "skip" in t:
                        counts["%s_%s" % (t["skip"], "d%d" % delay) if delay else t["skip"]] += 1
                        continue
                    t.update(day=J.day_of(e["known_ms"]), mint=e["mint"], type=e["type"], cell=cid, stake=stake, delay=delay,
                             o1=o1, o2=(overlaps(fp, t["entry_bt"] * 1000, t["exit_ms"]) if hist_ok else None))
                    rows[(cid, stake, delay)].append(t)
                    if delay == 0 and stake == stakes[0]:
                        if t["exit"] != "guarded":
                            open_until[cid][e["pool"]] = t["exit_ms"]
                        if not holdout:
                            alt = simulate(ps, e["known_ms"], cell, stake, 0, SEND_REPORT_ONLY, tape_end, tape_gaps, sch)
                            if "skip" not in alt:
                                rows_alt[cid].append(dict(alt, day=t["day"]))
                    trades_out.append(t)
    report = {"mode": "holdout" if holdout else "design", "label": "single holdout read of the picked cell" if holdout else "IN-SAMPLE design, not gate evidence",
              "window": [J.day_of(start_ms), J.day_of(end_ms)], "complete_days": sorted(cdays), "send_lamports": send, "fee_schedule_sha256": schedule_sha256(sch),
              "fee_schedule_segments": [g["name"] for g in sch], "floor_rule": floor_rule, "n_rows_priced": len(trades_out),
              "event_counts": dict(counts), "tape_stats": dict(tstats), "cells": {}}
    if holdout:
        report["pick_sha256"] = pick["_sha256"]
    for cid in cells:
        rep = {}
        for stake in stakes:
            for delay in SENS_DELAYS_S:
                rr = rows.get((cid, stake, delay), [])
                rep["stake%.2f_d%d" % (stake, delay)] = cell_report(rr, cdays, send)
                if stake == DECIDING_STAKE and delay == 0:
                    rep["floor_overlap"] = overlap_report(rr, cdays, send)
        if rows_alt.get(cid) is not None:
            rep["report_only_send%d_stake0.25_d0" % SEND_REPORT_ONLY] = cell_report(rows_alt[cid], cdays, SEND_REPORT_ONLY)   # never used for the PICK
        segs = collections.Counter(r["fee_seg_in"] for r in rows.get((cid, DECIDING_STAKE, 0), []))
        rep["fee_segment_of_entry"] = dict(segs)
        report["cells"][cid] = rep
    if not holdout:
        for leg in ("flat", "press"):
            ms = [r.get("stake%.2f_d0" % DECIDING_STAKE, {}).get(leg, {}).get("mean") for r in report["cells"].values()]
            ms = [m for m in ms if m is not None]
            report["median_cell_mean_%s" % leg] = statistics.median(ms) if ms else None
    else:
        c = report["cells"][pick["cell"]]
        report["gate_at_0.25"] = gate(c["stake%.2f_d0" % DECIDING_STAKE])
        report["gate_at_0.75"] = gate(c["stake0.75_d0"]) if "stake0.75_d0" in c else None      # not deciding; section 3.1 needs it for any 0.75 registration
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)
        with open(os.path.join(out_dir, "trades.jsonl"), "w") as fh:
            for t in trades_out:
                fh.write(json.dumps(t, sort_keys=True, separators=(",", ":")) + "\n")
        with open(os.path.join(out_dir, "report.json"), "w") as fh:
            json.dump(report, fh, indent=1, sort_keys=True)
    return report


def count_holdout_events(events, recs, tapecopy_root, start_ms, end_ms, pick):
    """Section 2.4 outcome-blind extension count: the PICKED cell's events per UTC day, nothing else. Needs the PICK lock. Never calls simulate or round_trip; the only tape
    reads are prints up to each event's known_at (the variant test is a reserve state before known_at, not an outcome) and no hour at or after `end`. Counts EVENTS, not
    trades: whether an entry would fill is a price question and is not asked."""
    check_window(start_ms, end_ms, True, pick)
    cell = CELLS[pick["cell"]]
    counts = collections.Counter()
    sel = select_events(events, recs, start_ms, end_ms, counts)
    windows = {}
    for e in sel:
        lo, hi = e["known_ms"] - FLOOR_HIST_MS, e["known_ms"]
        w = windows.get(e["pool"])
        windows[e["pool"]] = (min(lo, w[0]), max(hi, w[1])) if w else (lo, hi)
    prints, _, _, tstats = load_prints(tapecopy_root, windows, end_ms)
    series = {p: PoolSeries(v) for p, v in prints.items()}
    per_day = collections.Counter()
    for e in sel:
        ps = series.get(e["pool"])
        if ps is None or ps.n == 0:
            counts["no_prior_print"] += 1
            continue
        var, why = classify_variant(ps, e["known_ms"])
        if var is None:
            counts[why] += 1
        elif var == cell["variant"] and e["type"] == cell["type"]:
            per_day[J.day_of(e["known_ms"])] += 1
    total = sum(per_day.values())
    verdict = "ENOUGH" if total >= 100 else ("NOT_DECIDABLE_AT_CAP" if end_ms >= HOLDOUT_CAP_MS else "EXTEND_BY_WHOLE_UTC_DAYS")
    return {"cell": pick["cell"], "pick_sha256": pick["_sha256"], "window": [J.day_of(start_ms), J.day_of(end_ms)], "events_per_day": dict(sorted(per_day.items())),
            "events_total": total, "verdict": verdict, "counts_note": "events, not trades; no price read", "event_counts": dict(counts)}


# ---------------------------------------------------------------- pick rule (section 3.4)
def pick_cell(report):
    """Eligible: in-sample n >= 30 at 0.25. Score: min over the two legs of the bootstrap 5th percentile of mean SOL/trade at 0.25 (1,000 draws, seed 1).
    Highest score; ties to the larger n, then cell id. Returns the PICK record or None (K2: no eligible cell)."""
    if report.get("mode") != "design":
        raise Refused("pick rule runs on a design report only")
    best = None
    elig = []
    for cid, rep in sorted(report["cells"].items()):
        r = rep["stake%.2f_d0" % DECIDING_STAKE]
        if r.get("n", 0) < MIN_ELIGIBLE_N:
            continue
        sc = min(r["flat"]["ci_lo"], r["press"]["ci_lo"])
        elig.append({"cell": cid, "n": r["n"], "score": sc})
        key = (sc, r["n"])
        if best is None or key > best[0]:
            best = (key, cid)
    if best is None:
        return None
    return {"schema": PICK_SCHEMA, "cell": best[1], "score": best[0][0], "n": best[0][1], "eligible": elig, "rule": "max min-leg bootstrap p5 at 0.25, n>=30, ties larger n"}


def k2_check(report, cid):
    """Section 5 K2 on a design report and the picked cell. Kill if every cell has press mean <= 0 at 0.25, or the picked cell fails, under BOTH legs at 0.25: mean > 0,
    ex-top-3 > 0, a majority of complete in-sample days positive, mean > 0 on the +60 s leg, and O3 > 0 (the O2-false subset's mean, both legs).
    (No eligible cell is handled by pick_cell returning None.)"""
    reasons = []
    key = "stake%.2f_d0" % DECIDING_STAKE
    means = [c[key].get("press", {}).get("mean") for c in report["cells"].values() if c[key].get("n")]
    if not any(m is not None and m > 0 for m in means):
        reasons.append("every cell has press mean <= 0 at 0.25")
    c = report["cells"][cid]
    d0, d60 = c[key], c.get("stake%.2f_d60" % DECIDING_STAKE, {})
    ov = c.get("floor_overlap") or {}
    o3 = ov.get("o3") or {}
    for leg in ("flat", "press"):
        s = d0.get(leg, {})
        if not (s.get("mean") is not None and s["mean"] > 0):
            reasons.append("%s mean <= 0" % leg)
        if not ((s.get("ex_top3_total") or 0) > 0):
            reasons.append("%s ex-top-3 <= 0" % leg)
        if not s.get("majority_days_positive"):
            reasons.append("%s majority of complete days not positive" % leg)
        if not ((d60.get(leg, {}).get("mean") or 0) > 0):
            reasons.append("%s +60 s leg mean <= 0" % leg)
        if not ((o3.get(leg, {}).get("mean") or 0) > 0):
            reasons.append("%s O3 (non-overlap) mean <= 0" % leg)
    return {"kill": bool(reasons), "reasons": reasons, "o2_share": ov.get("o2_share"), "additive": ov.get("additive"), "floor_filter": ov.get("floor_filter")}


def write_pick(report_path, out_path, out_root=OUT_ROOT):
    why = J.refusal(out_path, (out_root,))
    if why:
        raise Refused(why)
    with open(report_path) as fh:
        rep = json.load(fh)
    rec = pick_cell(rep)
    if rec is None:
        return None, None
    rec["design_report_sha256"] = pick_digest(report_path)
    rec["k2"] = k2_check(rep, rec["cell"])
    with open(out_path, "w") as fh:
        json.dump(rec, fh, indent=1, sort_keys=True)
    return rec, pick_digest(out_path)


# ---------------------------------------------------------------- CLI
def _read_events(run_dir):
    with open(os.path.join(run_dir, "events.jsonl")) as fh:
        return [json.loads(x) for x in fh if x.strip()]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("price")
    p.add_argument("--run-dir", required=True, help="resolver out dir (events.jsonl + mints/), under the scratch out area")
    p.add_argument("--tapecopy", default=TAPECOPY_ROOT)
    p.add_argument("--out-dir", required=True)
    p.add_argument("--d0", required=True, help="ISO UTC start of the event window")
    p.add_argument("--end", required=True, help="ISO UTC end (exclusive) of the event window")
    p.add_argument("--gap", action="append", default=[], help="declared recorder gap START/END")
    p.add_argument("--send-lamports", type=int, default=SEND_LAMPORTS_DEFAULT)
    p.add_argument("--fee-schedule", help="JSON fee schedule (segments with from_ms, extra_bps, tiers); default = the lab tier table in every segment")
    p.add_argument("--fee-schedule-sha256", help="required with --fee-schedule: sha256 of the file bytes (pinned in the PIN)")
    p.add_argument("--floor-rule", default="scheduled", choices=("v2", "v4", "scheduled"), help="FLOOR rule for O1-O3; scheduled = v2 before 2026-12-03T15:00Z, v4 (CE1) from it")
    p.add_argument("--ledger", default=str(ROOT / "docs" / "HOLDOUT_LEDGER.md"), help="HOLDOUT_LEDGER file whose JUP-ORGANIC row must name the PICK sha256 (holdout)")
    p.add_argument("--holdout", action="store_true")
    p.add_argument("--pick")
    p.add_argument("--pick-sha256")
    c = sub.add_parser("count", help="outcome-blind holdout extension count (section 2.4): the picked cell's events per day, no pricing")
    c.add_argument("--run-dir", required=True)
    c.add_argument("--tapecopy", default=TAPECOPY_ROOT)
    c.add_argument("--d0", required=True)
    c.add_argument("--end", required=True)
    c.add_argument("--pick", required=True)
    c.add_argument("--pick-sha256", required=True)
    c.add_argument("--ledger", default=str(ROOT / "docs" / "HOLDOUT_LEDGER.md"))
    k = sub.add_parser("pick")
    k.add_argument("--report", required=True)
    k.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    try:
        if a.cmd == "pick":
            for path in (a.report, a.out):
                why = J.refusal(path, (OUT_ROOT,))
                if why:
                    raise Refused(why)
            rec, sha = write_pick(a.report, a.out)
            print("PICK none (K2: no eligible cell)" if rec is None else "PICK cell=%s n=%d score=%r sha256=%s" % (rec["cell"], rec["n"], rec["score"], sha))
            return 0
        for path, roots in ((a.run_dir, (OUT_ROOT,)), (a.tapecopy, (TAPECOPY_ROOT,))):
            why = J.refusal(path, roots)
            if why:
                raise Refused(why)
        if a.cmd == "count":
            pick = load_pick(a.pick, a.pick_sha256)
            check_pick_in_ledger(a.ledger, a.pick_sha256)
            res = count_holdout_events(_read_events(a.run_dir), J.read_resolutions(a.run_dir), a.tapecopy, J.parse_iso_ms(a.d0), J.parse_iso_ms(a.end), pick)
            print(json.dumps(res, sort_keys=True))
            return 0
        why = J.out_ok(a.out_dir)
        if why:
            raise Refused(why)
        pick = load_pick(a.pick, a.pick_sha256) if a.holdout else None
        if a.holdout:
            check_pick_in_ledger(a.ledger, a.pick_sha256)
        if a.fee_schedule_sha256 and not a.fee_schedule:
            raise Refused("--fee-schedule-sha256 without --fee-schedule")
        if not a.holdout and (a.pick or a.pick_sha256):
            raise Refused("--pick is only for --holdout")
        rep = price_run(_read_events(a.run_dir), J.read_resolutions(a.run_dir), a.tapecopy, J.parse_iso_ms(a.d0), J.parse_iso_ms(a.end), a.gap,
                        a.holdout, pick, a.send_lamports, out_dir=a.out_dir, schedule=(load_schedule(a.fee_schedule, a.fee_schedule_sha256) if a.fee_schedule else None), floor_rule=a.floor_rule)
    except Refused as ex:
        raise SystemExit("REFUSED: %s" % ex)
    print("mode=%s label=%s events=%s" % (rep["mode"], rep["label"], json.dumps(rep["event_counts"], sort_keys=True)))
    for cid, cr in rep["cells"].items():
        d = cr["stake%.2f_d0" % DECIDING_STAKE]
        print("%s n=%s flat_mean=%s press_mean=%s" % (cid, d.get("n"), d.get("flat", {}).get("mean"), d.get("press", {}).get("mean")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
