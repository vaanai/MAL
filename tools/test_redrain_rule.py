"""Unit tests for tools/redrain_rule.py (count-only RE-DRAIN kit rule). Synthetic prints only; no tape, no price. Nothing here says RE-DRAIN or FLOOR makes money.

Fixture: one pool, one fake kit hour carrying a whole print sequence. Each print is given by its POST-trade quote vault; the helper derives the PRE-trade reserves the tape
carries (PumpSwap tape reserves are pre-trade; the rule re-derives post-trade with the 1.25% fee: sell q - sol/(1-FEE), buy q + sol(1-FEE)). The base reserve is a constant
BPOST after every print, so spot = (q_post + V) / BPOST and r6 is a ratio of (q_post + V).
"""
from __future__ import annotations

from types import SimpleNamespace

import numpy as np
import pytest

from tools import redrain_rule as R

H = 3600
V0 = 17_580_000_000
BPOST = 1e15
TOK = 1e12
FEE = R.FEE
POOL, MINT = "POOLx", "MINTx"


class FakeHour:
    def __init__(self, prints, T=0):
        """prints: list of dicts t (s), side 'buy'|'sell', qpost, sol, v (optional), slot (optional)."""
        n = len(prints)
        self.n, self.T = n, T
        self.pools, self.mints = np.array([POOL]), np.array([MINT])
        self.ptr = np.array([0, n])
        self.bt = np.array([p["t"] for p in prints], dtype=np.int64)
        self.isbuy = np.array([1 if p["side"] == "buy" else 0 for p in prints])
        self.sol = np.array([float(p["sol"]) for p in prints])
        self.tok = np.full(n, TOK)
        self.v = np.array([float(p.get("v", V0)) for p in prints])
        self.sl = np.array([p.get("slot", 1000 + i) for i, p in enumerate(prints)], dtype=np.int64)
        q, b = [], []
        for p in prints:
            if p["side"] == "buy":
                q.append(p["qpost"] - p["sol"] * (1 - FEE))
                b.append(BPOST + TOK)
            else:
                q.append(p["qpost"] + p["sol"] / (1 - FEE))
                b.append(BPOST - TOK)
        self.q, self.b = np.array(q, dtype=float), np.array(b, dtype=float)

    def pool_index(self):
        return {POOL: 0}

    def rows(self, k):
        return slice(0, self.n)


def run(prints, block="syn-block", state=None, rule=None):
    rule = rule or R.RedrainCounts("/nonexistent", "/dev/null")
    state = state or SimpleNamespace(block=block, scratch={}, first_seen={})
    hour = FakeHour(prints)
    out = rule.triggers(hour, state)
    return rule, [o[2].cell for o in out if o[0] == POOL and o[1] == int(hour.sl[-1])], out


def sell(t, qpost, sol=300_000_000, **kw):
    return dict(t=t, side="sell", qpost=qpost, sol=sol, **kw)


def buy(t, qpost, sol=4_000_000_000, **kw):
    return dict(t=t, side="buy", qpost=qpost, sol=sol, **kw)


def seq(spike_q=5e9, spike_t=10 * H, d_q=0.45e9, f_q=0.45e9, extra=()):
    """first print 4 h (proxy M; unseen pool, >= block start + 3 h); spike buy; D (the 6 h-back print of the decision) at 23 h; E at 29 h; F = decision print at 30 h (age 26 h)."""
    return [sell(4 * H, 0.1e9), buy(spike_t, spike_q), sell(23 * H, d_q), sell(29 * H, d_q), sell(30 * H, f_q)] if not extra else list(extra)


# ---------------------------------------------------------------- (a) trigger true / false
def test_redrain_fires_floor_does_not_when_r6_ok_and_spike():
    rule, cells, _ = run(seq())
    assert sorted(cells) == ["redrain_v2", "redrain_v4"]


def test_floor_fires_redrain_does_not_when_r6_below_080():
    # D post-trade vault 5 SOL, F 0.1 SOL: ratio (0.1+V)/(5+V) = 0.783 < 0.80
    rule, cells, _ = run(seq(d_q=5e9, f_q=0.1e9))
    assert sorted(cells) == ["floor_v2", "floor_v4"]


def test_no_trigger_without_previous_print_in_6h():
    ps = [sell(4 * H, 0.1e9), buy(10 * H, 5e9), sell(23 * H, 0.45e9), sell(30 * H, 0.45e9)]  # last print 7 h before F
    assert run(ps)[1] == []


def test_no_trigger_when_pool_too_young():
    ps = [sell(4 * H, 0.1e9), buy(5 * H, 5e9), sell(20 * H, 0.45e9), sell(22 * H, 0.45e9), sell(27 * H, 0.45e9)]  # age 23 h
    assert run(ps)[1] == []


def test_no_trigger_when_volume_below_1_sol():
    ps = [sell(4 * H, 0.1e9, sol=1), buy(10 * H, 5e9, sol=1), sell(23 * H, 0.45e9, sol=1), sell(29 * H, 0.45e9, sol=1), sell(30 * H, 0.45e9, sol=1)]
    assert run(ps)[1] == []


# ---------------------------------------------------------------- (b) spike threshold
def test_spike_just_under_threshold_fires_nothing_and_just_over_fires():
    thr = (R.QV_MIN - 1) * V0
    assert run(seq(spike_q=thr - 1e6))[1] == []
    assert sorted(run(seq(spike_q=thr + 1e6))[1]) == ["redrain_v2", "redrain_v4"]
    assert R.QV_MIN == pytest.approx(1.2247448713915892)


# ---------------------------------------------------------------- (c) post-trade reserves and V
def test_spike_uses_post_trade_vault_not_pre_trade():
    thr = (R.QV_MIN - 1) * V0
    # a sell with post-trade vault under the threshold whose PRE-trade vault is over it: not a spike
    ps = [sell(4 * H, 0.1e9), sell(10 * H, thr - 0.2e9, sol=1_000_000_000), sell(23 * H, 0.45e9), sell(29 * H, 0.45e9), sell(30 * H, 0.45e9)]
    h = FakeHour(ps)
    assert h.q[1] > thr > thr - 0.2e9  # fixture check: pre-trade is above, post-trade is below
    assert run(ps)[1] == []


def test_threshold_depends_on_the_print_V():
    q = 3.96e9  # qv = 1.2263 at V 17.5e9, 1.2237 at V 17.7e9
    hi = seq(spike_q=q)
    hi[1]["v"] = 17.5e9
    lo = seq(spike_q=q)
    lo[1]["v"] = 17.7e9
    assert sorted(run(hi)[1]) == ["redrain_v2", "redrain_v4"]
    assert run(lo)[1] == []


def test_lamports_not_sol_units():
    # the same pool in SOL units (values / 1e9) is far outside V and Q bands: nothing fires
    ps = seq()
    for p in ps:
        p["qpost"] /= 1e9
    assert run(ps)[1] == []


# ---------------------------------------------------------------- (d) window and no look-ahead
def test_spike_outside_24h_window_does_not_count():
    assert run(seq(spike_t=int(5.5 * H)))[1] == []  # F at 30 h: window starts at 6 h


def test_spike_after_the_decision_print_is_not_seen():
    ps = seq(spike_q=0.45e9) + [buy(31 * H, 9e9)]  # a later spike must not make F a trigger
    rule, cells, out = run(ps)
    assert [o for o in out if o[1] == 1004] == []


# ---------------------------------------------------------------- (e) Q_STAR split
def test_v2_v4_vault_cap_split():
    cells = run(seq(f_q=0.7e9, d_q=0.7e9))[1]
    assert cells == ["redrain_v4"]
    assert run(seq(f_q=1.2e9, d_q=1.2e9))[1] == []


# ---------------------------------------------------------------- (f) block isolation
def test_block_state_not_carried_between_blocks():
    rule = R.RedrainCounts("/nonexistent", "/dev/null")
    sa = SimpleNamespace(block="A", scratch={}, first_seen={})
    assert sorted(run(seq(), state=sa, rule=rule)[1]) == ["redrain_v2", "redrain_v4"]
    sb = SimpleNamespace(block="B", scratch={}, first_seen={})
    only_last = [sell(30 * H, 0.45e9)]  # block B holds the last print only: no history of block A may be used
    assert run(only_last, state=sb, rule=rule)[1] == []
    assert "hist" in sb.scratch and sb.scratch["hist"] is not sa.scratch["hist"]


# ---------------------------------------------------------------- independent FLOOR check
def test_independent_floor_agrees_with_module_on_both_branches():
    for ps, floor_expected in ((seq(d_q=5e9, f_q=0.1e9), True), (seq(), False)):
        h = FakeHour(ps)
        j = h.n - 1
        got = R.independent_floor_option(h.bt, h.q, h.b, h.sol, h.tok, h.v, h.isbuy.astype(bool), j)
        assert got is floor_expected


def test_overlap_raises(monkeypatch):
    # a deliberately wrong flag: the independent check says FLOOR fires on a print the module calls RE-DRAIN
    monkeypatch.setattr(R, "independent_floor_option", lambda *a, **k: True)
    with pytest.raises(R.DisjointnessError):
        run(seq())


def test_disagreement_raises(monkeypatch):
    monkeypatch.setattr(R, "independent_floor_option", lambda *a, **k: False)
    with pytest.raises(R.DisjointnessError):
        run(seq(d_q=5e9, f_q=0.1e9))  # the module says FLOOR, the independent check says not


def test_clean_run_counts_zero_overlap():
    rule, _, _ = run(seq())
    m = rule.misc["syn-block"]
    assert m["PASS_BOTH_FLOOR_R6_AND_REDRAIN"] == 0 and m["independent_floor_checked"] == 2  # E (29 h) and F (30 h) both fire


# ---------------------------------------------------------------- outcome-blind features
def test_features_floor_then_revival_and_persistence():
    # low print (<= 0.5 SOL), then two consecutive >= 1.2247 prints in later slots, then the drain back: (iii) true, persistent true
    ps = [sell(4 * H, 0.1e9), sell(8 * H, 0.2e9), buy(10 * H, 5e9, slot=2000), buy(10 * H + 60, 5e9, slot=2005), sell(23 * H, 0.45e9), sell(29 * H, 0.45e9), sell(30 * H, 0.45e9)]
    rule, cells, _ = run(ps)
    m = rule.misc["syn-block"]
    assert "redrain_v2" in cells
    assert m["redrain_v2.prints.iii_spike_after_print_at_or_below_qstar"] == 2
    assert m["redrain_v2.prints.persistent_spike_held_past_own_slot"] == 2


def test_features_single_print_spike_is_not_persistent():
    rule, cells, _ = run(seq())
    m = rule.misc["syn-block"]
    assert m["redrain_v2.prints"] == 2 and m["redrain_v2.prints.persistent_spike_held_past_own_slot"] == 0
