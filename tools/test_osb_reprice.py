"""osb_reprice: synthetic fixtures only (rows built by the engine's own price_leg on invented CPMM states; no tape, no real book, no host path)."""
import copy
import dataclasses
import math
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from tools import arena_paper as AP  # noqa: E402
from tools import osb_reprice as R  # noqa: E402

RUNGS = (0.1, 0.25, 0.5, 1.0)
LAT = "1p9"
CFG = AP.StackConfig(send=160_000, feed_delay_slots=7)


def synth_state(qe=20e9, be=1.0e12, qx_mult=1.15, bx_mult=0.97, ssb=3.0, nearby=2e9, ref=None, qx=None, bx=None, bonding=False):
    """simple CPMM fixture (both latencies of the engine's leg_inputs shape): entry state (Q incl. V), a later exit state where price rose and k did not fall"""
    if ref is None:
        ref = qe / (be * 1000) if bonding else qe / be
    both = lambda v: {1.3: v, 1.9: v}  # noqa: E731
    return {"ref": ref, "Qe": both(qe), "Be": both(be), "ssb": both(ssb), "nearby": both(nearby), "Qx": qx if qx is not None else qe * qx_mult,
            "Bx": bx if bx is not None else be * bx_mult, "land": {1.3: 100, 1.9: 105}}


def engine_rows(st, stakes=RUNGS, prog="pumpswap", cfg=CFG, pid="p1"):
    """trade rows written by the engine's OWN ArenaEngine.build_rows (a bare engine object; only the pool-history lookups are stubbed), both rules, both latencies"""
    eng = object.__new__(AP.ArenaEngine)
    eng.cfg = dataclasses.replace(cfg, stakes_sol=tuple(stakes))
    eng.now_fn = lambda: 1
    eng.leg_inputs = lambda pos, h: st
    eng._v_sources = lambda pos, h: {"entry": "t", "exit": "t", "span": {}}
    pos = AP.Position(position_id=pid, bot_id="b", frozen_sha="f", pool="P", mint="M", prog=prog, decision_ms=1000, decision_slot=10, sd=10, sps_entry=0.4, bot_sol_in=None, meta={},
                      exit_ms=2000, exit_slot=20, xs=20, sps_exit=0.4, reason="tp_1.5x", stamp_ms=1000, call_ms=1000, exit_stamp_ms=2000, exit_call_ms=2000, call_feed_slot=10)
    return eng.build_rows(pos, None, "test")


def make_rows(st, stakes=RUNGS, rule="total", prog="pumpswap", cfg=CFG, pid="p1"):
    return engine_rows(st, stakes, prog, cfg, pid)


@pytest.mark.parametrize("kw", [{}, {"qe": 18e9, "be": 0.5e12}, {"qx_mult": 0.8, "bx_mult": 1.0}, {"qx_mult": 1.0, "bx_mult": 0.2}, {"qe": 40e9, "nearby": 0.0, "ssb": 0.0}])
@pytest.mark.parametrize("rule", ["total", "sc"])
def test_rungs_bit_for_bit(kw, rule):
    for row in make_rows(synth_state(**kw), rule=rule):
        out = R.reprice(row, row["stake_sol"], rule, LAT, CFG)
        assert out["flat"] == row["legs"][rule][f"flat_{LAT}"]["net_lamports"]
        assert out["press"] == row["legs"][rule][f"press_{LAT}"]["net_lamports"]
        assert out["state"] == row["legs"][rule][f"flat_{LAT}"]["state"]
        assert out["p"] == out["p_row"]


def test_cfg_from_row_matches_engine_cfg():
    row = make_rows(synth_state())[0]
    a = R.reprice(row, 0.25, "total", LAT)
    b = R.reprice(row, 0.25, "total", LAT, CFG)
    assert a["flat"] == b["flat"] and a["press"] == b["press"]


def test_state_machine_states_are_reproduced():
    """guarded / stranded / exit_invalid rows reprice to the same state and net as the engine"""
    seen = set()
    for kw in ({}, {"qx_mult": 0.8, "bx_mult": 1.0}, {"qx_mult": 1.0, "bx_mult": 0.2}, {"qe": 10e9}, {"qx_mult": 0.5}):
        for row in make_rows(synth_state(**kw)):
            out = R.reprice(row, row["stake_sol"], "total", LAT, CFG)
            assert out["flat"] == row["legs"]["total"][f"flat_{LAT}"]["net_lamports"] and out["state"] == row["legs"]["total"][f"flat_{LAT}"]["state"]
            seen.add(out["state"])
    assert "filled" in seen and len(seen) >= 2


def test_excluded_rows_unpriced_at_every_stake():
    ex = {"kind": "excluded", "position_id": "x", "stake_sol": 0.25, "exclusion_reason": "feed_gap", "legs": None, "calc": None}
    for s in (0.1, 0.25, 0.5, 0.75, 1.0, 1.25, 1.5):
        out = R.reprice(ex, s, "total", LAT, CFG)
        assert out["flat"] is None and out["press"] is None and out["state"] == R.UNPRICED
    tr = copy.deepcopy(make_rows(synth_state())[0])
    tr["calc"] = None
    assert R.reprice(tr, 0.5, "total", LAT, CFG)["state"] == R.UNPRICED
    tr2 = copy.deepcopy(make_rows(synth_state())[0])
    del tr2["calc"]["1p3"]
    assert R.reprice(tr2, 0.5, "total", "1p3", CFG)["state"] == R.UNPRICED  # no calc for that latency tag


@pytest.mark.parametrize("bad", [0, -0.5, float("nan"), float("inf"), True, "0.5", None])
def test_bad_stake_refused(bad):
    with pytest.raises(ValueError):
        R.reprice(make_rows(synth_state())[0], bad, "total", LAT, CFG)


def test_off_rung_stakes_finite_and_plausible_on_cpmm():
    """0.75 / 1.25 / 1.5 are finite, the absolute net rises with stake and the return per SOL staked does not rise (own impact), on a rising-price fixture"""
    row = make_rows(synth_state(qx_mult=1.3, bx_mult=0.9), stakes=(0.25,))[0]
    stakes = (0.1, 0.25, 0.5, 0.75, 1.0, 1.25, 1.5)
    outs = [R.reprice(row, s, "total", LAT, CFG) for s in stakes]
    assert all(o["state"] == "filled" and math.isfinite(o["flat"]) and math.isfinite(o["press"]) for o in outs)
    flat = [o["flat"] for o in outs]
    assert all(b > a for a, b in zip(flat, flat[1:]))
    ret = [o["flat"] / (s * 1e9) for o, s in zip(outs, stakes) if s >= 0.5]  # below 0.5 the fixed send / rent costs dilute, so the return still rises with stake
    assert all(b <= a for a, b in zip(ret, ret[1:]))
    assert all(o["p"] == o["p_row"] for o in outs)  # pressure p does not move with size


def test_result_does_not_depend_on_which_rung_row_is_used():
    rows = make_rows(synth_state())
    a = R.reprice(rows[0], 0.5, "total", LAT, CFG)
    b = R.reprice(rows[3], 0.5, "total", LAT, CFG)
    assert a["flat"] == b["flat"] == rows[2]["legs"]["total"][f"flat_{LAT}"]["net_lamports"]


def _check_all(rows, rules=("total", "sc"), lats=("1p3", "1p9")):
    """every rule x latency x leg of every row: reprice equals the engine on net, state and the calc fields (incl. e1_extra and p)"""
    for row in rows:
        for rule in rules:
            for lat in lats:
                out = R.reprice(row, row["stake_sol"], rule, lat, CFG)
                br = row["calc"][lat]["by_rule"][rule]
                assert out["flat"] == row["legs"][rule][f"flat_{lat}"]["net_lamports"] and out["press"] == row["legs"][rule][f"press_{lat}"]["net_lamports"]
                assert out["state"] == row["legs"][rule][f"flat_{lat}"]["state"] == br["state"]
                assert (out["pnl_nofail"], out["filled"], out["strand"], out["e1_extra"], out["p"]) == (br["pnl_nofail"], br["filled"], br["strand"], br["e1_extra"], br["p_press_provisional"])


STATE_FIXTURES = {
    "filled": ("pumpswap", {}),
    "guarded": ("pumpswap", {"ref": 20e9 / 1e12 * 0.5}),
    "stranded": ("pumpswap", {"qx": 17.6e9, "bx": 1e18}),
    "entry_invalid": ("pumpswap", {"qe": 10e9}),
    "exit_invalid": ("pumpswap", {"qx_mult": 0.8, "bx_mult": 1.0}),
    "bonding_filled": ("pump_bonding", {"qe": 30e9, "be": 1.0e15, "qx": 33e9, "bx": 0.95e15, "bonding": True}),
}


@pytest.mark.parametrize("name", sorted(STATE_FIXTURES))
def test_each_state_reproduced_through_engine_build_rows(name):
    prog, kw = STATE_FIXTURES[name]
    rows = engine_rows(synth_state(**kw), prog=prog)
    _check_all(rows)
    want = "filled" if name == "bonding_filled" else name
    assert {r["legs"]["total"][f"flat_{LAT}"]["state"] for r in rows} == {want}  # the fixture really sits in the state it is named for (total rule)


def test_stranded_is_a_total_rule_state_only():
    rows = engine_rows(synth_state(**STATE_FIXTURES["stranded"][1]))
    assert {r["legs"]["sc"][f"flat_{LAT}"]["state"] for r in rows} == {"filled"} and {r["calc"][LAT]["by_rule"]["total"]["strand"] for r in rows} == {True}


def test_e1_extra_is_nonzero_on_a_filled_row_and_reproduced():
    row = engine_rows(synth_state())[2]
    assert row["calc"][LAT]["by_rule"]["total"]["e1_extra"] != 0 and R.reprice(row, 0.5, "total", LAT, CFG)["e1_extra"] == row["calc"][LAT]["by_rule"]["total"]["e1_extra"]


def test_cap_and_stake_mode():
    row = engine_rows(synth_state())[0]
    assert R.reprice(row, 1.5, "total", LAT, CFG, rungs=RUNGS)["stake_mode"] == "repriced"
    assert R.reprice(row, 0.5, "total", LAT, CFG)["stake_mode"] is None  # no rungs given: never guessed from a default ladder (0.5 is a default-ladder value)
    with pytest.raises(ValueError):
        R.reprice(row, 1.5000001, "total", LAT, CFG)
    assert R.reprice(row, 0.5, "total", LAT, CFG, rungs=RUNGS)["stake_mode"] == "rung"
    assert R.reprice(row, 0.75, "total", LAT, CFG, rungs=RUNGS)["stake_mode"] == "repriced"
    assert R.reprice(row, 0.25, "total", LAT, CFG, rungs=(0.1,))["stake_mode"] == "repriced"


def test_core_has_no_io():
    src = (ROOT / "tools" / "osb_reprice.py").read_text()
    for bad in ("open(", "subprocess", "socket", "requests", "time.time", "glob"):
        assert bad not in src
