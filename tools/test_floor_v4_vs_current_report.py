"""Tests for tools/floor_v4_vs_current_report.py: small synthetic board / recon / extract fixtures in the real field names."""
from __future__ import annotations

import json

import pytest

from tools import floor_v4_vs_current_report as R

D1 = "2026-12-01"
H = 3_600_000


def ms(iso):
    return R.parse_iso(iso)


def ptrade(book, seq, entry, exit_, flat, reason="tp_1.5x"):
    return {"tid": "%s-%05d" % (book, seq), "entry_utc": entry, "exit_utc": exit_, "stake_sol": 0.25, "net_sol_flat": flat, "net_sol_press": flat - 0.001,
            "ret_pct": 100 * flat / 0.25, "exit_reason": reason, "in_sample": False}


def board(a_trades, c_trades, a_open=(), c_open=()):
    def book(bid, trades, opens, start):
        pd = {}
        for t in trades:
            d = t["exit_utc"][:10]
            pd.setdefault(d, [0, 0.0])
            pd[d][0] += 1
            pd[d][1] += t["net_sol_flat"]
        return {"id": bid, "start_instant_utc": start, "rows": [{"id": bid + "-0.25", "book": bid, "stake_sol": 0.25, "trades": trades,
                "open": [{"tid": o[0], "entry_utc": o[1], "stake_sol": 0.25, "age_h": 1.0} for o in opens], "unpriced_entries": 0,
                "per_day": [{"day": d, "n": v[0], "net_sol_flat": v[1]} for d, v in sorted(pd.items())]}]}
    return {"schema": "open_sim_board.v1", "generated_utc": "2026-12-02T04:00:00Z", "tape_through_utc": "2026-12-02T03:00:00Z", "board_version": "t",
            "books": [book("osb-a", a_trades, a_open, "2026-11-14T00:00:00Z"), book("osb-ce1", c_trades, c_open, "2026-11-17T00:00:00Z")]}


def order(oid, entry_iso, exit_iso, net_lam, reason="tp_1.5x", stake=750_000_000):
    e, x = ms(entry_iso), (ms(exit_iso) if exit_iso else None)
    r = {"kind": "order", "order_id": oid, "pool": "P" + oid, "sent": True, "decision_ms": e - 3000, "landed_ms": e, "send_ms": e - 2000, "stake_lamports": stake, "stake_sol": 0.25,
         "trig_ms": e - 3500, "trig_slot": 1, "refused_why": None, "refused_kind": None, "led_fees_lamports": 320000}
    if x is not None:
        r.update({"led_close_ms": x, "sell_landed_ms": x, "led_net_lamports": net_lam, "sell_reason_bridge": reason})
    return r


def refused(oid, t_iso, why):
    t = ms(t_iso)
    return {"kind": "order", "order_id": oid, "pool": "P" + oid, "sent": False, "decision_ms": t * 1 + 400, "stake_sol": 0.25, "trig_ms": t - 500, "trig_slot": 2,
            "refused_kind": "entry_refused", "refused_why": why}


def recon_row(tid, entry, cls, reason="", oid=None):
    return {"order_id": oid, "tid": tid, "entry_utc": entry, "stake_sol": 0.75 if oid else None, "class": cls, "reason": reason, "net_sim_sol": None,
            **({"exit_reason_live": "tp_1.5x"} if oid else {})}


def write(tmp, b, rows_recon, xrows, status="FAIL", to_utc="2026-12-02T02:00:00Z"):
    (tmp / "board.json").write_text(json.dumps(b))
    (tmp / "recon.json").write_text(json.dumps({"schema": "osb_recon.v1", "status": status, "generated_utc": "x", "book_id": "osb-a", "executor_unlisted": 1,
                                                 "window": {"from_utc": "2026-11-11T12:00:00Z", "to_utc": to_utc}, "rows": rows_recon}))
    hdr = {"kind": "header", "schema": "osb-live-extract-v1", "arm": "l1-floor-v2", "as_of_ms": ms("2026-12-02T03:00:00Z"), "since_ms": 0, "bot_id": "x"}
    (tmp / "x.jsonl").write_text("\n".join(json.dumps(r) for r in [hdr] + xrows) + "\n")
    return ["--board", str(tmp / "board.json"), "--recon", str(tmp / "recon.json"), "--extract", str(tmp / "x.jsonl")]


def run(tmp, base, extra=()):
    out = tmp / "out.md"
    rc = R.main(["--day", D1, "--out", str(out), "--generated-utc", "2026-12-02T05:00:00Z", *base, *extra])
    return rc, out.read_text()


@pytest.fixture
def fx(tmp_path):
    a = [ptrade("osb-a", 1, "2026-11-30T10:00:00Z", "2026-12-01T10:00:00Z", 0.05), ptrade("osb-a", 2, "2026-12-01T11:00:00Z", "2026-12-01T12:00:00Z", -0.02, "time_24h"),
         ptrade("osb-a", 3, "2026-12-01T13:00:00Z", "2026-12-02T01:00:00Z", 0.10)]
    c = [ptrade("osb-ce1", 1, "2026-11-30T10:00:00Z", "2026-12-01T10:00:00Z", 0.04), ptrade("osb-ce1", 2, "2026-12-01T11:00:00Z", "2026-12-01T11:30:00Z", 0.07),
         ptrade("osb-ce1", 3, "2026-12-01T15:00:03Z", "2026-12-01T16:00:00Z", 0.03)]
    x = [order("a1", "2026-11-30T10:00:03Z", "2026-12-01T10:00:00Z", 100_000_000),
         order("a2", "2026-12-01T11:00:03Z", "2026-12-01T12:00:00Z", -30_000_000, "time_24h"),
         order("a3", "2026-12-01T20:00:03Z", None, 0),
         refused("r1", "2026-12-01T15:00:00Z", "wallet_floor"),
         refused("r2", "2026-12-01T18:00:00Z", "stop_file"),
         refused("r3", "2026-12-01T19:00:00Z", "entry_drift")]
    rr = [recon_row("osb-a-00001", "2026-11-30T10:00:00Z", "matched", oid="a1"), recon_row("osb-a-00002", "2026-12-01T11:00:00Z", "matched", oid="a2"),
          recon_row("osb-a-00004", "2026-12-01T15:00:00Z", "sim_only", "executor:wallet_floor"),
          recon_row("osb-a-00005", "2026-12-01T19:00:00Z", "sim_only", "unexplained"),
          recon_row("osb-a-00006", "2026-12-01T21:00:00Z", "sim_only", "restart_lockout")]
    return tmp_path, board(a, c, a_open=[("osb-a-00005", "2026-12-01T19:00:00Z")]), rr, x


def test_day_boundary_exit_day_booking(fx):
    tmp, b, rr, x = fx
    rc, t = run(tmp, write(tmp, b, rr, x))
    assert rc == 0
    # osb-a-00001 entered 11-30 and exits 12-01 (booked on 12-01); osb-a-00003 exits 12-02 (not on 12-01)
    day_sec = t.split("### Day 2026-12-01")[1].split("### Cumulative")[0]
    line = [l for l in day_sec.splitlines() if l.startswith("| osb-a v2 paper")][0]
    assert "| 2 | +0.030000" in line
    assert "cross-check osb-a per_day[2026-12-01] vs summed trades: OK" in t
    # live: both closed trades exit on 12-01, the open a3 is listed as opened that day only
    assert "Closed on 2026-12-01 (booked on the exit day): 2, total +0.070000" in t
    assert "Opened on 2026-12-01: 2 (of which still open now: 1)" in t


def test_matching_window_and_unmatched(fx):
    tmp, b, rr, x = fx
    rc, t = run(tmp, write(tmp, b, rr, x))
    row15 = [l for l in t.splitlines() if l.startswith("| 2026-12-01T15:00:00Z")][0]
    assert "wallet_floor" in row15 and "live refusal + recon sim_only" in row15
    assert "osb-ce1-00003" in row15  # 3 s away, inside the +-5 s window
    assert "osb-a-00004" in row15 or "no paper entry" in row15
    row18 = [l for l in t.splitlines() if l.startswith("| 2026-12-01T18:00:00Z")][0]
    assert row18.count("no paper entry") == 2  # nothing within 5 s in either book
    assert R.nearest([{"entry_ms": 10_000}], 16_000) is None
    assert R.nearest([{"entry_ms": 10_000}], 15_000)["entry_ms"] == 10_000


def test_drain_reason(fx):
    tmp, b, rr, x = fx
    rc, t = run(tmp, write(tmp, b, rr, x))
    assert "drain_stop 1" in t
    assert R.refusal_word("stop_file") == ("stop_file", "drain_stop")
    assert R.refusal_word("lane_budget_presend")[1] == "lane_budget"
    assert R.refusal_word("committed_loss_stop")[1] == "lane_budget"
    assert R.refusal_word("a3_pause:a3_flags:x") == ("a3_pause", "a3_pause")
    assert R.refusal_word("lane_full")[1] == "max_open"
    assert R.refusal_word("lane_daily_stop")[1] == "daily_stop"


def test_ghost_class_listed_with_live_refusal_joined(fx):
    tmp, b, rr, x = fx
    rc, t = run(tmp, write(tmp, b, rr, x))
    sec = t.split("## 4. Host-only ghosts")[1].split("## 5.")[0]
    assert sec.startswith(" (1)")
    assert "osb-a-00005" in sec and "unexplained" in sec and "open" in sec
    assert "osb-a-00004" not in sec
    # the executor refusal word (entry_drift) shows in section 3 for the same row
    assert "| 2026-12-01T19:00:00Z | entry_drift | live refusal + recon sim_only" in t


def test_cumulative_drawdown_and_stats():
    ts = [{"closed": True, "net": n, "entry_ms": i * 1000, "exit_ms": (i + 1) * 1000 * 60, "ret_pct": n * 100, "net_press": None} for i, n in enumerate([0.5, -0.2, -0.4, 0.1, -0.05])]
    st = R.stats(ts)
    assert st["n"] == 5 and st["total"] == pytest.approx(-0.05)
    assert st["max_dd"] == pytest.approx(0.6)  # curve 0.5, 0.3, -0.1, 0.0, -0.05: peak 0.5 to trough -0.1
    assert st["win_rate"] == pytest.approx(0.4)
    assert R.stats([])["n"] == 0
    # a curve that starts down: the start (0) is the first peak
    assert R.stats([{"closed": True, "net": -1.0, "entry_ms": 0, "exit_ms": 1000, "ret_pct": -1, "net_press": None}])["max_dd"] == pytest.approx(1.0)
    assert R.scale(st, 3)["total"] == pytest.approx(-0.15)


def test_missing_inputs_exit_nonzero_and_name_which(fx):
    tmp, b, rr, x = fx
    base = write(tmp, b, rr, x)
    (tmp / "x.jsonl").unlink()
    rc, t = run(tmp, base)
    assert rc == 2 and "MISSING INPUT: live extract missing" in t
    base = write(tmp, b, rr, x)
    (tmp / "recon.json").unlink()
    rc, t = run(tmp, base)
    assert rc == 2 and "recon missing" in t
    b2 = json.loads(json.dumps(b))
    b2["books"] = b2["books"][:1]
    rc, t = run(tmp, write(tmp, b2, rr, x))
    assert rc == 2 and "no book osb-ce1" in t


def test_post_switch_checkpoint_and_missing_baseline(fx):
    tmp, b, rr, x = fx
    base = write(tmp, b, rr, x)
    rc, t = run(tmp, base, ["--switch-utc", "2026-12-01T00:00:00Z"])
    assert rc == 3 and "baseline MISSING" in t  # report still written, exit non-zero
    rc, t = run(tmp, base, ["--switch-utc", "2026-12-01T00:00:00Z", "--baseline-sol-per-day", "0.25"])
    assert rc == 0
    assert "v4 live closed trades: 1/30" in t  # only a2 entered at or after the switch and closed by day end
    assert "live v4 -0.030000 SOL/day over 1.000 days; baseline +0.250000" in t
    assert "live v4 (0.75)" in t and "PRE-SWITCH" not in t.split("## 6.")[0].split("### Cumulative")[1].splitlines()[0]
    rc, t = run(tmp, base, ["--switch-utc", "2026-12-05T00:00:00Z"])
    assert rc == 0 and "PRE-SWITCH" in t and "n/a (pre-switch)" in t


def test_report_labels(fx):
    tmp, b, rr, x = fx
    rc, t = run(tmp, write(tmp, b, rr, x))
    assert "not a gate read" in t and "no book has cleared the promotion gate" in t and "SIM OFF" in t
    assert "linear scaling, impact not modelled" in t
    assert "sha256" in t
