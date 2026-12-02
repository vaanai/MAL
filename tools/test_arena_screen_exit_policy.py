"""CE2 BACKRUN-EXIT: tests of `--exit-policy base|backrun20` in tools/arena_screen.py. Synthetic prints only; no tape, no price of any real book."""

from __future__ import annotations

import copy
import hashlib
import importlib.util
import json
import os
from pathlib import Path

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
    """ASSUMPTION, stated: the pool's rows are the tape (other wallets); our simulated entry is never a row. What is tested: buys at and around the entry slot (the decision print, as if it
    were ours) never fire, even though the pool has rows after hour 20 (sells only); and the same pool with ONE external buy after hour 20 does fire, so the predicate does read those rows."""
    a = br_pool(buys=[BR_SD, BR_SD - 500, BR_SD + 5], sells=[br_at(20.5), br_at(21.0)])
    assert br_resolve(a) == (BR_CAP, 0, False)
    assert br_resolve(a, policy="base") == (BR_CAP, 0, False)
    b = br_pool(buys=[BR_SD, BR_SD - 500, BR_SD + 5, br_at(22.0)], sells=[br_at(20.5), br_at(21.0)])
    assert br_resolve(b)[:2] == (br_at(22.0), S.EVENT_CODE)


def test_the_hour_20_boundary_is_inclusive_at_the_threshold_slot():
    thr = BR_SD + int(np.rint(S.BACKRUN_FROM_S * RATE))
    assert thr == BR_SD + 20 * BR_H
    assert br_resolve(br_pool(buys=[thr - 1])) == (BR_CAP, 0, False)  # one slot before: no fire
    assert br_resolve(br_pool(buys=[thr]))[:2] == (thr, S.EVENT_CODE)  # exactly at it: fires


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


def test_report_extra_with_count_only_is_refused(monkeypatch, capsys):
    assert S.main(["--rule", "x:Y", "--block", "b", "--out", "o", "--count-only", "--report-extra"]) == 2
    assert "report_extra_needs_pricing" in capsys.readouterr().err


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


# ------------------------------------------------------------------------------------------------------------------------------ the pinned v4 tpfix rule file (DECLARE v2)
PORT = Path("/data/mal/hunt-1008/ops/reports/2026-12-02/ce2/l1_rule_v4_tpfix.py")
PORT_SHA = "f890ec2071ac91952ac2bf3d4606681406cc9dacfe8e1ab7d6474a80ed79df7a"


@pytest.fixture()
def tpfix(monkeypatch):
    """Load the pinned port (it patches S._price_exit at import), then hand the patched function to this test only."""
    mutant = os.environ.get("CE2_TPFIX_MUTANT")  # mutation check only: a temp copy of the rule file (e.g. with the landing guard removed), loaded instead of the pinned file, sha not checked
    path = Path(mutant) if mutant else PORT
    if not path.exists():
        pytest.skip("pinned CE2 rule file not on this host")
    if not mutant:
        assert hashlib.sha256(path.read_bytes()).hexdigest() == PORT_SHA
    orig = S._price_exit
    spec = importlib.util.spec_from_file_location("ce2_l1_rule_v4_tpfix", path)
    mod = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(mod)
        fixed = S._price_exit
    finally:
        S._price_exit = orig
    assert fixed is not orig
    monkeypatch.setattr(S, "_price_exit", fixed)
    return mod


def streamed(a, spec, sd, cuts):
    """The kit's own streaming: a position run over the rows so far at the end of each hour (slot < cut), until it is decided; then the rest at once (a gap / the block end)."""
    pp = S.post_price(a)
    pos = S._Pos(spec, sd, RATE, SPS)
    for c in cuts:
        m = int(np.searchsorted(a["sl"], c, "left"))
        if m == 0:
            continue
        sub = {k: v[:m] for k, v in a.items()}
        if pos.run(sub, pp[:m], c - 1):
            return pos.xs, pos.why
    pos.run(a, pp, 2**62)
    return pos.xs, pos.why


def moving_reserve_pool(sd=8990):
    """A pool whose reserves MOVE between the decision and the landing print (the guard's case). The first hour (slots < 9000) ends with R (slot sd+7, +43% pump) then X (sd+9, dump back);
    in the next hour Y (sd+11) pumps again and the landing print L (sd+13) sees the pumped reserves. Rows: (slot, is_buy, sol, tokens, q_pre, b_pre)."""
    rows = [(8000, False, 1e8, 1e9, 20e9, 1e14), (sd + 7, True, 1e8, 3e13, 20e9, 1e14), (sd + 9, False, 1e8, 3e13, 20.099e9, 0.7e14),
            (sd + 11, True, 1e8, 3e13, 19.998e9, 1e14), (sd + 13, False, 1e8, 1e9, 20.097e9, 0.7e14)]
    rows += [(s, False, 1e8, 1e9, 20e9, 1e14) for s in range(10000, sd + 25 * BR_H, 1000)]
    c = list(zip(*rows))
    return {"sl": np.array(c[0], np.int64), "ib": np.array(c[1], bool), "so": np.array(c[2], float), "tk": np.array(c[3], float), "q": np.array(c[4], float), "b": np.array(c[5], float),
            "v": np.full(len(rows), float(V))}


def test_v4_tpfix_landing_guard_streaming_equals_batch_on_moving_reserves(tpfix):
    """With the guard, the kit's hour-by-hour exit equals the whole-pool exit although the reserves move between the last row of hour 1 and the landing print in hour 2. Without it, the streamed
    run marks the position from the last row seen (the dumped, low state), takes R as a TP on that mark and finalizes it, while the real mark (the landing print's pumped reserves) does not
    reach the TP: streamed != batch. The post-buy-mark and the kit-default TP reference reach different exits on this pool."""
    sd = 8990
    a = moving_reserve_pool(sd)
    pp = S.post_price(a)
    cuts = list(range(BR_H, sd + 25 * BR_H, BR_H))
    spec = S.ExitSpec(24 * 3600, tp=1.3, exit_fire=S.backrun_fire)
    batch = S.resolve_exit(a, pp, sd, spec, RATE, SPS)[:2]
    assert batch == (sd + 216000, 0)  # real mark: no TP, no buy after hour 20: the 24 h cap
    assert streamed(a, spec, sd, cuts) == batch
    default = tpfix._orig(a, pp, sd, S.ExitSpec(24 * 3600, tp=1.3), RATE, SPS)  # the kit's default reference (the pre-decision price)
    assert default[:2] == (sd + 7, 1) and default[:2] != batch


def test_v4_tpfix_rule_constants(tpfix):
    r = tpfix.L1Rule()
    assert tpfix.Q_STAR == 1.0e9 and r.spec.tp == 1.3 and r.spec.hold_s == 86400.0 and r.name == "l1_floor_v4_kitport"


@pytest.mark.parametrize("sd", [BR_SD, BR_H - 3, 3 * BR_H - 2, 10 * BR_H + 500])
@pytest.mark.parametrize("pool", ["tp_early", "tp_after20", "buy_after20", "tp_then_buy", "quiet"])
def test_v4_tpfix_batch_and_streaming_exits_agree(tpfix, sd, pool):
    """The post-buy-mark TP must give the same exit decision whether the kit sees the whole pool (resolve_exit) or the rows hour by hour (Screen / _Pos): entries within a few slots of an hour end
    (landing print not yet arrived) included, with and without the backrun20 predicate."""
    big, buys = {"tp_early": ([sd + 4000], []), "tp_after20": ([sd + int(21 * BR_H) + 1], []), "buy_after20": ([], [sd + int(20.3 * BR_H) + 1]),
                 "tp_then_buy": ([sd + int(22 * BR_H) + 1], [sd + int(20.3 * BR_H) + 1]), "quiet": ([], [])}[pool]
    a = br_pool(buys=buys, big=big, n_slots=sd + 25 * BR_H)
    cuts = list(range(BR_H, sd + 25 * BR_H, BR_H))
    spec = S.ExitSpec(24 * 3600, tp=1.3, exit_fire=S.backrun_fire)  # the event path is the one the kit streams hour by hour (the base path is priced on the whole pool)
    assert streamed(a, spec, sd, cuts) == S.resolve_exit(a, S.post_price(a), sd, spec, RATE, SPS)[:2]
    base = S.resolve_exit(a, S.post_price(a), sd, S.ExitSpec(24 * 3600, tp=1.3), RATE, SPS)
    if pool in ("tp_early", "tp_after20"):
        assert base[1] == 1  # the post-buy-mark tp is reached by the 43% buy
