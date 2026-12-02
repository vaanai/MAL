"""osb_recon R1 slip fields (QP-RULING-1202-stake-impact-ADD1): synthetic fixtures, hand-computed values. No tape, no real book, no live path. Paper; nothing here says any book makes money."""
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts" / "research"))
import osb_board as B  # noqa: E402
import osb_recon as R  # noqa: E402
from tools import test_osb_board as TB  # noqa: E402
from tools import test_osb_recon as TR  # noqa: E402

QE, BE = 18_100_000_000, 1_000_000_000_000  # landing state; fee tier at this state is 9000 ppm (asserted below)
REF = 1.8e-5                                # the decision spot, SOL per UI token (fixture value; never written to an output)
FEE = 0.009
TOKENS = 13_000_000_000                     # live tokens at the 0.25 stake


@pytest.fixture(autouse=True)
def snap_root(tmp_path, monkeypatch):
    monkeypatch.setattr(B, "SNAP_ROOT", str(tmp_path / "snap"))


def pos_of(status=None, mark0=REF, spot=REF):
    return {"pid": "p1", "t0": TR.entry_ms(0), "t1": TR.entry_ms(0) + 2 * TR.H, "status": status or {"0.1": "closed", "0.25": "closed"}, "reason": {}, "net": {}, "leg_state": {}, "exit_reason": {},
            "landing": {"Qe": QE, "Be": BE, "v": 17_600_000_000, "mark0": mark0, "spot": spot}}


def metrics(pos, stake=0.25, tokens=TOKENS):
    o = TR.live_order("p1", 0, stake=stake, fill_tokens_received=tokens)
    o["order_id"] = "Lp1"
    e = {"order_id": "p1", "pool": "P_p1", "trig_slot": 1000, "trig_ms": 0, "ms": TR.entry_ms(0)}
    sim = {"positions": {"p1": pos}, "stakes": [0.10, 0.25], "tids": {"p1": "t-1"}, "exits": {}, "twin": None}
    return R.pair_metrics(o, e, sim, [], TR.entry_ms(0) + 10 * TR.H)


def hand(stake=0.25, tokens=TOKENS):
    """every value from the formulas written out on plain numbers (no osb_recon call)"""
    s = stake * 1e9
    net = s * (1 - FEE)
    tok_sim = BE * net / (QE + net)
    sp = s / (tok_sim * 1000.0)
    lp = s / (tokens * 1000.0)
    p0 = QE / (BE * 1000.0 * (1 - FEE))
    return {"net": net, "slip": (lp / sp - 1) * 100, "drift": (p0 / REF - 1) * 100, "impact": net / (QE + net) * 100, "lvr": (lp / REF - 1) * 100}


def test_fixture_fee_tier_is_the_hand_value():
    assert float(R.AS.fee_ppm(QE, BE)) == 9000.0


def test_each_field_hand_computed_at_025():
    h = hand()
    m = metrics(pos_of())
    assert m["class"] == "matched" and m["entry_slip_pp"] == pytest.approx(h["slip"], rel=1e-12)
    assert m["a_lat_tag"] == "1p9" and m["a_rung_src"] == "0.25"
    assert m["a_fee_ppm"] == 9000.0
    assert m["a_impact_pp"] == pytest.approx(h["impact"], rel=1e-12)
    assert m["a_drift_pp"] == pytest.approx(h["drift"], rel=1e-12)
    assert m["a_ref_vs_mark0_pp"] == 0.0
    assert m["live_vs_ref_pp"] == pytest.approx(h["lvr"], rel=1e-12)
    # spot checks against round numbers worked by hand: impact = 247_750_000 / 18_347_750_000 = 1.35027...%
    assert h["net"] == pytest.approx(247_750_000.0) and m["a_impact_pp"] == pytest.approx(247_750_000 / 18_347_750_000 * 100, rel=1e-12)


def test_rung_source_falls_back_to_010_and_a_ref_that_differs_from_mark0_is_a_nonzero_term():
    m = metrics(pos_of(status={"0.1": "closed", "0.25": "engine_excluded"}, mark0=REF / 1.02), stake=0.10, tokens=5_200_000_000)
    assert m["a_rung_src"] == "0.10"
    assert m["a_ref_vs_mark0_pp"] == pytest.approx((1.02 - 1) * 100, rel=1e-9)
    assert m["a_impact_pp"] == pytest.approx(0.1e9 * (1 - FEE) / (QE + 0.1e9 * (1 - FEE)) * 100, rel=1e-12)


def test_the_identity_holds_and_fails_when_the_slip_is_moved():
    pos = pos_of()
    m = metrics(pos)
    assert m["slip_identity_ok"] is True
    # composition: (1 + slip) = (1 + live_vs_ref) * (1 - impact) / (1 + drift), evaluated by hand
    h = hand()
    comp = ((1 + h["lvr"] / 100) * (1 - h["impact"] / 100) / (1 + h["drift"] / 100) - 1) * 100
    assert comp == pytest.approx(m["entry_slip_pp"], rel=1e-9)
    lp = 0.25e9 / (TOKENS * 1000.0)
    assert R.slip_fields(pos, 0.25, lp, m["entry_slip_pp"] * (1 + 1e-4) + 1e-4)["slip_identity_ok"] is False
    assert R.slip_fields(pos, 0.25, lp, m["entry_slip_pp"])["slip_identity_ok"] is True


@pytest.mark.parametrize("stake,tokens", [(0.10, 5_200_000_000), (0.25, 13_000_000_000), (0.40, 20_000_000_000), (0.75, 40_000_000_000)])
def test_identity_holds_across_stakes(stake, tokens):
    pos = pos_of()
    o = TR.live_order("p1", 0, stake=stake, fill_tokens_received=tokens)
    lp = R.live_price(o)
    sp = R.sim_price(pos, stake)
    f = R.slip_fields(pos, stake, lp, (lp / sp - 1) * 100)
    assert f["slip_identity_ok"] is True


def test_zero_stake_term_is_the_limit_of_sim_price():
    pos = pos_of()
    tiny = R.sim_price(pos, 1e-9)
    assert (tiny / REF - 1) * 100 == pytest.approx(R.slip_fields(pos, 0.25, 1e-5, 0.0)["a_drift_pp"], rel=1e-6)


def test_missing_spot_leaves_the_ref_terms_none_not_a_guess():
    pos = pos_of()
    del pos["landing"]["spot"]
    m = metrics(pos)
    assert m["a_drift_pp"] is None and m["a_ref_vs_mark0_pp"] is None and m["live_vs_ref_pp"] is None and m["slip_identity_ok"] is None
    assert m["a_impact_pp"] is not None and m["a_fee_ppm"] == 9000.0 and m["entry_slip_pp"] is not None


def test_no_sim_price_row_gets_all_keys_none():
    pos = pos_of(status={"0.1": "engine_excluded", "0.25": "engine_excluded"})
    pos["reason"] = {"0.25": "feed_gap_entry"}
    m = metrics(pos)
    assert m["no_sim_price"] is not None and all(m[k] is None for k in R.SLIP_FIELDS)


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
