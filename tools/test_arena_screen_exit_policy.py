"""CE2 BACKRUN-EXIT: tests of `--exit-policy base|backrun20` in tools/arena_screen.py. Synthetic prints only; no tape, no price of any real book."""

from __future__ import annotations

import copy
import json

import numpy as np
import pytest

from tools import arena_screen as S
from tools.test_arena_screen import POOLS, RATE, SPS, V, V_OF, ScriptRule, _plenty_of_disk, script_for, tape  # noqa: F401  (fixtures: tape, the autouse disk guard)

# A sparse synthetic pool at RATE = 2.5 slots/s: one small sell every 1,000 slots (the price drifts down, so no tp), plus the buys a test puts in.
BR_SD = 1000
BR_H = int(3600 * RATE)  # slots per hour
BR_CAP = BR_SD + 24 * BR_H


def br_pool(buys=(), sells=(), big=(), n_slots=BR_CAP + 3000) -> dict:
    """buys / sells: extra print slots (small); big: slots of a buy that lifts the price by 43% (a tp 1.3 hit)."""
    base = np.arange(0, n_slots, 1000)
    sl = np.unique(np.concatenate([base, np.array([*buys, *sells, *big], dtype=np.int64)])).astype(np.int64)
    ib = np.zeros(len(sl), bool)
    so, tk = np.full(len(sl), 1e8), np.full(len(sl), 1e9)
    for s_ in buys:
        ib[sl == s_] = True
    for s_ in big:
        m = sl == s_
        ib[m], tk[m] = True, 3e13
    return {"sl": sl, "ib": ib, "so": so, "tk": tk, "q": np.full(len(sl), 20e9), "b": np.full(len(sl), 1e14), "v": np.full(len(sl), float(V))}


def br_at(h: float) -> int:
    return BR_SD + int(round(h * BR_H)) + 1  # +1: never on the 1,000-slot grid of the base prints, so a test print is its own slot


def br_resolve(a, tp=None, policy="backrun20"):
    spec = S.ExitSpec(24 * 3600, tp=tp, exit_fire=S.backrun_fire if policy == "backrun20" else None)
    return S.resolve_exit(a, S.post_price(a), BR_SD, spec, RATE, SPS)


def test_a_buy_before_hour_20_does_not_trigger_and_one_after_does():
    assert br_resolve(br_pool(buys=[br_at(19.9)])) == (BR_CAP, 0, False)  # 19.9 h: too early, so the 24 h time exit
    xs, why, _ = br_resolve(br_pool(buys=[br_at(20.1)]))
    assert (xs, why) == (br_at(20.1), S.EVENT_CODE)
    assert br_resolve(br_pool(buys=[br_at(10.0), br_at(19.9), br_at(20.1), br_at(22.0)]))[:2] == (br_at(20.1), S.EVENT_CODE)  # the FIRST buy at or after hour 20 decides
    assert S.BACKRUN_FROM_S == 20 * 3600


def test_a_sell_print_does_not_trigger():
    assert br_resolve(br_pool(sells=[br_at(20.1), br_at(21.0)])) == (BR_CAP, 0, False)
    assert br_resolve(br_pool(sells=[br_at(20.1)], buys=[br_at(23.0)]))[:2] == (br_at(23.0), S.EVENT_CODE)  # a later buy still does


def test_our_own_print_does_not_trigger():
    """The pool's rows are the tape (other wallets); our entry is never a row. The decision print itself (a buy AT the entry slot) and earlier buys are before hour 20."""
    a = br_pool(buys=[BR_SD, BR_SD - 500, BR_SD + 5])
    assert br_resolve(a) == (BR_CAP, 0, False)
    assert br_resolve(a, policy="base") == (BR_CAP, 0, False)


def test_no_buy_is_the_24h_time_exit_and_equals_base():
    a = br_pool()
    assert br_resolve(a) == br_resolve(a, policy="base") == (BR_CAP, 0, False)


def test_a_tp_before_hour_20_is_unchanged():
    a = br_pool(big=[br_at(5.0)], buys=[br_at(20.5)])
    got = br_resolve(a, tp=1.3)
    assert got == br_resolve(a, tp=1.3, policy="base") and got[:2] == (br_at(5.0), 1)


def test_a_tp_reaching_print_after_hour_20_is_still_a_tp():
    a = br_pool(big=[br_at(21.0)])  # the tp print is itself a buy after hour 20: the price rule keeps its code (same slot)
    assert br_resolve(a, tp=1.3)[:2] == (br_at(21.0), 1)
    assert br_resolve(a, tp=1.3, policy="base")[:2] == (br_at(21.0), 1)
    b = br_pool(buys=[br_at(20.2)], big=[br_at(21.0)])  # an earlier ordinary buy fires first
    assert br_resolve(b, tp=1.3)[:2] == (br_at(20.2), S.EVENT_CODE)
    c = br_pool(buys=[br_at(20.2)], big=[br_at(20.2) - 3])  # a tp print before the first buy wins
    assert br_resolve(c, tp=1.3)[:2] == (br_at(20.2) - 3, 1)


def test_predicate_is_pure_and_passes_the_prefix_probe():
    a = br_pool(buys=[br_at(20.1)])
    pp = S.post_price(a)
    pos = S._Pos(S.ExitSpec(24 * 3600, exit_fire=S.backrun_fire), BR_SD, RATE, SPS)
    pos.run(a, pp, 2**62)
    assert pos.xs == br_at(20.1) and S.exit_fire_probe(pos, a, pp, pos.xs)


class _TwoCells:
    name = "two"

    def cells(self):
        return ["a", S.Cell("b", cooldown_s=5.0, event_triggered=False)]

    def triggers(self, hour, state):
        return [("p", 5, S.ExitSpec(120, tp=1.3, cell="a"))]

    def start_block(self, state):
        state.scratch["started"] = True


def test_base_returns_the_very_rule_and_backrun20_wraps_it():
    r = _TwoCells()
    assert S.apply_exit_policy(r, "base") is r and S.EXIT_POLICIES == ("base", "backrun20")
    w = S.apply_exit_policy(r, "backrun20")
    assert w.name == "two+backrun20" and hasattr(w, "start_block")
    assert [(c.name, c.cooldown_s, c.event_triggered, c.event_exit) for c in w.cells()] == [("a", 60.0, True, True), ("b", 5.0, False, True)]
    ((pool, slot, spec),) = w.triggers(None, None)
    assert (pool, slot, spec.hold_s, spec.tp, spec.cell) == ("p", 5, 120, 1.3, "a") and spec.exit_fire is S.backrun_fire and S.exit_problem(spec) is None
    assert copy.deepcopy(w).name == w.name
    with pytest.raises(S.Refused):
        S.apply_exit_policy(r, "nope")

    class Fired(_TwoCells):
        def triggers(self, hour, state):
            return [("p", 5, S.ExitSpec(120, exit_fire=lambda v: False))]

    with pytest.raises(S.Refused):
        S.apply_exit_policy(Fired(), "backrun20").triggers(None, None)


def test_cli_default_is_base_and_report_extra_is_off(monkeypatch):
    seen = {}
    keys = ("rule", "count_only", "hours", "rows_pumpswap_per_s", "rows_kept_per_s", "wall_s", "seconds", "counters")
    monkeypatch.setattr(S, "run", lambda args: seen.update(vars(args)) or {"meta": {k: None for k in keys}})
    assert S.main(["--rule", "x:Y", "--block", "b", "--out", "o"]) == 0
    assert seen["exit_policy"] == "base" and seen["report_extra"] is False
    assert S.main(["--rule", "x:Y", "--block", "b", "--out", "o", "--exit-policy", "backrun20", "--report-extra"]) == 0
    assert seen["exit_policy"] == "backrun20" and seen["report_extra"] is True


def test_through_the_kit_short_holds_equal_base_and_extra_is_opt_in(tape):  # noqa: F811
    """A 120 s hold never reaches hour 20: backrun20 prices the very same trips as base (same stats), and `extra` appears only with report_extra."""
    rows, files = tape
    script = script_for(rows)
    vm = S.VMap([{POOLS[k]: float(v) for k, v in V_OF.items()}])

    def go(rule, **kw):
        scr = S.Screen(rule, min_attempts_per_day=0.0, **kw)
        scr.run_block(0, "explore-0814", S.iter_hours(files, "synthetic", "backfill", vm))
        return json.loads(json.dumps(scr.results(), default=float))["c"]

    base = go(ScriptRule(script))
    assert "extra" not in base
    bk = go(S.apply_exit_policy(ScriptRule(script), "backrun20"), report_extra=True)
    assert bk["attempts"] == base["attempts"] and bk["stats"] == base["stats"] and bk["exits"]["event"] == 0
    assert {k: v for k, v in bk["exits"].items() if k != "event"} == base["exits"]
    ex = bk["extra"]
    assert set(ex["stake_0_75"]) == {"total|flat", "total|press", "sc|flat", "sc|press"} and ex["slot_hours"]["total"] > 0
    assert ex["stake_0_75"]["total|flat"]["n"] == base["stats"]["1.9|total|rent0|flat"]["n"]
    assert go(ScriptRule(script), report_extra=True)["extra"] == ex


def test_block_edge_exclusion_is_decided_on_the_base_exit_in_both_cells(tape, monkeypatch):
    """QP item 4 of #1539: an entry whose base (24 h cap) exit would cross the block end is excluded under base; backrun20 must exclude the SAME entry even when a buy lets it exit before the edge."""
    from tools.test_arena_screen import own_slots

    rows, files = tape
    monkeypatch.setattr(S, "BACKRUN_FROM_S", 20)  # 20 s instead of 20 h, so a 120 s hold on the 3-hour synthetic block can fire
    sl = own_slots(rows, "A", 2, 7000, 8995)
    x = max(s for s in sl if s <= sl[-1] - 200)  # the 120 s cap (300 slots) is past the pool's last print; a buy 50+ slots after x exists
    vm = S.VMap([{POOLS[k]: float(v) for k, v in V_OF.items()}])
    script = [(POOLS["A"], x, S.ExitSpec(120))]

    def go(rule):
        scr = S.Screen(rule, min_attempts_per_day=0.0)
        scr.run_block(0, "explore-0814", S.iter_hours(files, "synthetic", "backfill", vm))
        return scr

    base = go(ScriptRule(script))
    assert base.counters["excluded_block_edge"] == 1 and not base.acc[0]
    # control: the same entry, no edge (the predicate does fire on this pool before the edge), is an event exit
    ctl = go(S.apply_exit_policy(ScriptRule([(POOLS["A"], sl[0], S.ExitSpec(120))]), "backrun20"))
    assert ctl.counters["exit_fire_events"] == 1
    bk = go(S.apply_exit_policy(ScriptRule(script), "backrun20"))
    assert bk.counters["exit_fire_events"] == 1  # it did fire before the edge ...
    assert bk.counters["excluded_block_edge"] == 1 and not bk.acc[0]  # ... and is excluded all the same, as base
