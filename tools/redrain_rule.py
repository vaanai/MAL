"""redrain_rule: N2 RE-DRAIN as an arena_screen kit rule, COUNT-ONLY use (QP-RULING-1202-redrain-stakepace, Part 1). PAPER, in-sample exploration, no price, no outcome field.

Source: /data/mal/hunt-1008/push-1016/hunt24/l4-audit/l1_rule.py (the kit port of FLOOR's trigger), with the ruling's one change: the r6 branch.
  FLOOR     : r6 = post-trade spot / post-trade spot of the last print at or before 6 h back  <  0.80
  RE-DRAIN  : r6 >= 0.80  AND  max over the last 24 h of table prints of post-trade spot / floor spot >= 1.5, floor spot = V^2/k,
              spot / floor = ((q_post + V) / V)^2, so the test is (q_post + V) / V >= sqrt(1.5) = 1.2247 on some print in the window.
Every other test is FLOOR's: WSOL quote (the kit loads WSOL rows only); V in [17.5e9, 17.7e9]; age 24-200 h from M; real vault after the print <= Q_STAR; previous print
within 6 h; a 6 h-back print exists; 24 h volume >= 1 SOL; one open position per pool, cooldown 60 s. Base v4: Q_STAR 1.0 SOL, TP 1.3; base v2: Q_STAR 0.5 SOL, TP 1.5.

Cells (one pass, count-only): redrain_v4, redrain_v2 (the two declared cells) and floor_v4, floor_v2 (FLOOR's own triggers from the same module, for the overlap counts).
Edge rule: history and M come only from rows of the same block (the kit hands one block's hours); no cross-block lookback. M: `complete` row of the block's own aux table for
explore-0814 and the fast-pool block, first-print proxy (first print >= block start + 3 h, unseen before) for the other two (as l1_rule.py did for oracle-live).
A trigger whose 24 h window starts before the block's first hour is dropped and counted (lost_24h_history).
TAKE-PROFIT REFERENCE (QP-RULING-1202-redrain-price-pin item 1; DECLARE s1 "TP on the post-buy mark"): the kit's `_price_exit` takes tp x the price of the last print BEFORE the decision slot.
This module patches `tools.arena_screen._price_exit` at import, for the four cells of this module ONLY (matched on `spec.cell`; every other spec goes to the unpatched kit function), with
the hunt24 tpfix logic (l1_rule_tpfix.py, RECONCILE.md s4) plus CE2's landing guard (ce2/l1_rule_v4_tpfix.py f890ec20): TP fires when the post-trade spot with our position kept is >= TP x
the POST-BUY MARK (the 0.25 SOL entry state at the landing print; the 0.75 and 1.0 SOL legs share this exit slot). When the landing print is not in the data yet (streaming) there is no
price exit for now (time cap, code 0) and the kit asks again with more rows. Count-only runs never call `_price_exit`, so their output is unchanged.
Structure counters are written to `counts_path` (JSON) after every hour: raw trigger prints per block and UTC day per cell, the disjointness count, the FLOOR-with-spike count.
"""
import collections
import json
import math
import sys

import numpy as np

import tools.arena_screen as S
from tools import arena_stack as F
from tools.arena_screen import Cell, ExitSpec

FEE = 0.0125
AGE_LO, AGE_HI = 24 * 3600, 200 * 3600
ALIVE_S = 6 * 3600
V_LO, V_HI = 17_500_000_000, 17_700_000_000
R6_MAX = 0.80
SPIKE_MIN = 1.5  # fixed by the ruling, not tuned
QV_MIN = math.sqrt(SPIKE_MIN)  # 1.2247...
Q4, Q2 = 1.0e9, 0.5e9
AUX_BLOCKS = {"explore-0814": "explore", "fast-pool-2026-09-18T23_2026-09-22T00": "fastpool"}


class DisjointnessError(RuntimeError):
    """The independent FLOOR check disagrees with this module: the run stops (ruling R4, 'a non-zero count means the flag is wrong, and the run stops')."""


def independent_floor_option(bt, q, b, sol, tok, v, ib, j):
    """FLOOR's own option test, recomputed from the raw per-print reserves in scalar Python, NOT from the arrays or the r6 this module branches on.
    Source: /data/mal/hunt-1008/push-1016/hunt24/l4-audit/l1_rule.py lines 133-143 (the kit port of FLOOR): a previous print within 6 h, volume over the last 24 h incl. this print
    >= 1 SOL, and post-trade spot / post-trade spot of the last print at or before 6 h back < 0.80. Post-trade state per print: buy q + sol(1-FEE), b - tok; sell q - sol/(1-FEE), b + tok.
    Returns True when FLOOR's option fires on print j. Prints are ordered; j is the current (last) print."""
    if j <= 0 or bt[j - 1] < bt[j] - ALIVE_S:
        return False
    vol = 0.0
    for i in range(j + 1):
        if bt[i] >= bt[j] - 86400:
            vol += float(sol[i])
    if vol / 1e9 < 1.0:
        return False

    def post_spot(i):
        qq = q[i] + sol[i] * (1 - FEE) if ib[i] else q[i] - sol[i] / (1 - FEE)
        bb = b[i] - tok[i] if ib[i] else b[i] + tok[i]
        return (qq + v[i]) / bb

    j6 = -1
    for i in range(j + 1):
        if bt[i] <= bt[j] - ALIVE_S:
            j6 = i
    if j6 < 0:
        return False
    s6 = post_spot(j6)
    if s6 == 0:
        return False
    return bool(post_spot(j) / s6 < 0.80)


class RedrainCounts:
    name = "redrain_counts"

    def __init__(self, aux_dir, counts_path):
        self.aux_dir, self.counts_path = aux_dir, counts_path
        self._blk = None
        self.proxy, self.mig, self.have, self.may = True, {}, set(), set()
        self.specs = {"redrain_v4": ExitSpec(86400.0, tp=1.3, cell="redrain_v4"), "redrain_v2": ExitSpec(86400.0, tp=1.5, cell="redrain_v2"),
                      "floor_v4": ExitSpec(86400.0, tp=1.3, cell="floor_v4"), "floor_v2": ExitSpec(86400.0, tp=1.5, cell="floor_v2")}
        self.ct = collections.defaultdict(lambda: collections.defaultdict(lambda: collections.Counter()))  # block -> key -> day -> n (key = counter name)
        self.misc = collections.defaultdict(collections.Counter)
        self.floor_t, self.lock = {}, {}

    def cells(self):
        return [Cell(n, cooldown_s=60.0, event_triggered=True) for n in self.specs]

    def _select(self, block):
        if block == self._blk:
            return
        self._blk = block
        key = AUX_BLOCKS.get(str(block))
        self.proxy = key is None
        self.mig, self.have, self.may = {}, set(), set()
        if key:
            d = json.load(open(f"{self.aux_dir}/aux_{key}.json"))
            self.mig, self.have, self.may = d["mig"], set(d["have"]), set(d["mayhem"])

    def _dump(self):
        out = {"counters": {b: {k: dict(v) for k, v in kk.items()} for b, kk in self.ct.items()}, "misc": {b: dict(c) for b, c in self.misc.items()}}
        with open(self.counts_path, "w") as f:
            json.dump(out, f, sort_keys=True)

    def _features(self, blk, cell, cap_tag, qs, pool, bt, qp, qv, slots, spot, j, j24):
        """Outcome-blind structure of one RE-DRAIN trigger print (reserve levels and instants only; no price after the decision, no exit, no P&L). Counted at print level (`prints`)
        and on the time-only position-lock approximation (`att`: bt-based, lock = 86400 s hold + 60 s cooldown, so not exactly the kit's slot-based attempts)."""
        M = self.misc[blk]
        keys = ["prints"]
        lk = (blk, cell, pool)
        if bt[j] >= self.lock.get(lk, -1):
            self.lock[lk] = int(bt[j]) + 86400 + 60
            keys.append("att")
        w = slice(j24, j + 1)
        qvw, btw = qv[w], bt[w]
        # O1: a FLOOR trigger print of the same cap on this pool in [t - 24 h, t)
        ft = self.floor_t.get((blk, cap_tag, pool), [])
        o1 = any(bt[j] - 86400 <= t < bt[j] for t in ft)
        # first r6 < 0.80 print in the window (any print; r6 vs the last print at or before 6 h back; both inside the window history)
        k_drain = None
        for k in range(j24, j + 1):
            k6 = int(np.searchsorted(bt[: k + 1], bt[k] - ALIVE_S, "right")) - 1
            if k6 >= 0 and spot[k6] != 0 and spot[k] / spot[k6] < R6_MAX:
                k_drain = k
                break
        kmax = j24 + int(np.argmax(qvw))  # first index of the window maximum
        c_ii = k_drain is not None and kmax < k_drain  # (ii) window maximum occurs before the first r6 < 0.80 print
        # (iii) a >= 1.2247 print AFTER an earlier window print at <= Q_STAR (floor, then revival)
        low = np.flatnonzero(qp[w] <= qs)
        c_iii = bool(len(low)) and bool(np.any(qvw[int(low[0]) + 1:] >= QV_MIN))
        # information only (reviewer): a spike print whose spike is still >= 1.2247 on the next print of the pool in a LATER slot (held past its own slot)
        hi = qvw >= QV_MIN
        persist = bool(np.any(hi[:-1] & hi[1:] & (slots[w][1:] > slots[w][:-1])))
        for kk in keys:
            M[f"{cell}.{kk}"] += 1
            if o1: M[f"{cell}.{kk}.O1_floor_trigger_prev24h"] += 1
            if c_ii: M[f"{cell}.{kk}.ii_peak_before_first_drain_print"] += 1
            if k_drain is None: M[f"{cell}.{kk}.no_r6_lt_080_print_in_window"] += 1
            if c_iii: M[f"{cell}.{kk}.iii_spike_after_print_at_or_below_qstar"] += 1
            if persist: M[f"{cell}.{kk}.persistent_spike_held_past_own_slot"] += 1

    def triggers(self, hour, state):
        self._select(state.block)
        blk = str(state.block)
        sc = state.scratch
        hist = sc.setdefault("hist", collections.deque(maxlen=26))
        first = sc.setdefault("first", {})
        uni = sc.setdefault("uni", {})
        canon = sc.setdefault("canon", {})
        if "t0" not in sc:
            sc["t0"] = hour.T
        n = hour.n
        hist.append(hour)
        if n == 0:
            return []
        npools = len(hour.pools)
        cnt = np.diff(hour.ptr)
        pid = np.repeat(np.arange(npools), cnt)
        newp = [i for i in range(npools) if str(hour.pools[i]) not in first]
        newp.sort(key=lambda i: int(hour.sl[hour.ptr[i]]))
        for i in newp:
            pool = str(hour.pools[i])
            r0 = int(hour.ptr[i])
            bt0 = int(hour.bt[r0])
            first[pool] = bt0
            mint = str(hour.mints[i])
            v0 = hour.v[r0]
            ok = bool(V_LO <= v0 <= V_HI)
            M = None
            if ok:
                if self.proxy:
                    ok = bt0 >= sc["t0"] + 3 * 3600 and pool not in state.first_seen
                    M = bt0
                else:
                    M = self.mig.get(mint)
                    ok = M is not None and mint in self.have and mint not in self.may and (M - 5 <= bt0 <= M + 600)
            if ok:
                if mint in canon and canon[mint] != pool:
                    ok = False
                else:
                    canon[mint] = pool
            uni[pool] = M if ok else None
        Mp = np.array([uni.get(str(p)) if uni.get(str(p)) is not None else np.nan for p in hour.pools], dtype=np.float64)
        Mrow = Mp[pid]
        age = hour.bt - Mrow
        isb = hour.isbuy.astype(bool)
        qpost = np.where(isb, hour.q + hour.sol * (1 - FEE), hour.q - hour.sol / (1 - FEE))
        cand = (~isb) & np.isfinite(Mrow) & (age >= AGE_LO) & (age <= AGE_HI) & (qpost <= Q4) & (hour.v >= V_LO) & (hour.v <= V_HI)
        ci = np.flatnonzero(cand)
        out = []
        if len(ci) == 0:
            self._dump()
            return out
        for p in np.unique(pid[ci]):
            pool = str(hour.pools[p])
            parts = []
            for h in hist:
                k = h.pool_index().get(pool)
                if k is None:
                    continue
                parts.append((h, h.rows(k)))
            bt = np.concatenate([h.bt[s] for h, s in parts]).astype(np.int64)
            sol = np.concatenate([h.sol[s] for h, s in parts]).astype(np.float64)
            tok = np.concatenate([h.tok[s] for h, s in parts]).astype(np.float64)
            q = np.concatenate([h.q[s] for h, s in parts]).astype(np.float64)
            b = np.concatenate([h.b[s] for h, s in parts]).astype(np.float64)
            v = np.concatenate([h.v[s] for h, s in parts]).astype(np.float64)
            ib = np.concatenate([h.isbuy[s] for h, s in parts]).astype(bool)
            slots = np.concatenate([h.sl[s] for h, s in parts]).astype(np.int64)
            qp = np.where(ib, q + sol * (1 - FEE), q - sol / (1 - FEE))
            bp = np.where(ib, b - tok, b + tok)
            spot = (qp + v) / bp
            qv = (qp + v) / v  # (q_post + V) / V per print; spot / floor = qv ** 2
            off = sum(len(h.bt[s]) for h, s in parts[:-1])
            rows = np.flatnonzero(cand & (pid == p))
            csol = np.concatenate([[0.0], np.cumsum(sol)])
            for r in rows:
                j = off + (r - int(hour.ptr[p]))
                if j <= 0 or bt[j - 1] < bt[j] - ALIVE_S:
                    continue
                j24 = int(np.searchsorted(bt, bt[j] - 86400, "left"))
                if (csol[j + 1] - csol[j24]) / 1e9 < 1.0:
                    continue
                j6 = int(np.searchsorted(bt[: j + 1], bt[j] - ALIVE_S, "right")) - 1
                if j6 < 0:
                    continue
                day = int(bt[j] // 86400)
                if bt[j] - 86400 < sc["t0"]:
                    self.misc[blk]["lost_24h_history"] += 1
                    continue
                r6 = spot[j] / spot[j6] if spot[j6] != 0 else float("nan")
                fl = bool(r6 < R6_MAX)  # FLOOR's R6 test (this module's own r6)
                spike = bool(np.max(qv[j24: j + 1]) >= QV_MIN)
                rd = bool(r6 >= R6_MAX) and spike  # RE-DRAIN's R6 branch
                self.misc[blk]["common_pass"] += 1
                # INDEPENDENT FLOOR check (scalar recomputation from raw reserves, hunt24 l1_rule.py:133-143): any disagreement or overlap stops the run
                fl_ind = independent_floor_option(bt, q, b, sol, tok, v, ib, j)
                if fl_ind != fl:
                    raise DisjointnessError(f"independent FLOOR check disagrees with the module r6 branch: pool {pool} bt {int(bt[j])} slot {int(slots[j])} module_floor={fl} independent_floor={fl_ind}")
                if fl_ind and rd:
                    self.misc[blk]["PASS_BOTH_FLOOR_R6_AND_REDRAIN"] += 1
                    raise DisjointnessError(f"overlap: pool {pool} bt {int(bt[j])} slot {int(slots[j])} passes FLOOR R6 (independent) and RE-DRAIN")
                self.misc[blk]["independent_floor_checked"] += 1
                if fl and spike:
                    self.misc[blk]["floor_trigger_with_24h_spike_info"] += 1
                if not (fl or rd):
                    continue
                for cell, ok_, qs in (("floor_v4", fl, Q4), ("floor_v2", fl, Q2), ("redrain_v4", rd, Q4), ("redrain_v2", rd, Q2)):
                    if not (ok_ and qpost[r] <= qs):
                        continue
                    self.ct[blk][cell][day] += 1
                    out.append((pool, int(hour.sl[r]), self.specs[cell]))
                    cap_tag = "v4" if qs == Q4 else "v2"
                    if cell.startswith("floor"):
                        self.floor_t.setdefault((blk, cap_tag, pool), []).append(int(bt[j]))
                        continue
                    self._features(blk, cell, cap_tag, qs, pool, bt, qp, qv, slots, spot, j, j24)
        self._dump()
        return out


# ------------------------------------------------------------------------------------------------------------------------------ post-buy-mark take-profit
CELLS = ("redrain_v4", "redrain_v2", "floor_v4", "floor_v2")
MARK_STAKE = 0.25e9  # lamports: the deciding stake's entry state defines the mark at every stake
MARK_LAT = 1.9  # s: the deciding entry latency


def _kit_price_exit():
    """The unpatched kit resolver, also after a reload of this module."""
    cur = S._price_exit
    return getattr(cur, "_redrain_orig", cur)


def _price_exit_mark(a, pp, sd, spec, rate, sps, orig=None):
    if getattr(spec, "cell", None) not in CELLS or getattr(spec, "tp", None) is None:
        return orig(a, pp, sd, spec, rate, sps)
    sl = a["sl"]
    floor_slot, xs, clamped = S._exit_clock(spec, sd, rate, sps)
    j0, j1 = int(np.searchsorted(sl, floor_slot, "left")), int(np.searchsorted(sl, xs, "right"))
    if j1 <= j0:
        return xs, 0, clamped
    ib, so, tk, q, b, v = a["ib"], a["so"], a["tk"], a["q"], a["b"], a["v"]
    qL = q[-1] + so[-1] * (1 - F.FINAL_FEE) if ib[-1] else q[-1] - so[-1] / (1 - F.FINAL_FEE)
    bL = b[-1] - tk[-1] if ib[-1] else b[-1] + tk[-1]
    QX = np.append(q, qL) + np.append(v, v[-1])
    BX = np.append(b, bL)
    k = int(F.k_slots_vec(MARK_LAT, np.array([sps]), "ceil")[0])
    je = int(np.searchsorted(sl, sd + S.D + k + 1, "left"))
    if je >= len(sl):  # landing guard: the landing print has not arrived (streaming); no price exit yet
        return xs, 0, clamped
    Qe, Be = float(QX[je]), float(BX[je])
    net = MARK_STAKE * (1 - float(F.fee_ppm(Qe, Be)) / 1e6)
    tok = Be * net / (Qe + net)
    if not (np.isfinite(tok) and tok > 0 and tok < Be):
        return orig(a, pp, sd, spec, rate, sps)
    mark = (Qe + net) / (Be - tok)
    qp = np.where(ib, q + so * 0.99, q - so * 1.01) + v
    bp = np.where(ib, b - tk, b + tk)
    bp = np.where(bp > 0, bp, b)
    seg = ((qp + net) / np.maximum(bp - tok, 1.0))[j0:j1]
    m = np.flatnonzero(seg >= spec.tp * mark)
    if m.size:
        return int(sl[j0 + int(m[0])]), 1, clamped
    return xs, 0, clamped


def install():
    """Patch the kit's `_price_exit` (idempotent). `python -m tools.arena_screen` runs the kit as __main__, a second module object: patch it too."""
    orig = _kit_price_exit()  # resolved once, here: the unpatched kit function is bound into the patch, never looked up at call time

    def patched(a, pp, sd, spec, rate, sps):
        return _price_exit_mark(a, pp, sd, spec, rate, sps, orig)

    patched._redrain_orig = orig
    S._price_exit = patched
    m = sys.modules.get("__main__")
    if m is not None and hasattr(m, "_price_exit") and hasattr(m, "resolve_exit"):
        m._price_exit = patched


install()


def make_rule(aux_dir, counts_path):
    return RedrainCounts(aux_dir, counts_path)
