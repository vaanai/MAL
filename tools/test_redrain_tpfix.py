"""Priced unit tests for the post-buy-mark take-profit of tools/redrain_rule.py (QP-RULING-1202-redrain-price-pin item 1 / item 2). Synthetic prints only; no tape, no real block, no outcome.
Nothing here says RE-DRAIN or FLOOR makes money.

Mutation checks (run on a mktemp copy, not committed): MUTANT_REDRAIN_RULE=<path to a copy of the module> loads that copy instead of tools/redrain_rule.py (see `R`).
"""
from __future__ import annotations

import collections
import importlib.util
import json
import os
from pathlib import Path

import numpy as np
import pytest

from tools import arena_screen as S
from tools.test_arena_screen import POOLS, RATE, SPS, V, V_OF, ScriptRule, _plenty_of_disk, tape  # noqa: F401  (fixtures: tape, the autouse disk guard)
from tools.test_arena_screen_exit_policy import BR_H, BR_SD, br_pool, moving_reserve_pool, streamed

_mutant = os.environ.get("MUTANT_REDRAIN_RULE")  # mutation check only
if _mutant:
    _sp = importlib.util.spec_from_file_location("redrain_rule_mutant", _mutant)
    R = importlib.util.module_from_spec(_sp)
    _sp.loader.exec_module(R)
else:
    from tools import redrain_rule as R

CELL_TP = [("redrain_v2", 1.5), ("redrain_v4", 1.3), ("floor_v2", 1.5), ("floor_v4", 1.3)]
HOLD = 24 * 3600


@pytest.fixture(autouse=True)
def _patched(monkeypatch):
    """Every test starts from the module's patch installed (another test file may have changed S._price_exit); the kit's own resolver is `kit()`."""
    R.install()
    yield


def kit():
    return R._kit_price_exit()


def spec_of(cell, tp, **kw):
    return S.ExitSpec(HOLD, tp=tp, cell=cell, **kw)


def chain_pool(moves, sd=BR_SD, n_slots=None):
    """A pool with consistent chained reserves. Base prints: a tiny sell every 1,000 slots that does not move the reserves. `moves` = [(slot, ratio)]: a buy at `slot` that lifts the price by ~`ratio` (token amount from
    the reserves at that print). The reserves each row carries are the PRE-trade reserves of that print, as on the tape."""
    n_slots = n_slots or sd + 25 * BR_H
    ms = dict(moves)
    slots = np.unique(np.concatenate([np.arange(0, n_slots, 1000), np.array(list(ms), dtype=np.int64)])).astype(np.int64)
    q, b = 20e9, 1e14
    cols = {k: [] for k in ("ib", "so", "tk", "q", "b")}
    for s in slots:
        cols["q"].append(q)
        cols["b"].append(b)
        if int(s) in ms:
            tk, so, buy = b - b / ms[int(s)], 1e8, True
        else:
            tk, so, buy = 1e9, 1e8, False
        cols["ib"].append(buy)
        cols["so"].append(so)
        cols["tk"].append(tk)
        if buy:  # the small base sells leave the reserves where they are (no drift); only a move changes them
            q, b = q + so * 0.99, b - tk
    return {"sl": slots, "ib": np.array(cols["ib"], bool), "so": np.array(cols["so"], float), "tk": np.array(cols["tk"], float), "q": np.array(cols["q"], float),
            "b": np.array(cols["b"], float), "v": np.full(len(slots), float(V))}


def jump_pool(tp, second, sd=BR_SD):
    """Price +17.6% over the pre-decision price at sd + 3 (before our landing print at sd + 13), then a further `second` x of the new level at sd + 20000."""
    return chain_pool([(sd + 3, 1.176), (sd + 20000, second)], sd=sd)


# ------------------------------------------------------------------------------------------------------------------------------ the reference is the post-buy mark
@pytest.mark.parametrize("cell,tp", CELL_TP)
def test_tp_is_measured_from_the_post_buy_mark_not_the_pre_decision_price(cell, tp):
    """The price rises 17.6% between the decision and our landing print, so the pre-decision price is 1/1.176 of the post-buy level. The second move is tp x 0.92 of the post-buy level: the total
    from the pre-decision price is above tp (the kit default fires), the move from the post-buy mark is below tp (this module does not fire)."""
    a = jump_pool(tp, tp * 0.92)
    pp = S.post_price(a)
    spec = spec_of(cell, tp)
    default = kit()(a, pp, BR_SD, spec, RATE, SPS)
    mine = S.resolve_exit(a, pp, BR_SD, spec, RATE, SPS)
    assert default[:2] == (BR_SD + 20000, 1)  # kit default: tp x the pre-decision price is exceeded at the second move
    assert mine[:2] == (BR_SD + int(np.rint(HOLD * RATE)), 0)  # post-buy mark: no tp, the 24 h time exit


@pytest.mark.parametrize("cell,tp", CELL_TP)
def test_tp_fires_at_the_post_buy_mark_level(cell, tp):
    """A second move of tp x 1.05 of the post-buy level fires the take-profit on its own slot, code 1; and a move of tp x 0.95 does not."""
    a = jump_pool(tp, tp * 1.05)
    assert S.resolve_exit(a, S.post_price(a), BR_SD, spec_of(cell, tp), RATE, SPS)[:2] == (BR_SD + 20000, 1)
    b = jump_pool(tp, tp * 0.95)
    assert S.resolve_exit(b, S.post_price(b), BR_SD, spec_of(cell, tp), RATE, SPS)[1] == 0


def test_a_spec_of_another_cell_keeps_the_kit_reference():
    a = jump_pool(1.3, 1.3 * 0.92)
    pp = S.post_price(a)
    for cell in (None, "l1", "redrain_v3"):
        spec = spec_of(cell, 1.3)
        assert S._price_exit(a, pp, BR_SD, spec, RATE, SPS) == kit()(a, pp, BR_SD, spec, RATE, SPS)
        assert S._price_exit(a, pp, BR_SD, spec, RATE, SPS)[:2] == (BR_SD + 20000, 1)
    assert S._price_exit(a, pp, BR_SD, spec_of("redrain_v4", 1.3), RATE, SPS)[1] == 0


def test_a_time_only_spec_is_unchanged():
    a = jump_pool(1.3, 1.3 * 1.05)
    pp = S.post_price(a)
    spec = S.ExitSpec(HOLD, cell="redrain_v4")
    assert S._price_exit(a, pp, BR_SD, spec, RATE, SPS) == kit()(a, pp, BR_SD, spec, RATE, SPS)


def test_install_is_idempotent_and_never_chains():
    R.install()
    first = S._price_exit
    R.install()
    assert S._price_exit._redrain_orig is first._redrain_orig and not hasattr(first._redrain_orig, "_redrain_orig")


# ------------------------------------------------------------------------------------------------------------------------------ moving reserves: the landing guard, batch == streaming
def test_landing_guard_streaming_equals_batch_on_moving_reserves():
    """Reserves move between the last row of hour 1 and the landing print in hour 2 (moving_reserve_pool of #1539). Batch: the real post-buy mark does not reach the TP, the 24 h cap. The kit
    default reference (pre-decision price) exits on the first pump. With the guard the streamed exit equals batch; without it the streamed run marks from the last row seen and takes the pump."""
    sd = 8990
    a = moving_reserve_pool(sd)
    pp = S.post_price(a)
    cuts = list(range(BR_H, sd + 25 * BR_H, BR_H))
    for cell in ("redrain_v4", "floor_v4"):
        spec = spec_of(cell, 1.3, exit_fire=S.backrun_fire)
        batch = S.resolve_exit(a, pp, sd, spec, RATE, SPS)[:2]
        assert batch == (sd + 216000, 0)
        assert streamed(a, spec, sd, cuts) == batch
        default = kit()(a, pp, sd, spec_of(cell, 1.3), RATE, SPS)
        assert default[:2] == (sd + 7, 1) and default[:2] != batch


@pytest.mark.parametrize("cell,tp", CELL_TP)
@pytest.mark.parametrize("sd", [BR_SD, BR_H - 3, 3 * BR_H - 2, 10 * BR_H + 500])
@pytest.mark.parametrize("pool", ["tp_early", "tp_after20", "quiet", "mark_below"])
def test_batch_and_streaming_exits_agree(cell, tp, sd, pool):
    """The post-buy-mark TP gives the same exit whether the kit sees the whole pool (resolve_exit) or the rows hour by hour (_Pos), entries within a few slots of an hour end included."""
    moves = {"tp_early": [(sd + 4000, tp * 1.06)], "tp_after20": [(sd + int(21 * BR_H) + 1, tp * 1.06)], "quiet": [], "mark_below": [(sd + 3, 1.176), (sd + 20000, tp * 0.92)]}[pool]
    a = chain_pool(moves, sd=sd, n_slots=sd + 25 * BR_H)
    cuts = list(range(BR_H, sd + 25 * BR_H, BR_H))
    spec = spec_of(cell, tp, exit_fire=S.backrun_fire)
    pp = S.post_price(a)
    batch = S.resolve_exit(a, pp, sd, spec, RATE, SPS)[:2]
    assert streamed(a, spec, sd, cuts) == batch
    base = S.resolve_exit(a, pp, sd, spec_of(cell, tp), RATE, SPS)
    if pool in ("tp_early", "tp_after20"):
        assert base[1] == 1
    if pool in ("quiet", "mark_below"):
        assert base[1] == 0


# ------------------------------------------------------------------------------------------------------------------------------ equals the pinned CE2 port on fixtures
PORT = Path("/data/mal/hunt-1008/ops/reports/2026-12-02/ce2/l1_rule_v4_tpfix.py")


def test_equals_the_pinned_ce2_tpfix_on_fixtures():
    """The pinned CE2 rule file (f890ec20, hunt24 tpfix + landing guard) and this module resolve the same exit on every fixture of this file (whole-pool form)."""
    if not PORT.exists():
        pytest.skip("pinned CE2 rule file not on this host")
    mine = S._price_exit
    try:
        sp = importlib.util.spec_from_file_location("ce2_l1_rule_v4_tpfix_eq", PORT)
        m = importlib.util.module_from_spec(sp)
        sp.loader.exec_module(m)
        theirs = m._price_exit_fix
    finally:
        S._price_exit = mine
    for tp in (1.3, 1.5):
        for second in (0.92, 1.05, 0.95):
            for sd in (BR_SD, 3 * BR_H - 2):
                a = chain_pool([(sd + 3, 1.176), (sd + 20000, tp * second)], sd=sd)
                pp = S.post_price(a)
                assert theirs(a, pp, sd, S.ExitSpec(HOLD, tp=tp), RATE, SPS) == mine(a, pp, sd, spec_of("redrain_v4", tp), RATE, SPS)
    a = moving_reserve_pool(8990)
    pp = S.post_price(a)
    assert theirs(a, pp, 8990, S.ExitSpec(HOLD, tp=1.3), RATE, SPS) == mine(a, pp, 8990, spec_of("redrain_v4", 1.3), RATE, SPS)


# ------------------------------------------------------------------------------------------------------------------------------ the kit's priced Screen path
def _screen(files, script, cells):
    scr = S.Screen(ScriptRule(script, cells=cells), min_attempts_per_day=0.0)
    scr.run_block(0, "explore-0814", S.iter_hours(files, "synthetic", "backfill", S.VMap([{POOLS[k]: float(v) for k, v in V_OF.items()}])))
    return scr


def test_priced_screen_path_uses_the_post_buy_mark_in_each_cell(tape, monkeypatch):  # noqa: F811
    """One Screen run drives the four cells (distinct cell names carried on their ExitSpecs) through the kit's priced path on the synthetic tape. Each cell yields trips and a take-profit exit; the
    structure counters are not touched by pricing (the priced path adds no entry or exclusion beyond the kit's own); and the cell results equal those of a run with the kit's default reference
    only where the reference does not matter: the same attempts, but at least one cell's exits differ from the default reference (the patch is on the priced path)."""
    from tools.test_arena_screen import own_slots

    rows, files = tape
    script = []
    for cell, tp in CELL_TP:
        tp_ = 1.003 if tp == 1.3 else 1.004  # tiny, so the synthetic random walk reaches it
        for key, h, lo, hi, step in (("A", 0, 1000, 8000, 500), ("B", 0, 1000, 8000, 700)):
            sl_ = own_slots(rows, key, h, lo, hi)
            for s in sl_[:: max(1, len(sl_) // ((hi - lo) // step))]:
                script.append((POOLS[key], s, S.ExitSpec(300, tp=tp_, cell=cell)))
    cells = tuple(c for c, _ in CELL_TP)

    def run():
        r = json.loads(json.dumps(_screen(files, script, cells).results(), default=float))
        return {c: r[c] for c in cells}

    mine = run()
    for c in cells:
        assert mine[c]["attempts"] > 0 and mine[c]["exits"]["tp"] > 0, c
    monkeypatch.setattr(S, "_price_exit", kit())
    default = run()
    assert {c: mine[c]["attempts"] for c in cells} == {c: default[c]["attempts"] for c in cells}
    assert any(mine[c]["exits"] != default[c]["exits"] or mine[c]["stats"] != default[c]["stats"] for c in cells)
    # count-only never prices: identical with the patch on or off
    off = json.dumps(_count(files, script, cells), sort_keys=True, default=float)
    monkeypatch.undo()
    R.install()
    assert json.dumps(_count(files, script, cells), sort_keys=True, default=float) == off


def _count(files, script, cells):
    scr = S.Screen(ScriptRule(script, cells=cells), count_only=True, min_attempts_per_day=0.0)
    scr.run_block(0, "explore-0814", S.iter_hours(files, "synthetic", "backfill", S.VMap([{POOLS[k]: float(v) for k, v in V_OF.items()}])))
    return scr.results()
