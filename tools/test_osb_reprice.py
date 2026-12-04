"""osb_reprice: synthetic fixtures only (rows built by the engine's own price_leg on invented CPMM states; no tape, no real book, no host path)."""
import copy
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


def synth_state(qe=20e9, be=1.0e12, qx_mult=1.15, bx_mult=0.97, ssb=3.0, nearby=2e9):
    """simple CPMM fixture: entry state (Q incl. V), a later exit state where price rose and k did not fall"""
    return {"ref": qe / be, "Qe": {LAT: qe}, "Be": {LAT: be}, "ssb": {LAT: ssb}, "nearby": {LAT: nearby}, "Qx": qe * qx_mult, "Bx": be * bx_mult}


def make_rows(st, stakes=RUNGS, rule="total", prog="pumpswap", cfg=CFG, pid="p1"):
    """per-stake trade rows exactly as ArenaEngine.build_rows writes them (same price_leg call, same keys)"""
    rows = []
    for s in stakes:
        stake = float(round(s * 1e9))
        r = AP.price_leg(prog, stake, st, LAT, cfg, rule)
        calc = {LAT: {"landing_slot": 1, "Qe": st["Qe"][LAT], "Be": st["Be"][LAT], "spot": st["ref"], "ssb": st["ssb"][LAT], "nearby_lamports": st["nearby"][LAT], "Qx": st["Qx"],
                      "Bx": st["Bx"], "by_rule": {rule: {"pnl_nofail": r["pnl"], "filled": r["filled"], "state": r["state"], "strand": r["strand"], "e1_extra": r["e1_extra"],
                                                          "p_press_provisional": r["p"]}}}}
        legs = {rule: {f"flat_{LAT}": {"state": r["state"], "net_lamports": r["flat"]}, f"press_{LAT}": {"state": r["state"], "net_lamports": r["press"]}}}
        rows.append({"kind": "trade", "position_id": pid, "trade_id": f"{pid}-s{int(round(s * 1000))}", "stake_sol": s, "prog": prog, "legs": legs, "calc": calc,
                     "stack": dict(cfg.as_dict(), sps_entry=0.4, sps_exit=0.4)})
    return rows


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
    tr2 = make_rows(synth_state())[0]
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


def test_bonding_row_rungs_bit_for_bit():
    st = {"ref": 30e9 / 1.0e15, "Qe": {LAT: 30e9}, "Be": {LAT: 1.0e15}, "ssb": {LAT: 2.0}, "nearby": {LAT: 1e9}, "Qx": 33e9, "Bx": 0.95e15}
    for row in make_rows(st, prog="pump_bonding"):
        out = R.reprice(row, row["stake_sol"], "total", LAT, CFG)
        assert out["flat"] == row["legs"]["total"][f"flat_{LAT}"]["net_lamports"] and out["state"] == row["legs"]["total"][f"flat_{LAT}"]["state"]


def test_core_has_no_io():
    src = (ROOT / "tools" / "osb_reprice.py").read_text()
    for bad in ("open(", "subprocess", "socket", "requests", "time.time", "glob"):
        assert bad not in src
