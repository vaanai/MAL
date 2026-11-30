"""floor_drift_join: synthetic bridge-log and recon fixtures in tmp dirs only (no real log, recon, board, tape). Paper model; nothing here says any book makes money."""
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts" / "ops"))
import floor_drift_join as J  # noqa: E402


def ms(s):
    return int(datetime.fromisoformat(s.replace("Z", "+00:00")).replace(tzinfo=timezone.utc).timestamp() * 1000)


def ref(oid, when, drift=400.0, why="entry_drift", **kw):
    t = ms(when)
    r = {"kind": "entry_refused", "mode": "live", "lane_bot_id": "floor-lane-1", "order_id": oid, "why": why, "reason": why, "ts_ms": t + 40, "decision_ms": t,
         "limit_bps": 300}
    if drift is not None:
        r["drift_bps"] = drift
    return {**r, **kw}


def so(when, flat, press, tid="osb-a-1", reason="unexplained", **kw):
    return {"order_id": None, "tid": tid, "entry_utc": when, "stake_sol": None, "class": "sim_only", "reason": reason, "net_sim_sol": flat, "net_sim_pp": None,
            "net_sim_press_sol": press, **kw}


def write(tmp, refs, rows, window=("2026-11-28T00:00:00Z", "2026-12-05T00:00:00Z"), extra=None):
    bl, rc = tmp / "bridge.jsonl", tmp / "recon.json"
    bl.write_text("".join((x if isinstance(x, str) else json.dumps(x)) + "\n" for x in refs))
    rc.write_text(json.dumps({"window": {"from_utc": window[0], "to_utc": window[1]}, "rows": rows, **(extra or {})}))
    return bl, rc


def _build(bl, rc, tol=J.TOL_S_DEFAULT, since=None, until=None):
    rows, win, meta = J.read_recon(rc)
    return J.build(J.read_refusals(bl), rows, win, tol, since, until, meta)


def test_matched_closed_prices_flat_press_and_own_stake_units(tmp_path):
    bl, rc = write(tmp_path, [ref("o1", "2026-11-30T10:00:03Z", 410.5)], [so("2026-11-30T10:00:01Z", -0.0500, -0.0600)])
    o = _build(bl, rc)
    t = o["total"]
    assert (t["n_refused"], t["n_matched"], t["n_open_or_unvalued"], t["n_unmatched"]) == (1, 1, 0, 0)
    assert t["flat_sol_at_0.25"] == -0.05 and t["press_sol_at_0.25"] == -0.06
    assert round(t["flat_sol_per_1.0_own_stake"], 9) == -0.2 and round(t["press_sol_per_1.0_own_stake"], 9) == -0.24
    assert round(t["flat_sol_at_0.75_DERIVED"], 9) == -0.15  # only under a key that says DERIVED
    assert o["drift_bps"] == {"n": 1, "n_missing": 0, "median": 410.5, "max": 410.5}
    assert "DERIVED" in J.text(o) and o["unlisted"] == []


def test_matched_open_is_counted_open_and_listed_not_priced(tmp_path):
    bl, rc = write(tmp_path, [ref("o1", "2026-11-30T10:00:00Z"), ref("o2", "2026-11-30T11:00:00Z")],
                   [so("2026-11-30T10:00:00Z", None, None, "osb-a-1"), so("2026-11-30T11:00:00Z", 0.03, 0.02, "osb-a-2", reason="executor:entry_drift")])
    o = _build(bl, rc)
    t = o["total"]
    assert (t["n_refused"], t["n_matched"], t["n_open_or_unvalued"], t["n_unmatched"]) == (2, 2, 1, 0)
    assert t["flat_sol_at_0.25"] == 0.03 and t["n_priced_flat"] == 1
    assert [u["status"] for u in o["unlisted"]] == ["open_or_unvalued"]


def test_unmatched_is_listed_never_dropped(tmp_path):
    bl, rc = write(tmp_path, [ref("o1", "2026-11-30T10:00:00Z"), ref("o2", "2026-11-30T12:00:00Z"), ref("o3", "2026-12-20T12:00:00Z")],
                   [so("2026-11-30T10:00:01Z", 0.01, 0.0), so("2026-11-30T12:05:00Z", 0.5, 0.5, "osb-a-9"), so("2026-11-30T12:00:00Z", 0.5, 0.5, "osb-a-8", reason="executor:lane_full")])
    o = _build(bl, rc)
    assert (o["total"]["n_refused"], o["total"]["n_matched"], o["total"]["n_unmatched"]) == (3, 1, 2)  # too far; wrong reason; outside window
    assert {u["order_id"]: u["why"] for u in o["unlisted"]} == {"o2": "no_recon_row", "o3": "outside_recon_window"}
    assert o["total"]["flat_sol_at_0.25"] == 0.01


def test_multiple_days_rows_and_total(tmp_path):
    bl, rc = write(tmp_path, [ref("a", "2026-11-30T23:59:58Z", 100), ref("b", "2026-12-01T00:00:10Z", 300), ref("c", "2026-12-01T09:00:00Z", 500)],
                   [so("2026-11-30T23:59:58Z", 0.04, 0.03, "t1"), so("2026-12-01T00:00:10Z", -0.02, -0.03, "t2"), so("2026-12-01T09:00:00Z", 0.01, 0.0, "t3")])
    o = _build(bl, rc)
    assert list(o["days"]) == ["2026-11-30", "2026-12-01"]
    assert o["days"]["2026-11-30"]["n_refused"] == 1 and o["days"]["2026-12-01"]["n_refused"] == 2
    assert round(o["days"]["2026-12-01"]["flat_sol_at_0.25"], 9) == -0.01
    assert round(o["total"]["flat_sol_at_0.25"], 9) == 0.03 and round(o["total"]["press_sol_per_1.0_own_stake"], 9) == 0.0
    assert o["drift_bps"]["median"] == 300 and o["drift_bps"]["max"] == 500


def test_missing_drift_bps_counted_not_in_median(tmp_path):
    bl, rc = write(tmp_path, [ref("a", "2026-11-30T10:00:00Z", 100), ref("b", "2026-11-30T11:00:00Z", None), ref("c", "2026-11-30T12:00:00Z", 301)],
                   [so("2026-11-30T10:00:00Z", 0.0, 0.0, "t1"), so("2026-11-30T11:00:00Z", 0.0, 0.0, "t2"), so("2026-11-30T12:00:00Z", 0.0, 0.0, "t3")])
    o = _build(bl, rc)
    assert o["total"]["n_refused"] == 3 and o["total"]["n_matched"] == 3
    assert o["drift_bps"] == {"n": 2, "n_missing": 1, "median": 200.5, "max": 301}


def test_other_refusal_reasons_kinds_and_duplicates_ignored(tmp_path):
    refs = [ref("a", "2026-11-30T10:00:00Z"), ref("x", "2026-11-30T10:30:00Z", why="stale_decision"), ref("y", "2026-11-30T10:40:00Z", why="balance_guard"),
            {"kind": "buy_sent", "order_id": "z", "why": "entry_drift"}, "not json", ref("a", "2026-11-30T10:00:00Z")]
    bl, rc = write(tmp_path, refs, [so("2026-11-30T10:00:00Z", 0.01, 0.01)])
    o = _build(bl, rc)
    assert o["total"]["n_refused"] == 1 and o["total"]["n_matched"] == 1


def test_order_id_join_preferred_when_recon_carries_it(tmp_path):
    bl, rc = write(tmp_path, [ref("o1", "2026-11-30T10:00:00Z")], [so("2026-11-30T10:00:00Z", 0.9, 0.9, "near"), so("2026-11-30T09:00:00Z", 0.02, 0.01, "far", order_id="o1")])
    assert _build(bl, rc)["total"]["flat_sol_at_0.25"] == 0.02


def test_since_until_and_ambiguous_flag(tmp_path):
    refs = [ref("a", "2026-11-30T10:00:00Z"), ref("b", "2026-12-01T10:00:00Z")]
    rows = [so("2026-11-30T10:00:00Z", 0.01, 0.01, "t1"), so("2026-11-30T10:00:05Z", 0.07, 0.07, "t2"), so("2026-12-01T10:00:00Z", 0.02, 0.02, "t3")]
    bl, rc = write(tmp_path, refs, rows)
    o = _build(bl, rc, since=ms("2026-11-30T00:00:00Z"), until=ms("2026-12-01T00:00:00Z"))
    assert o["total"]["n_refused"] == 1 and o["total"]["n_ambiguous"] == 1 and o["total"]["flat_sol_at_0.25"] == 0.01
    assert [u["order_id"] for u in o["unlisted"]] == ["a"]  # an ambiguous join is listed


def test_cli_text_json_and_exit_codes(tmp_path, capsys):
    bl, rc = write(tmp_path, [ref("a", "2026-11-30T10:00:00Z")], [so("2026-11-30T10:00:00Z", 0.01, 0.01)])
    assert J.main(["--bridge-log", str(bl), "--recon", str(rc)]) == 0
    assert "TOTAL" in capsys.readouterr().out
    assert J.main(["--bridge-log", str(bl), "--recon", str(rc), "--json", "--since", "2026-11-30T00:00:00Z"]) == 0
    assert json.loads(capsys.readouterr().out)["total"]["n_refused"] == 1
    assert J.main(["--bridge-log", str(tmp_path / "nope"), "--recon", str(rc)]) == 2


def test_n1_wrong_row_7s_away_is_matched_and_gap_shown(tmp_path):
    bl, rc = write(tmp_path, [ref("o1", "2026-11-30T10:00:00Z")], [so("2026-11-30T10:00:07Z", -0.2, -0.2, "other-pool")])
    o = _build(bl, rc)
    assert o["total"]["n_matched"] == 1 and o["total"]["flat_sol_at_0.25"] == -0.2  # the proxy takes it ...
    p = o["pairs"][0]
    assert p["via"] == "time" and p["gap_s"] == 7.0 and p["recon_entry_utc"] == "2026-11-30T10:00:07Z" and p["decision_utc"] == "2026-11-30T10:00:00.000Z"
    assert o["time_gap_s"] == {"n": 1, "median": 7.0, "max": 7.0, "n_via_order_id": 0, "n_via_time": 1}  # ... and says so
    out = J.text(o)
    assert "gap 7.000 s" in out and "max 7.0" in out and "recon entry_utc 2026-11-30T10:00:07Z" in out


def test_n2_crosscheck_counts_and_leftover_unexplained_rows(tmp_path):
    rows = [so("2026-11-30T10:00:00Z", 0.01, 0.01, "t1"), so("2026-11-30T15:00:00Z", 0.05, 0.04, "t-left"), so("2026-11-30T16:00:00Z", 0.1, 0.1, "t-lane", reason="executor:lane_full")]
    bl, rc = write(tmp_path, [ref("o1", "2026-11-30T10:00:00Z"), ref("o2", "2026-11-30T12:00:00Z")], rows, extra={"executor_unlisted": 5})
    o = _build(bl, rc)
    c = o["recon_crosscheck"]
    assert c["recon_executor_unlisted"] == 5 and c["n_refused"] == 2  # a mismatch is shown, not hidden
    assert c["unmatched_unexplained_recon_rows"] == [{"tid": "t-left", "entry_utc": "2026-11-30T15:00:00Z", "net_sim_sol": 0.05}]
    out = J.text(o)
    assert "recon executor_unlisted 5 vs n_refused 2" in out and "leftover unexplained recon row: tid t-left" in out


def test_n3_open_or_unvalued_split_from_recon_or_not_available(tmp_path):
    split = {"unexplained": {"n": 4, "n_valued": 1, "n_open": 1, "n_gap_excluded": 1, "n_other": 1, "n_duplicate": 0}}
    bl, rc = write(tmp_path, [ref("o1", "2026-11-30T10:00:00Z")], [so("2026-11-30T10:00:00Z", None, None)], extra={"missed": {"by_reason": split}})
    o = _build(bl, rc)
    assert o["recon_crosscheck"]["unexplained_split"]["n_gap_excluded"] == 1 and o["total"]["n_open_or_unvalued"] == 1
    assert "open 1 gap_excluded 1 other 1 duplicate 0" in J.text(o) and "open_or_unvalued" in J.text(o)
    bl, rc = write(tmp_path, [ref("o1", "2026-11-30T10:00:00Z")], [so("2026-11-30T10:00:00Z", None, None)])
    o = _build(bl, rc)
    assert o["recon_crosscheck"]["open_or_unvalued_split"] == "split not available in recon" and "split not available in recon" in J.text(o)


def test_refusal_without_timestamp_listed_as_no_ts_under_since_until(tmp_path):
    bl, rc = write(tmp_path, [ref("o1", "2026-11-30T10:00:00Z"), {"kind": "entry_refused", "order_id": "nots", "why": "entry_drift", "drift_bps": 9.0}],
                   [so("2026-11-30T10:00:00Z", 0.01, 0.01)])
    o = _build(bl, rc, since=ms("2026-11-30T00:00:00Z"), until=ms("2026-12-01T00:00:00Z"))
    assert o["total"]["n_refused"] == 2 and o["total"]["n_unmatched"] == 1
    assert [(u["order_id"], u["why"]) for u in o["unlisted"]] == [("nots", "no_ts")]
