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
Structure counters are written to `counts_path` (JSON) after every hour: raw trigger prints per block and UTC day per cell, the disjointness count, the FLOOR-with-spike count.
"""
import collections
import json
import math

import numpy as np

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
                fl = bool(r6 < R6_MAX)  # FLOOR's R6 test
                spike = bool(np.max(qv[j24: j + 1]) >= QV_MIN)
                rd = bool(r6 >= R6_MAX) and spike  # RE-DRAIN's R6 branch
                self.misc[blk]["common_pass"] += 1
                if fl and rd:
                    self.misc[blk]["PASS_BOTH_FLOOR_R6_AND_REDRAIN"] += 1
                if fl and spike:
                    self.misc[blk]["floor_trigger_with_24h_spike_info"] += 1
                if not (fl or rd):
                    continue
                for cell, ok_, qs in (("floor_v4", fl, Q4), ("floor_v2", fl, Q2), ("redrain_v4", rd, Q4), ("redrain_v2", rd, Q2)):
                    if ok_ and qpost[r] <= qs:
                        self.ct[blk][cell][day] += 1
                        out.append((pool, int(hour.sl[r]), self.specs[cell]))
        self._dump()
        return out


def make_rule(aux_dir, counts_path):
    return RedrainCounts(aux_dir, counts_path)
