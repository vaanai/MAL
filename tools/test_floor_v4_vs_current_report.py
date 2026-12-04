"""Tests for tools/floor_v4_vs_current_report.py: small synthetic board / recon fixtures in the real field names (osb_recon.py --peer-book output). No extract exists in these tests."""
from __future__ import annotations

import json
import os
import subprocess
import sys

import pytest

from tools import floor_v4_vs_current_report as R

D1 = "2026-12-01"
SWITCH = "2026-12-01T00:00:00Z"
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def ms(iso):
    return R.parse_iso(iso)


def ptrade(book, seq, entry, exit_, flat, reason="tp_1.5x", stake=0.25):
    return {"tid": "%s-%05d" % (book, seq), "entry_utc": entry, "exit_utc": exit_, "stake_sol": stake, "net_sol_flat": flat, "net_sol_press": flat - 0.001,
            "ret_pct": 100 * flat / stake, "exit_reason": reason, "in_sample": False}


def board(a_trades, c_trades, a_open=(), c_open=(), extra_rows=True):
    def row(bid, trades, opens, stake):
        pd = {}
        for t in trades:
            d = t["exit_utc"][:10]
            pd.setdefault(d, [0, 0.0])
            pd[d][0] += 1
            pd[d][1] += t["net_sol_flat"]
        return {"id": "%s-%s" % (bid, stake), "book": bid, "stake_sol": stake, "trades": trades,
                "open": [{"tid": o[0], "entry_utc": o[1], "stake_sol": stake, "age_h": 1.0} for o in opens], "unpriced_entries": 0,
                "per_day": [{"day": d, "n": v[0], "net_sol_flat": v[1]} for d, v in sorted(pd.items())]}

    def book(bid, trades, opens, start):
        rows = [row(bid, trades, opens, 0.25)]
        if extra_rows:
            rows += [row(bid, [dict(t, stake_sol=s, net_sol_flat=t["net_sol_flat"] * s / 0.25) for t in trades], opens, s) for s in (0.5, 1.0)]
        return {"id": bid, "start_instant_utc": start, "rows": rows}
    return {"schema": "open_sim_board.v1", "generated_utc": "2026-12-02T04:00:00Z", "tape_through_utc": "2026-12-02T03:00:00Z", "board_version": "t",
            "books": [book("osb-a", a_trades, a_open, "2026-11-14T00:00:00Z"), book("osb-ce1", c_trades, c_open, "2026-11-17T00:00:00Z")]}


def mrow(oid, tid, entry, net, peer_tid, peer_dt=0.0, peer_flag="ok", peer_net=0.04, stake=0.75, sim_net=0.05, exit_dt_ms=2000, peer_state="closed", reason="tp_1.5x"):
    return {"order_id": oid, "tid": tid, "entry_utc": entry, "stake_sol": stake, "class": "matched", "reason": "", "exit_reason_live": reason if net is not None else None,
            "net_live_sol": net, "net_sim_sol": sim_net, "exit_dt_ms": exit_dt_ms, "peer_tid": peer_tid, "peer_entry_utc": entry, "peer_exit_utc": None, "peer_state": peer_state,
            "peer_net_flat": peer_net if peer_state == "closed" else None, "peer_net_press": peer_net - 0.001 if peer_state == "closed" else None, "peer_dt_s": peer_dt, "peer_flag": peer_flag}


def srow(tid, entry, reason, peer_tid=None, net=None, peer_net=None, flag="ok"):
    return {"order_id": None, "tid": tid, "entry_utc": entry, "stake_sol": None, "class": "sim_only", "reason": reason, "net_sim_sol": net, "peer_tid": peer_tid,
            "peer_entry_utc": entry if peer_tid else None, "peer_exit_utc": None, "peer_state": "closed" if peer_net is not None else ("open" if peer_tid else None),
            "peer_net_flat": peer_net, "peer_net_press": None if peer_net is None else peer_net - 0.001, "peer_dt_s": 0.0 if peer_tid else None, "peer_flag": flag if peer_tid else "no_peer"}


def recon(rows, book="osb-a", arm="l1-floor-v2", peer="osb-ce1", status="FAIL", as_of="2026-12-02T03:00:00Z", to_utc="2026-12-02T02:00:00Z"):
    return {"schema": "osb_recon.v1", "status": status, "generated_utc": "2026-12-02T03:05:00Z", "book_id": book, "live_arm": arm, "executor_unlisted": 1,
            "extract_as_of_utc": as_of, "window": {"from_utc": "2026-11-11T12:00:00Z", "to_utc": to_utc},
            "peer": {"book_id": peer, "arm": "l1-floor-v2", "flag_counts": {"ok": 2}}, "peer_only": [{"tid": peer + "-00009", "entry_utc": "2026-12-01T22:00:00Z", "exit_utc": None, "state": "open", "net_flat": None, "net_press": None}],
            "host_open_ghosts": [{"order_id": "g1", "entry_utc": "2026-12-01T20:00:00Z", "host_open_until_utc": "2026-12-02T20:00:00Z", "sent": False, "refused_why": "lane_full", "host_exit_row": False}],
            "host_slot_hourly": [{"hour_utc": "2026-12-01T%02d:00:00Z" % h, "ghost_open": 1 if h >= 20 else 0, "filled_open": 1} for h in range(24)], "rows": rows}


def fixture_pre():
    a = [ptrade("osb-a", 1, "2026-11-30T10:00:00Z", "2026-12-01T10:00:00Z", 0.05), ptrade("osb-a", 2, "2026-12-01T11:00:00Z", "2026-12-01T12:00:00Z", -0.02, "time_24h"),
         ptrade("osb-a", 3, "2026-12-01T13:00:00Z", "2026-12-02T01:00:00Z", 0.10)]
    c = [ptrade("osb-ce1", 1, "2026-11-30T10:00:00Z", "2026-12-01T10:00:00Z", 0.04), ptrade("osb-ce1", 2, "2026-12-01T11:00:00Z", "2026-12-01T11:30:00Z", 0.07)]
    rr = [mrow("a1", "osb-a-00001", "2026-11-30T10:00:03Z", 0.10, "osb-ce1-00001", 0.0, "ok", 0.04),
          mrow("a2", "osb-a-00002", "2026-12-01T11:00:03Z", -0.03, "osb-ce1-00002", 3.0, "ambiguous_multi_peer", 0.07, reason="time_24h"),
          mrow("a3", "osb-a-00003", "2026-12-01T13:00:03Z", None, None, None, "no_peer", None, peer_state=None),
          srow("osb-a-00004", "2026-12-01T15:00:00Z", "executor:wallet_floor", "osb-ce1-00003", 0.03, 0.03),
          srow("osb-a-00005", "2026-12-01T18:00:00Z", "executor:stop_file"),
          srow("osb-a-00006", "2026-12-01T19:00:00Z", "unexplained", "osb-ce1-00004"),
          srow("osb-a-00007", "2026-12-01T21:00:00Z", "restart_lockout"),
          srow("osb-a-00008", "2026-12-01T21:30:00Z", "garbage text")]
    return board(a, c, a_open=[("osb-a-00005", "2026-12-01T19:00:00Z")]), rr


def write(tmp, b, rec):
    (tmp / "board.json").write_text(json.dumps(b))
    (tmp / "recon.json").write_text(json.dumps(rec))
    return ["--board", str(tmp / "board.json"), "--recon", str(tmp / "recon.json")]


def run(tmp, base, extra=(), day=D1):
    out = tmp / "out.md"
    rc = R.main(["--day", day, "--out", str(out), "--generated-utc", "2026-12-02T05:00:00Z", *base, *extra])
    return rc, out.read_text()


@pytest.fixture
def fx(tmp_path):
    b, rr = fixture_pre()
    return tmp_path, b, rr


def test_day_boundary_exit_day_booking_and_no_extract(fx):
    tmp, b, rr = fx
    rc, t = run(tmp, write(tmp, b, recon(rr)))
    assert rc == 0
    day_sec = t.split("### Day 2026-12-01")[1].split("### Cumulative")[0]
    line = [l for l in day_sec.splitlines() if l.startswith("| osb-a paper (0.25)")][0]
    assert "| 2 | +0.030000" in line
    assert "cross-check osb-a per_day[2026-12-01] vs summed trades: OK" in t
    assert "Closed on 2026-12-01 (booked on the exit day): 2, total +0.070000" in t  # a1 +0.10 and a2 -0.03, exits derived from board exit + exit_dt_ms
    assert "Opened on 2026-12-01: 2 (still open: 1; closed, ledger net missing: 0; closed, exit instant missing: 0)" in t
    assert "extract is not read" in t
    assert "Same window, not signal-matched" in t and "same window and same signals" not in t


def test_relabelled_matched_set_and_stake_rows(fx):
    tmp, b, rr = fx
    rc, t = run(tmp, write(tmp, b, recon(rr)))
    # day matched set: only a1 has an ok flag (a2 is ambiguous), a1 live +0.10 vs sim +0.05, peer 0.04 at 0.25 -> 0.12 scaled
    m = [l for l in t.splitlines() if l.startswith("- day 2026-12-01, matched set")][0]
    assert "n 1 (closed live trades left out: 1; no peer 1, peer open 0, stake missing 0, main sim net missing 0)" in m and "live minus main sim +0.050000" in m and "peer at the live stake" in m and "+0.120000" in m
    assert "board row 0.5" in t and "board row 1" in t and "x3, linear scaling, impact not modelled" in t
    assert 'stake mix {"0.75": 2}' in t


def test_matched_set_off_rung_stakes_and_per_trade_peer_scaling(fx):
    """real recon: stakes 0.4/0.6/0.75 are not sim rungs so net_sim_sol is None; the old rule dropped every such trade (n 0) and the peer scaling was never mixed-stake"""
    tmp, b, rr = fx
    for r in rr:
        if r.get("order_id") == "a1":
            r.update(stake_sol=0.6, net_sim_sol=None)
        if r.get("order_id") == "a2":
            r.update(stake_sol=0.4, net_sim_sol=None, peer_flag="ok", peer_dt_s=0.0)
    rc, t = run(tmp, write(tmp, b, recon(rr)))
    m = [l for l in t.splitlines() if l.startswith("- day 2026-12-01, matched set")][0]
    assert "n 2 (closed live trades left out: 0; no peer 0, peer open 0, stake missing 0, main sim net missing 0)" in m
    assert "main: recon rung 0, board rung (exact stake) 0, interpolated 2, linear fallback 0" in m and "+0.088000 SOL" in m   # 0.05*0.6/0.25 + (-0.02)*0.4/0.25 (fixture rows are linear)
    assert "osb-ce1 peer at 0.25 +0.110000 SOL" in m and "board rung (exact stake) 0, interpolated 2, linear fallback 0) +0.208000 SOL" in m and "interpolated between the board's impact-priced rows (fees and impact per board)" in m
    assert "live minus main sim -0.018000" in m and "live minus peer at live stake -0.138000" in m


def test_matched_set_exclusion_reasons(fx):
    tmp, b, rr = fx
    for r in rr:
        if r.get("order_id") == "a1":
            r.update(peer_state="open", peer_net_flat=None, peer_net_press=None)
        if r.get("order_id") == "a2":
            r.update(peer_flag="no_peer", peer_tid=None, peer_state=None, peer_net_flat=None)
    rc, t = run(tmp, write(tmp, b, recon(rr)))
    m = [l for l in t.splitlines() if l.startswith("- day 2026-12-01, matched set")][0]
    assert "n 0 (closed live trades left out: 2; no peer 1, peer open 1, stake missing 0, main sim net missing 0)" in m


def test_pairing_comes_from_recon_and_is_printed(fx):
    tmp, b, rr = fx
    rc, t = run(tmp, write(tmp, b, recon(rr)))
    assert "ambiguous_multi_peer (dt 3.0 s)" in t and "osb-ce1-00002" in t
    assert "peer_flag counts" in t and "unmeasured" in t
    assert not hasattr(R, "nearest") and not hasattr(R, "MATCH_WINDOW_S")


def test_skipped_reasons_fixed_list_and_drain_word(fx):
    tmp, b, rr = fx
    rc, t = run(tmp, write(tmp, b, recon(rr)))
    assert "drain_stop 1" in t and "wallet_floor 1" in t and "other 1" in t and "garbage" not in t
    assert R.reason_word("executor:stop_file") == ("executor:stop_file", "drain_stop")
    assert R.reason_word("executor:lane_stop_file")[1] == "drain_stop"
    assert R.reason_word("executor:lane_budget")[1] == "lane_budget"
    assert R.reason_word("executor:committed_loss_stop") == ("executor:committed_loss_stop", "lane_budget")
    assert R.reason_word("executor:entry_drift") == ("executor:entry_drift", "entry_drift")
    assert R.reason_word("executor:weird") == ("executor:other", "other")
    assert R.reason_word("zzz") == ("other", "other")
    assert R.exit_word("tp_1.5x") == "tp_1.5x" and R.exit_word("raw words") == "other" and R.exit_word(None) is None
    row = [l for l in t.splitlines() if l.startswith("| 2026-12-01T15:00:00Z")][0]
    assert "osb-ce1-00003" in row and "flag ok" in row and "+0.030000" in row


def test_ghosts_from_host_open_ghosts_not_recon_unexplained(fx):
    tmp, b, rr = fx
    rc, t = run(tmp, write(tmp, b, recon(rr)))
    sec = t.split("## 4. Host-open ghosts")[1].split("## 5.")[0]
    assert sec.startswith(" (1 open")
    assert "| g1 |" in sec and "executor:lane_full" in sec and "Slot occupancy by UTC hour" in sec and "| 2026-12-01T20:00:00Z | 1 | 1 |" in sec
    assert "Separate class, not host-open ghosts" in sec and "lane_stop_file" in sec
    assert "Rows the host booked in the paper book" not in t
    assert "osb-a-00006" in sec  # the unexplained row is listed under the separate class


def test_malformed_recon_row_is_missing_not_traceback(fx):
    tmp, b, rr = fx
    rr = list(rr) + [{"class": "sim_only", "reason": "unexplained"}]  # no entry_utc
    rc, t = run(tmp, write(tmp, b, recon(rr)))
    assert rc == 2 and "INCOMPLETE" in t and "input malformed" in t
    b2 = json.loads(json.dumps(b))
    b2["books"][0]["rows"][0]["trades"][0].pop("exit_utc")
    rc, t = run(tmp, write(tmp, b2, recon(fixture_pre()[1])))
    assert rc == 2 and "input malformed (KeyError" in t


def test_cumulative_drawdown_and_stats():
    ts = [{"closed": True, "net": n, "entry_ms": i * 1000, "exit_ms": (i + 1) * 1000 * 60, "ret_pct": n * 100, "net_press": None} for i, n in enumerate([0.5, -0.2, -0.4, 0.1, -0.05])]
    st = R.stats(ts)
    assert st["n"] == 5 and st["total"] == pytest.approx(-0.05)
    assert st["max_dd"] == pytest.approx(0.6)
    assert st["win_rate"] == pytest.approx(0.4)
    assert R.stats([])["n"] == 0
    assert R.stats([{"closed": True, "net": -1.0, "entry_ms": 0, "exit_ms": 1000, "ret_pct": -1, "net_press": None}])["max_dd"] == pytest.approx(1.0)
    assert R.scale(st, 3)["total"] == pytest.approx(-0.15)


def test_missing_inputs_exit_nonzero_and_name_which(fx):
    tmp, b, rr = fx
    base = write(tmp, b, recon(rr))
    (tmp / "recon.json").unlink()
    rc, t = run(tmp, base)
    assert rc == 2 and "recon missing" in t
    b2 = json.loads(json.dumps(b))
    b2["books"] = b2["books"][:1]
    rc, t = run(tmp, write(tmp, b2, recon(rr)))
    assert rc == 2 and "board lacks" in t or "no book" in t


def test_closed_ledger_net_missing_label(fx):
    tmp, b, rr = fx
    rr = list(rr)
    rr[1] = dict(mrow("a2", "osb-a-00002", "2026-12-01T11:00:03Z", None, "osb-ce1-00002"), exit_reason_live="tp_1.5x")
    rc, t = run(tmp, write(tmp, b, recon(rr)))
    assert "closed, ledger net missing" in t and "closed, ledger net missing: 1" in t


# ---- post-switch / refusals
def post_fixture():
    c = [ptrade("osb-ce1", 1, "2026-12-01T10:00:00Z", "2026-12-01T12:00:00Z", 0.06), ptrade("osb-ce1", 2, "2026-12-01T13:00:00Z", "2026-12-01T14:00:00Z", -0.01, "time_24h")]
    a = [ptrade("osb-a", 1, "2026-12-01T10:00:00Z", "2026-12-01T12:00:00Z", 0.02)]
    rr = [mrow("v1", "osb-ce1-00001", "2026-12-01T10:00:03Z", 0.15, "osb-a-00001", 0.0, "ok", 0.02, exit_dt_ms=1000),
          srow("osb-ce1-00002", "2026-12-01T16:00:00Z", "executor:lane_full", "osb-a-00002")]
    return board(a, c), recon(rr, book="osb-ce1", arm="l1-floor-v4", peer="osb-a")


def test_post_switch_uses_v4_recon_and_checkpoint(tmp_path):
    b, rec = post_fixture()
    base = write(tmp_path, b, rec)
    rc, t = run(tmp_path, base, ["--switch-utc", SWITCH])
    assert rc == 3 and "baseline MISSING" in t
    rc, t = run(tmp_path, base, ["--switch-utc", SWITCH, "--baseline-sol-per-day", "0.25"])
    assert rc == 0
    assert "l1-floor-v4, post-switch" in t and "Main paper book osb-ce1, peer paper book osb-a" in t
    assert "v4 live closed trades: 1/30" in t and "live v4 +0.150000 SOL/day over 1.000 days; baseline +0.250000" in t
    assert "live v4 (stake mix" in t


def test_post_switch_refuses_wrong_book_or_arm(tmp_path):
    b, rec = post_fixture()
    for patch, word in (({"book_id": "osb-a"}, "recon book_id is 'osb-a', expected osb-ce1"), ({"live_arm": "l1-floor-v2"}, "disagrees"), ({"live_arm": None}, "no usable live_arm"),
                        ({"peer": {"book_id": "osb-ce1"}}, "no peer join for osb-a")):
        rc, t = run(tmp_path, write(tmp_path, b, dict(rec, **patch)), ["--switch-utc", SWITCH])
        assert rc == 2 and "INCOMPLETE" in t and word in t, (patch, t[:300])


def test_switch_utc_arm_cross_check(tmp_path):
    b, rr = fixture_pre()
    # v2 recon but --switch-utc says the day is post-switch: disagreement
    rc, t = run(tmp_path, write(tmp_path, b, recon(rr)), ["--switch-utc", SWITCH])
    assert rc == 2 and "disagrees with --switch-utc" in t
    # v4 recon but no --switch-utc (forgotten): disagreement, not a silent PRE-SWITCH label
    b4, rec4 = post_fixture()
    rc, t = run(tmp_path, write(tmp_path, b4, rec4))
    assert rc == 2 and "disagrees with --switch-utc" in t
    # switch inside the day with one --recon: refused (a switch day needs --recon-v2 and --recon-v4)
    rc, t = run(tmp_path, write(tmp_path, b4, rec4), ["--switch-utc", "2026-12-01T18:00:00Z"])
    assert rc == 2


def test_stale_recon_fails_closed(tmp_path):
    b, rr = fixture_pre()
    for kw in ({"as_of": "2026-12-01T23:00:00Z"}, {"to_utc": "2026-12-01T23:59:00Z"}, {"as_of": "2026-12-02T00:10:00Z"}):
        rc, t = run(tmp_path, write(tmp_path, b, recon(rr, **kw)))
        assert rc == 2 and "recon is stale" in t and "No number was invented" in t, kw
    rc, t = run(tmp_path, write(tmp_path, b, recon(rr, as_of="2026-12-02T00:10:00Z")), ["--lag-s", "300"])
    assert rc == 0


def test_report_labels(fx):
    tmp, b, rr = fx
    rc, t = run(tmp, write(tmp, b, recon(rr)))
    assert "not a gate read" in t and "no book has cleared the promotion gate" in t and "SIM OFF" in t
    assert "linear scaling, impact not modelled" in t and "sha256" in t
    assert "CURRENT report" in t


def test_wrapper_runs_three_days_and_cleans_stale_incomplete(tmp_path):
    b, rr = fixture_pre()
    base = write(tmp_path, b, recon(rr))
    outdir = tmp_path / "p1"
    outdir.mkdir()
    stale = outdir / "FLOOR-v4-vs-current-2026-12-01-INCOMPLETE.md"
    stale.write_text("old")
    env = dict(os.environ, OUTDIR=str(outdir), PY=sys.executable, REPO=REPO)
    p = subprocess.run(["sh", os.path.join(REPO, "scripts/ops/floor-v4-report-daily.sh"), D1, "--board", base[1], "--recon", base[3]], env=env, capture_output=True, text=True)
    assert p.returncode == 0, p.stderr
    assert (outdir / "FLOOR-v4-vs-current-2026-12-01.md").is_file() and not stale.exists()
    names = sorted(x.name for x in outdir.iterdir())
    assert "FLOOR-v4-vs-current-2026-11-30.md" in names or "FLOOR-v4-vs-current-2026-11-30-INCOMPLETE.md" in names
    assert "FLOOR-v4-vs-current-2026-11-29.md" in names or "FLOOR-v4-vs-current-2026-11-29-INCOMPLETE.md" in names
    assert p.stdout.count("CURRENT ") + p.stdout.count("NOT CURRENT") >= 3 and "CURRENT %s" % (outdir / "FLOOR-v4-vs-current-2026-12-01.md") in p.stdout
    assert not [n for n in names if n.startswith(".FLOOR")]
    # a failing day: INCOMPLETE is written, rc is the main day's rc
    (tmp_path / "recon.json").write_text(json.dumps(dict(recon(rr), live_arm="x")))
    p = subprocess.run(["sh", os.path.join(REPO, "scripts/ops/floor-v4-report-daily.sh"), D1, "--board", base[1], "--recon", base[3]], env=env, capture_output=True, text=True)
    assert p.returncode == 2 and (outdir / "FLOOR-v4-vs-current-2026-12-01-INCOMPLETE.md").is_file() and "NOT CURRENT (INCOMPLETE; an older" in p.stdout


# ---- switch day: split at the switch, v2 recon before it, v4 recon after it; drain skips
SW_MID = "2026-12-01T18:00:00Z"


def switch_day_inputs(tmp):
    a = [ptrade("osb-a", 1, "2026-12-01T11:00:00Z", "2026-12-01T12:00:00Z", -0.02, "time_24h"), ptrade("osb-a", 2, "2026-12-01T16:00:00Z", "2026-12-01T17:00:00Z", 0.08),
         ptrade("osb-a", 3, "2026-12-01T20:00:00Z", "2026-12-01T21:00:00Z", 0.01)]
    c = [ptrade("osb-ce1", 1, "2026-12-01T11:00:00Z", "2026-12-01T11:30:00Z", 0.07), ptrade("osb-ce1", 2, "2026-12-01T16:00:00Z", "2026-12-01T16:40:00Z", 0.05),
         ptrade("osb-ce1", 3, "2026-12-01T20:00:00Z", "2026-12-01T22:00:00Z", 0.09)]
    b = board(a, c)
    v2 = recon([mrow("a1", "osb-a-00001", "2026-12-01T11:00:03Z", -0.03, "osb-ce1-00001", 3.0, "ok", 0.07, reason="time_24h"),
                srow("osb-a-00002", "2026-12-01T16:00:00Z", "executor:lane_stop_file", "osb-ce1-00002", 0.08, 0.05),
                srow("osb-a-00009", "2026-12-01T17:00:00Z", "executor:stop_file")], book="osb-a", arm="l1-floor-v2", peer="osb-ce1")
    v4 = recon([mrow("v1", "osb-ce1-00003", "2026-12-01T20:00:03Z", 0.15, "osb-a-00003", 0.0, "ok", 0.01, exit_dt_ms=1000),
                srow("osb-ce1-00004", "2026-12-01T19:00:00Z", "executor:lane_full", "osb-a-00004")], book="osb-ce1", arm="l1-floor-v4", peer="osb-a")
    (tmp / "board.json").write_text(json.dumps(b))
    (tmp / "recon-v2.json").write_text(json.dumps(v2))
    (tmp / "recon-v4.json").write_text(json.dumps(v4))
    return ["--board", str(tmp / "board.json"), "--recon-v2", str(tmp / "recon-v2.json"), "--recon-v4", str(tmp / "recon-v4.json")]


def test_switch_day_is_split_into_two_parts_with_their_own_recon(tmp_path):
    base = switch_day_inputs(tmp_path)
    rc, t = run(tmp_path, base, ["--switch-utc", SW_MID, "--baseline-sol-per-day", "0.25"])
    assert rc == 0, t[:400]
    assert "SWITCH DAY, split at %s" % SW_MID in t
    pa, pb = t.index("## Part A: before the switch (v2)"), t.index("## Part B: from the switch (v4)")
    assert pa < pb
    A, B = t[pa:pb], t[pb:]
    assert "l1-floor-v2, PRE-SWITCH" in A and "Main paper book osb-a, peer paper book osb-ce1" in A and "recon-v2.json" in A and "recon-v4.json" not in A
    assert "l1-floor-v4, post-switch" in B and "Main paper book osb-ce1, peer paper book osb-a" in B and "recon-v4.json" in B and "recon-v2.json" not in B
    assert "### 1. Header" in A and "### 3. Skipped signals" in B
    # the live v2 trade is in part A only; the v4 live trade in part B only
    assert "| a1 |" in A and "| a1 |" not in B and "| v1 |" in B and "| v1 |" not in A
    # drain skips before the switch: both words, would-have outcomes from both paper books
    assert "Drain skips (STOP-file refusals) in this part: 2" in A
    assert "osb-a-00002 +0.080000 SOL" in A and "osb-ce1-00002" in A and "+0.050000" in A
    assert "Drain skips (STOP-file refusals) in this part: 0" in B
    assert "| 2026-12-01T19:00:00Z | executor:lane_full" in B and "| 2026-12-01T19:00:00Z" not in A


def test_switch_day_refuses_a_wrong_recon_for_either_part(tmp_path):
    base = switch_day_inputs(tmp_path)
    # swap: the v4 recon given as the v2 one
    swapped = ["--board", base[1], "--recon-v2", base[5], "--recon-v4", base[3]]
    rc, t = run(tmp_path, swapped, ["--switch-utc", SW_MID])
    assert rc == 2 and "INCOMPLETE" in t and "disagrees" in t
    # stale v2 recon: its as-of is before the switch + lag
    v2 = json.loads((tmp_path / "recon-v2.json").read_text())
    v2["extract_as_of_utc"] = "2026-12-01T17:00:00Z"
    (tmp_path / "recon-v2.json").write_text(json.dumps(v2))
    rc, t = run(tmp_path, base, ["--switch-utc", SW_MID])
    assert rc == 2 and "recon is stale" in t


def test_normal_days_around_the_switch_pick_their_side_with_the_two_flags(tmp_path):
    base = switch_day_inputs(tmp_path)
    rc, t = run(tmp_path, base, ["--switch-utc", "2026-12-02T00:00:00Z"])  # the day is wholly before the switch
    assert rc == 0 and "SWITCH DAY" not in t and "PRE-SWITCH" in t
    rc, t = run(tmp_path, base, ["--switch-utc", "2026-12-01T00:00:00Z", "--baseline-sol-per-day", "0.1"])  # wholly after
    assert rc == 0 and "SWITCH DAY" not in t and "l1-floor-v4, post-switch" in t


def test_drain_day_lane_stop_file_shows_as_drain_skip_with_both_would_haves(tmp_path):
    b, rr = fixture_pre()
    rr = rr + [srow("osb-a-00010", "2026-12-01T20:00:00Z", "executor:lane_stop_file", "osb-ce1-00010", 0.02, 0.04)]
    rc, t = run(tmp_path, write(tmp_path, b, recon(rr)))
    assert rc == 0 and "drain_stop 2" in t and "Drain skips (STOP-file refusals) in this part: 2" in t
    row = [l for l in t.splitlines() if l.startswith("| 2026-12-01T20:00:00Z | executor:lane_stop_file")][0]
    assert "drain_stop" in row and "+0.020000" in row and "+0.040000" in row


# ---- round 3: switch day needs both recon paths; no empty INCOMPLETE file; wrapper DAY parsing
def test_switch_day_without_both_recon_paths_is_incomplete_not_a_default(tmp_path, monkeypatch):
    base = switch_day_inputs(tmp_path)
    # patch the defaults to the fixture files: they must still NOT be used on a switch day
    monkeypatch.setattr(R, "DEFAULT_RECON_PRE", str(tmp_path / "recon-v2.json"))
    monkeypatch.setattr(R, "DEFAULT_RECON_POST", str(tmp_path / "recon-v4.json"))
    for drop in (["--recon-v2", base[3]], ["--recon-v4", base[5]], ["--recon-v2", base[3], "--recon-v4", base[5]]):
        keep = [] if len(drop) == 4 else (["--recon-v4", base[5]] if drop[0] == "--recon-v2" else ["--recon-v2", base[3]])
        rc, t = run(tmp_path, ["--board", base[1]], keep + ["--switch-utc", SW_MID])
        assert rc == 2 and "INCOMPLETE" in t and "both --recon-v2 and --recon-v4 must be given" in t


def test_recon_window_must_cover_the_part_start(tmp_path):
    b, rr = fixture_pre()
    r = recon(rr)
    r["window"] = dict(r["window"], from_utc="2026-12-01T06:00:00Z")
    base = write(tmp_path, b, r)
    rc, t = run(tmp_path, ["--board", base[1], "--recon", base[3]])
    assert rc == 2 and "does not cover the part" in t


def _tool(tmp_path, args):
    out = tmp_path / "o.md"
    p = subprocess.run([sys.executable, "-B", os.path.join(REPO, "tools/floor_v4_vs_current_report.py"), "--out", str(out), *args], capture_output=True, text=True)
    return p, out


def test_tool_early_failures_write_a_reason_never_an_empty_file(tmp_path):
    for args, word in ((["--day", "2026-12-01", "--switch-utc", "2026-12-0XT00:00:00Z"], "bad --day or --switch-utc"),
                       (["--day", "2026-12-01", "--switch-utc", SW_MID, "--recon", "x.json"], "--recon cannot serve a switch day"),
                       (["--day", "2026-12-01", "--no-such-flag"], "argument error"),
                       (["--day", "2026-12-01", "--lag-s", "abc"], "argument error")):
        p, out = _tool(tmp_path, args)
        assert p.returncode == 2 and "Traceback" not in p.stderr, p.stderr
        t = out.read_text()
        assert t and "INCOMPLETE" in t and word in t
        out.unlink()


def test_tool_uncaught_exception_writes_a_reason(tmp_path, monkeypatch):
    out = tmp_path / "o.md"
    monkeypatch.setattr(R, "build", lambda a, n=None: (_ for _ in ()).throw(RuntimeError("boom")))
    rc = R.main(["--day", D1, "--out", str(out)])
    assert rc == 2 and "INCOMPLETE" in out.read_text() and "RuntimeError" in out.read_text()


WRAP = os.path.join(REPO, "scripts/ops/floor-v4-report-daily.sh")


def _wrap(tmp_path, args, **env_over):
    outdir = tmp_path / "p1"
    outdir.mkdir(exist_ok=True)
    env = dict(os.environ, OUTDIR=str(outdir), PY=sys.executable, REPO=REPO)
    env.update(env_over)
    p = subprocess.run(["sh", WRAP, *args], env=env, capture_output=True, text=True)
    return p, outdir


def test_wrapper_flags_without_day_defaults_to_yesterday(tmp_path):
    p, outdir = _wrap(tmp_path, ["--board", str(tmp_path / "none.json"), "--recon", str(tmp_path / "none2.json")])
    names = [x.name for x in outdir.iterdir()]
    assert p.returncode == 2 and "date:" not in p.stderr
    assert len(names) == 3 and all(n.endswith("-INCOMPLETE.md") for n in names)
    assert all((outdir / n).stat().st_size > 0 for n in names)


def test_wrapper_refuses_a_bad_day_with_a_reason_file(tmp_path):
    p, outdir = _wrap(tmp_path, ["2026-13-45", "--recon", "x"])
    files = list(outdir.iterdir())
    assert p.returncode == 2 and len(files) == 1 and "INCOMPLETE" in files[0].name
    assert "valid date" in files[0].read_text()


def test_wrapper_missing_interpreter_and_tool_failure_leave_a_reason(tmp_path):
    p, outdir = _wrap(tmp_path, [D1, "--recon", "x"], PY="/bin/false")
    files = sorted(outdir.iterdir())
    assert p.returncode == 1 and len(files) == 3
    assert all(f.stat().st_size > 0 and "exited 1 before it wrote" in f.read_text() for f in files)
    # a bad --switch-utc through the real tool: the tool's own reason is kept
    (tmp_path / "p2").mkdir()
    p, outdir = _wrap(tmp_path / "p2", [D1, "--switch-utc", "2026-12-0XT00:00:00Z"])
    files = list(outdir.iterdir())
    assert p.returncode == 2 and files and all("bad --day or --switch-utc" in f.read_text() for f in files)


def test_wrapper_rc0_with_no_output_is_not_current(tmp_path):
    # e.g. --help passed through, or any tool run that exits 0 without writing: never replaces a report with an empty file
    outdir = tmp_path / "p1"
    outdir.mkdir()
    good = outdir / f"FLOOR-v4-vs-current-{D1}.md"
    good.write_text("an earlier good report\n")
    p, outdir = _wrap(tmp_path, [D1, "--recon", "x"], PY="/bin/true")
    assert p.returncode == 4 and "CURRENT " + str(good) not in p.stdout
    assert good.read_text() == "an earlier good report\n"
    bad = [f for f in outdir.iterdir() if f.name.endswith("-INCOMPLETE.md")]
    assert len(bad) == 3 and all(f.stat().st_size > 0 and "exited 4 before it wrote" in f.read_text() for f in bad)


def test_v4_take_profit_word_is_a_fixed_word():
    from scripts.research import osb_recon as REC
    assert R.exit_word("tp_1.3x") == "tp_1.3x" and R.exit_word("tp_1.5x") == "tp_1.5x" and R.exit_word("tp_9x") == "other"
    assert REC.xr("tp_1.3x") == "tp_1.3x" and REC.xr("tp_9x") == "other"


def _off_rung(fx, stakes=(0.6, 0.4)):
    tmp, b, rr = fx
    for r in rr:
        if r.get("order_id") == "a1":
            r.update(stake_sol=stakes[0], net_sim_sol=None)
        if r.get("order_id") == "a2":
            r.update(stake_sol=stakes[1], net_sim_sol=None, peer_flag="ok", peer_dt_s=0.0)
    return tmp, b, rr


def test_matched_set_interpolates_non_linear_board_rows_and_falls_back(fx):
    tmp, b, rr = _off_rung(fx)
    # a1 (stake 0.6): main osb-a-00001 0.25 +0.05, 0.5 -> 0.07 (not 0.10), 1.0 -> 0.30 (not 0.20); peer osb-ce1-00001 0.25 +0.04, 0.5 -> 0.06, 1.0 -> 0.20
    for bk, tid, v5, v1 in (("osb-a", "osb-a-00001", 0.07, 0.50), ("osb-ce1", "osb-ce1-00001", 0.06, 0.40)):
        for bb in b["books"]:
            if bb["id"] == bk:
                for row in bb["rows"]:
                    for t in row["trades"]:
                        if t["tid"] == tid and row["stake_sol"] == 0.5:
                            t["net_sol_flat"] = v5
                        if t["tid"] == tid and row["stake_sol"] == 1.0:
                            t["net_sol_flat"] = v1
    # a2 (stake 0.4): its peer trade is missing from the 0.5 row -> peer linear fallback 0.07*1.6
    for bb in b["books"]:
        if bb["id"] == "osb-ce1":
            for row in bb["rows"]:
                if row["stake_sol"] == 0.5:
                    row["trades"] = [t for t in row["trades"] if t["tid"] != "osb-ce1-00002"]
    rc, t = run(tmp, write(tmp, b, recon(rr)))
    m = [l for l in t.splitlines() if l.startswith("- day 2026-12-01, matched set")][0]
    main_a1 = 0.07 + (0.50 - 0.07) * 0.1 / 0.5      # 0.156
    main_a2 = -0.02 + (-0.04 - -0.02) * 0.15 / 0.25  # 0.4 between 0.25 and 0.5 (fixture 0.5 row = -0.04)
    peer_a1 = 0.06 + (0.40 - 0.06) * 0.1 / 0.5       # 0.128
    peer_a2 = 0.07 * 0.4 / 0.25                      # fallback
    assert "main: recon rung 0, board rung (exact stake) 0, interpolated 2, linear fallback 0" in m and "%+.6f SOL; osb-ce1 peer at 0.25" % (main_a1 + main_a2) in m
    assert "board rung (exact stake) 0, interpolated 1, linear fallback 1) %+.6f SOL" % (peer_a1 + peer_a2) in m
    assert abs((main_a1 + main_a2) - 0.088) > 0.01   # differs from the linear value, so a linear fallback would be caught
    t2 = [l for l in t.splitlines() if l.startswith("- test 2")][0]
    assert "main side: recon rung 0, board rung (exact stake) 0, interpolated 2, linear fallback 0; peer side: board rung (exact stake) 0, interpolated 1, linear fallback 1;" in t2   # C2: test-2 line carries main + peer counts


def test_matched_row_without_stake_is_excluded_not_crash(fx):
    tmp, b, rr = fx
    for r in rr:
        if r.get("order_id") == "a1":
            r.update(stake_sol=None, net_sim_sol=None)
    rc, t = run(tmp, write(tmp, b, recon(rr)))
    assert rc == 0
    m = [l for l in t.splitlines() if l.startswith("- day 2026-12-01, matched set")][0]
    assert "stake missing 1" in m


def test_board_row_values_at_the_live_stake_count_as_board_rung(fx):
    tmp, b, rr = _off_rung(fx, stakes=(0.25, 0.5))
    rc, t = run(tmp, write(tmp, b, recon(rr)))
    m = [l for l in t.splitlines() if l.startswith("- day 2026-12-01, matched set")][0]
    assert "n 2 (" in m
    assert "main: recon rung 0, board rung (exact stake) 2, interpolated 0, linear fallback 0" in m
    assert "board rung (exact stake) 2, interpolated 0, linear fallback 0) " in m.split("peer at the live stake")[1]
    t2 = [l for l in t.splitlines() if l.startswith("- test 2")][0]
    assert "main side: recon rung 0, board rung (exact stake) 2, interpolated 0, linear fallback 0; peer side: board rung (exact stake) 2, interpolated 0, linear fallback 0;" in t2
    # a1 at 0.25: main +0.05, peer +0.04; a2 at 0.5: main -0.04, peer +0.14 (fixture 0.5 rows are 2 x the 0.25 value)
    assert "+0.010000 SOL; osb-ce1 peer at 0.25" in m and "+0.180000 SOL; live minus main sim" in m


def test_ghost_table_shows_real_refusal_label_not_double_prefix(fx):
    tmp, b, rr = fx
    r = recon(rr)
    base = r["host_open_ghosts"][0]
    words = ["executor:wallet_floor", "executor:committed_loss_stop", "executor:entry_drift", "lane_budget", "executor:brand_new_word"]
    r["host_open_ghosts"] = [dict(base, order_id="gw%d" % i, refused_why=w) for i, w in enumerate(words)]
    rc, t = run(tmp, write(tmp, b, r))
    sec = t.split("## 4. Host-open ghosts")[1].split("## 5.")[0]
    row = {l.split("|")[1].strip(): l for l in sec.splitlines() if l.startswith("| gw")}
    assert "executor:executor:" not in sec
    assert "| executor:wallet_floor |" in row["gw0"] and "| executor:lane_budget |" in row["gw3"]
    assert R.ghost_word("executor:committed_loss_stop") == R.reason_word("executor:committed_loss_stop")[0]
    assert R.ghost_word("executor:entry_drift") == R.reason_word("executor:entry_drift")[0]
    assert "| executor:other |" in row["gw4"] and R.ghost_word(None) == "-"


# ---- step-back lines (DEC-035 Am.16 install record): test 1 binding, test 2 on the peer matched set
PRE_GOLDEN_MD5 = {"nobase": "ed2162d6fe591aa46c6af38e1cbee1e4", "base": "46b0772b0e5e578b64215e458d935e64"}


def _norm(t, tmp):
    return t.replace(str(tmp), "<TMP>")


def test_pre_switch_output_is_unchanged_golden(tmp_path):
    import hashlib
    b, rr = fixture_pre()
    base = write(tmp_path, b, recon(rr))
    got = {}
    for k, extra in (("nobase", []), ("base", ["--baseline-sol-per-day", "0.25"])):
        rc, t = run(tmp_path, base, extra)
        assert rc == 0
        got[k] = hashlib.md5(_norm(t, tmp_path).encode()).hexdigest()
        assert not [l for l in t.splitlines() if l.startswith(("- test 1 PROXY", "- reference, not test 2"))]
        assert any(l.startswith("- test 2 (live v2 vs osb-a, same window, NOT signal-matched)") for l in t.splitlines())
    assert got == PRE_GOLDEN_MD5


def stepback_fixture(live_days):
    """v4 live trades closing on the given exit days; each live net +0.10, peer osb-a +0.02 (0.25 row), sim +0.05."""
    c, a, rr = [], [], []
    for i, d in enumerate(live_days):
        e, x = "%sT10:00:00Z" % d, "%sT12:00:00Z" % d
        c.append(ptrade("osb-ce1", i + 1, e, x, 0.06))
        a.append(ptrade("osb-a", i + 1, e, x, 0.02))
        rr.append(mrow("v%d" % i, "osb-ce1-%05d" % (i + 1), "%sT10:00:03Z" % d, 0.10, "osb-a-%05d" % (i + 1), 0.0, "ok", 0.02, stake=0.25, sim_net=0.05, exit_dt_ms=1000))
    return board(a, c), recon(rr, book="osb-ce1", arm="l1-floor-v4", peer="osb-a", as_of="2026-12-07T03:00:00Z", to_utc="2026-12-07T02:00:00Z")


STEP_SWITCH = "2026-12-03T16:44:11Z"


def _step(tmp_path, days, day, extra=("--baseline-sol-per-day", "0.25"), switch=STEP_SWITCH):
    b, rec = stepback_fixture(days)
    rec["window"]["from_utc"] = "2026-12-03T00:00:00Z"
    base = write(tmp_path, b, rec)
    return run(tmp_path, base, ["--switch-utc", switch, *extra], day=day)


def test_test1_binding_no_complete_day_yet(tmp_path):
    rc, t = _step(tmp_path, ["2026-12-03"], "2026-12-03", switch="2026-12-03T00:00:00Z")  # not a split day: the recon covers the whole day
    assert rc == 0
    assert "test 1 PROXY: NO COMPLETE DAY yet (from 2026-12-04T00Z); not computable" in t
    assert not [l for l in t.splitlines() if l.startswith("- test 1 PROXY (recon")]
    assert any(l.startswith("- test 1 reference (includes the switch day") for l in t.splitlines())


def test_test1_binding_one_complete_day_excludes_switch_day(tmp_path):
    rc, t = _step(tmp_path, ["2026-12-03", "2026-12-04"], "2026-12-04")
    assert rc == 0
    ln = [l for l in t.splitlines() if l.startswith("- test 1 PROXY")][0]
    assert "n_days 1;" in ln and "NOT the binding numerator" in ln and "lane daily report" in ln and "sum of the lane daily reports' realized SOL after all fees over EVERY complete UTC day from 2026-12-04 to the checkpoint-day start, divided by the number of those days (DEC-035 Am.16 install record)" in ln and "BEFORE the checkpoint day" not in ln and "day before the checkpoint" not in ln and "The omitted failed-buy costs and writeoffs can only raise the proxy; the dropped closed rows can move it either way." in ln and "Leaving out costs" not in ln and "live v4 total +0.100000 SOL (n 1)" in ln and "per day +0.100000 SOL/day" in ln and "baseline +0.250000" in ln and "difference -0.150000" in ln
    ref = [l for l in t.splitlines() if l.startswith("- test 1 reference")][0]
    assert "includes the switch day" in ref


def test_test1_binding_two_days_and_missing_baseline(tmp_path):
    rc, t = _step(tmp_path, ["2026-12-03", "2026-12-04", "2026-12-05"], "2026-12-05")
    ln = [l for l in t.splitlines() if l.startswith("- test 1 PROXY")][0]
    assert "n_days 2;" in ln and "total +0.200000 SOL (n 2)" in ln and "per day +0.100000" in ln
    rc, t = _step(tmp_path, ["2026-12-04"], "2026-12-04", extra=())
    assert rc == 3 and "baseline MISSING" in [l for l in t.splitlines() if l.startswith("- test 1 PROXY")][0]


def test_test2_names_peer_and_prints_matched_set_figures(tmp_path):
    rc, t = _step(tmp_path, ["2026-12-04"], "2026-12-04")
    ln = [l for l in t.splitlines() if l.startswith("- test 2 binding")][0]
    assert "osb-a, the peer book" in ln and "n 1;" in ln and "live v4 total +0.100000 SOL" in ln
    # peer 0.02 at 0.25 and live stake 0.25 -> +0.020000; live minus peer +0.080000
    assert "osb-a at the live stake +0.020000 SOL" in ln and "live minus peer at live stake +0.080000" in ln
    ref = [l for l in t.splitlines() if l.startswith("- reference, not test 2")][0]
    assert "live v4 vs osb-ce1" in ref and "NOT signal-matched" in ref
    assert "live v4 vs osb-ce1 (main)" not in t


def test_proxy_late_recon_window_is_not_computable(tmp_path):
    b, rec = stepback_fixture(["2026-12-05", "2026-12-06"])
    rec["window"]["from_utc"] = "2026-12-05T00:00:00Z"
    base = write(tmp_path, b, rec)
    rc, t = run(tmp_path, base, ["--switch-utc", STEP_SWITCH, "--baseline-sol-per-day", "0.25"], day="2026-12-06")
    ln = [l for l in t.splitlines() if l.startswith("- test 1 PROXY")]
    assert ln == ["- test 1 PROXY: not computable (recon window starts 2026-12-05T00:00:00Z, after the switch 2026-12-03T16:44:11Z)"]
    assert not [l for l in t.splitlines() if l.startswith("- test 1 proxy")]


def test_proxy_counts_dropped_no_net_row(tmp_path):
    b, rec = stepback_fixture(["2026-12-04", "2026-12-05"])
    rec["window"]["from_utc"] = "2026-12-03T00:00:00Z"
    for r in rec["rows"]:
        if r["order_id"] == "v1":
            r["net_live_sol"] = None
    base = write(tmp_path, b, rec)
    rc, t = run(tmp_path, base, ["--switch-utc", STEP_SWITCH, "--baseline-sol-per-day", "0.25"], day="2026-12-05")
    ln = [l for l in t.splitlines() if l.startswith("- test 1 PROXY (")][0]
    assert "(n 1)" in ln and "missing ledger net 1;" in ln and "missing exit instant 0;" in ln and "live_only rows 0" in ln


def test_proxy_excludes_pre_switch_entry_exiting_after_1204(tmp_path):
    b, rec = stepback_fixture(["2026-12-04"])
    rec["window"]["from_utc"] = "2026-12-03T00:00:00Z"
    # a v2-era row entered before the switch whose board exit and recon exit land on 12-04
    b["books"][1]["rows"][0]["trades"].append(ptrade("osb-ce1", 9, "2026-12-03T09:00:00Z", "2026-12-04T03:00:00Z", 0.06))
    b["books"][0]["rows"][0]["trades"].append(ptrade("osb-a", 9, "2026-12-03T09:00:00Z", "2026-12-04T03:00:00Z", 0.02))
    rec["rows"].append(mrow("old", "osb-ce1-00009", "2026-12-03T09:00:03Z", 0.30, "osb-a-00009", 0.0, "ok", 0.02, stake=0.25, exit_dt_ms=1000))
    base = write(tmp_path, b, rec)
    rc, t = run(tmp_path, base, ["--switch-utc", STEP_SWITCH, "--baseline-sol-per-day", "0.25"], day="2026-12-04")
    ln = [l for l in t.splitlines() if l.startswith("- test 1 PROXY (")][0]
    assert "total +0.100000 SOL (n 1)" in ln


def test_since_switch_figures_refused_when_recon_window_starts_after_switch(tmp_path):
    b, rec = stepback_fixture(["2026-12-05", "2026-12-06"])
    rec["window"]["from_utc"] = "2026-12-05T00:00:00Z"  # after the switch 2026-12-03T16:44:11Z, at or before the day start
    base = write(tmp_path, b, rec)
    rc, t = run(tmp_path, base, ["--switch-utc", STEP_SWITCH, "--baseline-sol-per-day", "0.25"], day="2026-12-06")
    sw = "2026-12-03T16:44:11Z"
    lines = t.splitlines()
    assert "- test 2: not computable (recon window starts 2026-12-05T00:00:00Z, after the switch %s)" % sw in lines
    assert not [l for l in lines if l.startswith("- test 2 binding")]
    assert "- reference, not test 2: not computable (recon window starts 2026-12-05T00:00:00Z, after the switch %s)" % sw in lines
    assert any(l.startswith("Cumulative since switch") and "not computable" in l for l in lines)
    assert not [l for l in lines if "matched set" in l and l.startswith("- cumulative")]
    assert not [l for l in lines if l.startswith("| ") and "Cumulative" in l]
    assert any(l.startswith("- v4 live closed trades: not computable") for l in lines)
    assert "- test 1 reference (total since switch): not computable (recon window starts 2026-12-05T00:00:00Z, after the switch %s)" % sw in lines
    assert any(l.startswith("- test 3 (osb-a vs osb-ce1") and "not computable" not in l and "difference" in l for l in lines)
    assert rc == 0
    rc, t = run(tmp_path, base, ["--switch-utc", STEP_SWITCH], day="2026-12-06")
    assert rc == 3


def test_since_switch_figures_computed_when_recon_window_covers_switch(tmp_path):
    rc, t = _step(tmp_path, ["2026-12-04"], "2026-12-04")
    assert "- test 2: not computable" not in t and "Cumulative since switch: not computable" not in t
    assert any(l.startswith("- test 2 binding") for l in t.splitlines())


def test_proxy_refused_when_recon_window_starts_after_switch_before_1204(tmp_path):
    b, rec = stepback_fixture(["2026-12-04"])
    rec["window"]["from_utc"] = "2026-12-03T20:00:00Z"
    b["books"][1]["rows"][0]["trades"].append(ptrade("osb-ce1", 9, "2026-12-03T18:00:00Z", "2026-12-04T06:00:00Z", 0.06))
    base = write(tmp_path, b, rec)
    rc, t = run(tmp_path, base, ["--switch-utc", STEP_SWITCH, "--baseline-sol-per-day", "0.25"], day="2026-12-05")
    lines = t.splitlines()
    ln = [l for l in lines if l.startswith("- test 1 PROXY")]
    assert len(ln) == 1 and "not computable (recon window starts 2026-12-03T20:00:00Z, after the switch 2026-12-03T16:44:11Z)" in ln[0]
    assert "live v4 total" not in ln[0]
    assert any(l.startswith("- test 3 (osb-a vs osb-ce1") and "not computable" not in l for l in lines)


def _near_post(tmp_path, flag, net=-0.02):
    c = [ptrade("osb-ce1", 1, "2026-12-01T10:00:00Z", "2026-12-01T12:00:00Z", 0.06), ptrade("osb-ce1", 2, "2026-12-01T13:00:00Z", "2026-12-01T14:00:00Z", -0.01, "time_24h")]
    a = [ptrade("osb-a", 1, "2026-12-01T10:00:00Z", "2026-12-01T12:00:00Z", 0.02), ptrade("osb-a", 2, "2026-12-01T13:00:03Z", "2026-12-01T14:00:00Z", 0.01)]
    rr = [mrow("v1", "osb-ce1-00001", "2026-12-01T10:00:03Z", 0.15, "osb-a-00001", 0.0, "ok", 0.02, exit_dt_ms=1000),
          mrow("v2", "osb-ce1-00002", "2026-12-01T13:00:00Z", net, "osb-a-00002", 3.0, flag, 0.01, exit_dt_ms=1000, reason="time_24h")]
    base = write(tmp_path, board(a, c), recon(rr, book="osb-ce1", arm="l1-floor-v4", peer="osb-a"))
    rc, t = run(tmp_path, base, ["--switch-utc", SWITCH, "--baseline-sol-per-day", "0.25"])
    assert rc == 0
    L = t.splitlines()
    return t, [l for l in L if l.startswith("- test 2 binding")][0], [l for l in L if l.startswith("- test 2, near-key widened")][0], [l for l in L if l.startswith("- test 2 result")][0]


def test_near_key_row_is_summed_into_the_widened_set_only(tmp_path):
    t, reg, wid, res = _near_post(tmp_path, "near_key")
    assert "registered set (exact pool/trigger key" in reg and "n 1;" in reg and "live v4 total +0.150000 SOL" in reg
    assert "n 2 (exact 1, near-key 1; left out: near_key_ambiguous 0, near_key_after_send 0);" in wid and "live v4 total +0.130000 SOL" in wid  # +0.15 and -0.02
    assert "not tripped" in res
    assert "cumulative, near-key widened set, matched set" in t and "cumulative, registered set (exact pool/trigger key), matched set" in t


def test_either_set_negative_trips_test_2(tmp_path):
    t, reg, wid, res = _near_post(tmp_path, "near_key", net=-0.9)  # registered stays positive, the widened set goes negative
    assert res.startswith("- test 2 result: TRIPPED") and "TRIPPED if EITHER" in res


def test_near_key_ambiguous_and_after_send_are_left_out_and_counted(tmp_path):
    for flag, cnt in (("near_key_ambiguous", "near_key_ambiguous 1, near_key_after_send 0"), ("near_key_after_send", "near_key_ambiguous 0, near_key_after_send 1")):
        (tmp_path / flag).mkdir()
        t, reg, wid, res = _near_post(tmp_path / flag, flag)
        assert "n 1 (exact 1, near-key 0; left out: %s);" % cnt in wid and "live v4 total +0.150000 SOL" in wid
        assert "of which %s" % cnt in t
