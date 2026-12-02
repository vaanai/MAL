"""osb_recon R1 slip fields (QP-RULING-1202-stake-impact-ADD1): synthetic fixtures, hand-computed values. No tape, no real book, no live path. Paper; nothing here says any book makes money.

The landing state is built in LEDGER units by tools.arena_stack.mint_states on a synthetic PumpSwap print list: Qe/Be in lamports / raw tokens and `spot` in lamports per raw token (the scale of
Qe/Be). sim_price, live_price and meta.mark0 are SOL per UI token = ledger spot / 1000."""
import json
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts" / "research"))
import osb_board as B  # noqa: E402
import osb_recon as R  # noqa: E402
from tools import arena_stack as AS  # noqa: E402
from tools import test_osb_board as TB  # noqa: E402
from tools import test_osb_recon as TR  # noqa: E402


def _ledger_state():
    """ten buy prints on one pool (reserves PRE-trade), V = 17.58 SOL, decision slot 105; the 1.9 s landing state and the decision spot, exactly as the ledger's calc["1p9"] holds them"""
    out = AS.mint_states(np.arange(100, 110), np.ones(10, bool), np.full(10, 1e9), np.full(10, 5.0e9), np.linspace(0.5e9, 1.4e9, 10), np.linspace(1.0e12, 0.91e12, 10), 17_580_000_000,
                         np.array([105]), 0.4)
    return float(out["Qe"][1.9][0]), float(out["Be"][1.9][0]), float(out["spot"][0])


QE, BE, SPOT_LEDGER = _ledger_state()  # SPOT_LEDGER: lamports per raw token
REF = SPOT_LEDGER / 1000.0             # SOL per UI token = the unit of sim_price, live_price and mark0 (never written to an output)
FEE_PPM = float(AS.fee_ppm(QE, BE))
FEE = FEE_PPM / 1e6


@pytest.fixture(autouse=True)
def snap_root(tmp_path, monkeypatch):
    monkeypatch.setattr(B, "SNAP_ROOT", str(tmp_path / "snap"))


def pos_of(status=None, mark0=REF, spot=SPOT_LEDGER):
    return {"pid": "p1", "t0": TR.entry_ms(0), "t1": TR.entry_ms(0) + 2 * TR.H, "status": status or {"0.1": "closed", "0.25": "closed"}, "reason": {}, "net": {}, "leg_state": {}, "exit_reason": {},
            "landing": {"Qe": QE, "Be": BE, "v": 17_580_000_000, "mark0": mark0, "spot": spot}}


def tokens_for(stake, over=1.02):
    """live tokens such that the live price is `over` times the sim price at this stake (hand formula)"""
    net = stake * 1e9 * (1 - FEE)
    return int(BE * net / (QE + net) / over)


def metrics(pos, stake=0.25, tokens=None, sim_extra=None):
    o = TR.live_order("p1", 0, stake=stake, fill_tokens_received=tokens if tokens is not None else tokens_for(stake))
    o["order_id"] = "Lp1"
    e = {"order_id": "p1", "pool": "P_p1", "trig_slot": 1000, "trig_ms": 0, "ms": TR.entry_ms(0)}
    sim = {"positions": {"p1": pos}, "stakes": [0.10, 0.25], "tids": {"p1": "t-1"}, "exits": {}, "twin": None}
    sim.update(sim_extra or {})
    return R.pair_metrics(o, e, sim, [], TR.entry_ms(0) + 10 * TR.H)


def hand(stake=0.25):
    """every value from the formulas written out on plain numbers (no osb_recon call); ledger spot / 1000 is the reference in UI units"""
    s = stake * 1e9
    net = s * (1 - FEE)
    tok_sim = BE * net / (QE + net)
    sp = s / (tok_sim * 1000.0)
    tokens = tokens_for(stake)
    lp = s / (tokens * 1000.0)
    ref = SPOT_LEDGER / 1000.0
    p0 = QE / (BE * 1000.0 * (1 - FEE))
    return {"net": net, "slip": (lp / sp - 1) * 100, "drift": (p0 / ref - 1) * 100, "impact": net / (QE + net) * 100, "lvr": (lp / ref - 1) * 100}


def test_fixture_is_in_ledger_units():
    assert 0.001 < SPOT_LEDGER < 0.1 and 0.001 < QE / BE < 0.1  # lamports per raw token: the scale of Qe/Be, not of a UI price (1e-5)
    assert FEE_PPM > 0


def test_each_field_hand_computed_at_025_in_ledger_units():
    h = hand()
    m = metrics(pos_of())
    assert m["class"] == "matched" and m["entry_slip_pp"] == pytest.approx(h["slip"], rel=1e-9) and m["entry_slip_pp"] == pytest.approx(2.0, abs=1e-3)
    assert m["a_lat_tag"] == "1p9" and m["a_rung_src"] == "0.25"
    assert m["a_fee_ppm"] == FEE_PPM
    assert m["a_impact_pp"] == pytest.approx(h["impact"], rel=1e-12)
    assert m["a_drift_pp"] == pytest.approx(h["drift"], rel=1e-12)
    assert m["a_ref_vs_mark0_pp"] == pytest.approx(0.0, abs=1e-9)
    assert m["live_vs_ref_pp"] == pytest.approx(h["lvr"], rel=1e-12)
    # hand drift in ledger units: (Qe / Be) / (spot * (1 - fee)) - 1, a small positive number (a few pp)
    assert m["a_drift_pp"] == pytest.approx(((QE / BE) / (SPOT_LEDGER * (1 - FEE)) - 1) * 100, rel=1e-12)


def test_ref_unit_scale_error_is_caught():
    """the unconverted ledger spot (lamports per raw token read as SOL per UI token) gives drift about -99.9, ref-vs-mark0 +99900, live-vs-ref about -99.9: all three are refused here"""
    m = metrics(pos_of())
    for k in ("a_drift_pp", "a_ref_vs_mark0_pp", "live_vs_ref_pp"):
        assert abs(m[k]) < 20.0, k
    assert abs(m["a_ref_vs_mark0_pp"]) < 1e-6


def test_rung_source_falls_back_to_010_and_a_ref_that_differs_from_mark0_is_a_nonzero_term():
    m = metrics(pos_of(status={"0.1": "closed", "0.25": "engine_excluded"}, mark0=REF / 1.02), stake=0.10)
    assert m["a_rung_src"] == "0.10"
    assert m["a_ref_vs_mark0_pp"] == pytest.approx((1.02 - 1) * 100, rel=1e-9)
    assert m["a_impact_pp"] == pytest.approx(0.1e9 * (1 - FEE) / (QE + 0.1e9 * (1 - FEE)) * 100, rel=1e-12)


def test_the_identity_holds_and_fails_when_the_slip_is_moved():
    pos = pos_of()
    m = metrics(pos)
    assert m["slip_identity_ok"] is True
    h = hand()
    comp = ((1 + h["lvr"] / 100) * (1 - h["impact"] / 100) / (1 + h["drift"] / 100) - 1) * 100  # (1 + slip) = (1 + live_vs_ref)(1 - impact) / (1 + drift)
    assert comp == pytest.approx(m["entry_slip_pp"], rel=1e-9)
    lp = 0.25e9 / (tokens_for(0.25) * 1000.0)
    assert R.slip_fields(pos, 0.25, lp, m["entry_slip_pp"] * (1 + 1e-4) + 1e-4)["slip_identity_ok"] is False
    assert R.slip_fields(pos, 0.25, lp, m["entry_slip_pp"])["slip_identity_ok"] is True


def test_the_identity_is_only_a_code_consistency_check_and_says_so():
    assert "code-consistency" in R.slip_fields.__doc__ and "cannot detect a scale error" in R.slip_fields.__doc__
    # a common scale on ref cancels between live_vs_ref and drift: the identity still holds, which is why the unit test above exists
    pos = pos_of(spot=SPOT_LEDGER / 1000.0)
    lp = 0.25e9 / (tokens_for(0.25) * 1000.0)
    sp = R.sim_price(pos, 0.25)
    assert R.slip_fields(pos, 0.25, lp, (lp / sp - 1) * 100)["slip_identity_ok"] is True


def test_runup_derivation_from_printed_fields_is_the_drift_net_of_the_fee():
    m = metrics(pos_of())
    runup = ((1 + m["a_drift_pp"] / 100) * (1 - m["a_fee_ppm"] / 1e6) - 1) * 100
    assert runup == pytest.approx(((QE / BE) / SPOT_LEDGER - 1) * 100, rel=1e-12)  # fee-free zero-stake price over the decision spot
    assert "runup_pp" in R.slip_fields.__doc__


@pytest.mark.parametrize("stake", [0.10, 0.25, 0.40, 0.75])
def test_identity_holds_across_stakes(stake):
    pos = pos_of()
    lp = R.live_price(TR.live_order("p1", 0, stake=stake, fill_tokens_received=tokens_for(stake)))
    sp = R.sim_price(pos, stake)
    assert R.slip_fields(pos, stake, lp, (lp / sp - 1) * 100)["slip_identity_ok"] is True


def test_zero_stake_term_is_the_limit_of_sim_price():
    pos = pos_of()
    tiny = R.sim_price(pos, 1e-9)
    assert (tiny / REF - 1) * 100 == pytest.approx(R.slip_fields(pos, 0.25, 1e-5, 0.0)["a_drift_pp"], rel=1e-6)


def test_missing_spot_leaves_the_ref_terms_none_not_a_guess():
    pos = pos_of()
    del pos["landing"]["spot"]
    m = metrics(pos)
    assert m["a_drift_pp"] is None and m["a_ref_vs_mark0_pp"] is None and m["live_vs_ref_pp"] is None and m["slip_identity_ok"] is None
    assert m["a_impact_pp"] is not None and m["a_fee_ppm"] == FEE_PPM and m["entry_slip_pp"] is not None


def test_no_sim_price_row_gets_all_keys_none():
    pos = pos_of(status={"0.1": "engine_excluded", "0.25": "engine_excluded"})
    pos["reason"] = {"0.25": "feed_gap_entry"}
    m = metrics(pos)
    assert m["no_sim_price"] is not None and all(m[k] is None for k in R.SLIP_FIELDS)


def test_a_row_priced_by_the_gap_twin_gets_all_fields_none():
    """a gap_in_hold row is priced from the twin's position: not A's own row, so no R1 value (the twin's landing would carry A's tag and rung)"""
    excl = pos_of(status={"0.1": "engine_excluded", "0.25": "engine_excluded"})
    excl["reason"] = {"0.25": "feed_gap"}
    twin_pos = pos_of(status={"0.1": "closed", "0.25": "closed"})
    twin = {"book_id": "B", "positions": {"p1": twin_pos}, "flags": {("p1", "0.25"): {"gap_in_hold": True, "blind_s": 5.0}}}
    m = metrics(excl, sim_extra={"twin": twin})
    assert m["gap_in_hold"] is True and m["no_sim_price"] is None and m["entry_slip_pp"] is not None  # priced, by the twin
    assert all(m[k] is None for k in R.SLIP_FIELDS)
    # control: the same twin position as book A's own row does get the fields
    assert metrics(twin_pos)["a_rung_src"] == "0.25"


def test_latency_twin_mode_gets_all_fields_none():
    pos = pos_of()
    sim_a = {"positions": {"p1": pos_of()}, "stakes": [0.10, 0.25], "tids": {"p1": "t-1"}, "exits": {}, "twin": None, "end_ms": 10, "book_id": "A"}
    lt = R.lt_sim(sim_a, {"positions": {"p1": pos}, "end_ms": 20, "book_id": "A-lt"})
    assert lt["lt"] is True and "lt" not in sim_a  # wiring: the latency-twin sim dict carries the flag, book A's does not
    m = metrics(pos, sim_extra={"lt": True})
    assert m["entry_slip_pp"] is not None and all(m[k] is None for k in R.SLIP_FIELDS)
    assert metrics(pos)["a_lat_tag"] == "1p9"


def test_a_lat_tag_is_the_latency_the_board_passes_to_floor_nov_pnl(tmp_path, monkeypatch):
    seen = []

    def fake_main(argv):
        seen.append(list(argv))
        Path(argv[1]).write_text(json.dumps({"positions": []}))

    monkeypatch.setattr(B.P, "main", fake_main)
    monkeypatch.setattr(B, "snapshot_ledger", lambda run_dir, led: None)
    monkeypatch.setattr(B, "gap_flags", lambda led: ({}, {}))
    B.price_snapshot({"m": {"send_lamports": 160000}}, str(tmp_path), 1)
    assert len(seen) == 1 and seen[0][3] == R.BOARD_LAT_TAG == "1p9"  # argv: ledger, out, rule, lat, ...


def test_outputs_carry_only_the_declared_terms_and_no_forbidden_field(tmp_path):
    """end to end on the existing recon fixtures: the new row keys are exactly SLIP_FIELDS, matched rows only, none is a price or reserve, and no forbidden word or number-shaped state is written"""
    specs, live = TR.ten()
    live.append(TR.live_order("L1", 40))  # live-only
    specs.append(("s1", 41, 1, 0.1))      # sim-only
    rc, out = TR.recon(tmp_path, specs, live)
    assert rc == 0
    res = json.loads((out / "recon.json").read_text())
    base = {"order_id", "tid", "class", "reason", "entry_utc", "stake_sol", "no_rung", "entry_slip_pp", "landing_ms", "landing_k", "exit_reason_host", "exit_reason_live", "exit_reason_sim", "exit_dt_ms",
            "exit_coded", "net_live_sol", "net_sim_sol", "net_live_pp", "net_sim_pp", "net_sim_press_sol", "fees_live_pp", "fees_model_pp", "rent_unreclaimed", "gap_in_hold", "blind_s", "no_sim_price"}
    forbidden = ("price", "reserve", "qe", "be", "mark", "spot", "mint", "sig", "slot", "state", "lamport")
    for r in res["rows"]:
        new = set(r) - base
        if r["class"] == "matched":
            assert new == set(R.SLIP_FIELDS)
        else:
            assert not (set(r) & set(R.SLIP_FIELDS))  # unmatched rows get no new keys
    assert set(R.SLIP_FIELDS) and not any(any(w == k or k.endswith("_" + w) for w in forbidden) for k in R.SLIP_FIELDS)
    for k in R.SLIP_FIELDS:
        assert k.endswith(("_pp", "_ppm", "_tag", "_src", "_ok"))
    assert res["slip_identity"] == {"n_checked": 0, "n_fail": 0}  # the existing fixtures carry no decision spot: terms stay None
    assert "- Slip identity (R1 terms, matched rows): checked 0, failing 0." in (out / "recon.md").read_text()
    for r in res["rows"]:
        if r["class"] == "matched":
            assert isinstance(r["a_fee_ppm"], float) and r["a_lat_tag"] == "1p9" and r["a_rung_src"] == "0.25" and r["slip_identity_ok"] is None
