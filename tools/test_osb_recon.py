"""osb_recon: book A against a synthetic live extract. Fixtures in tmp dirs only (no tape, no real book, no live path). Paper; nothing here says any book makes money."""
import hashlib
import json
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts" / "research"))
import osb_board as B  # noqa: E402
import osb_recon as R  # noqa: E402
from tools import test_osb_board as TB  # noqa: E402

H = 3_600_000
FIXTURE_STRINGS = ("P_", "M_", "SIGFIX")
T = TB.ms(14, 13)  # first entry; the book starts 2026-11-14T12


@pytest.fixture(autouse=True)
def snap_root(tmp_path, monkeypatch):
    monkeypatch.setattr(B, "SNAP_ROOT", str(tmp_path / "snap"))


def entry_ms(i):
    return T + i * 60_000


def sim_book(tmp, specs, shift=None):
    """specs: [(pid, i, net, stake)]; A's ledger (tp trades at 0.10/0.25) plus its decision rows. shift: {pid: (pool, dms, slot)} moves one entry to another pool / decision instant / trigger slot"""
    rows, dec = [], []
    for pid, i, net, _stake in specs:
        pool, dms, slot = (shift or {}).get(pid, ("P_" + pid, 0, 1000 + i))
        t0 = entry_ms(i) + dms
        rows += TB.tp(pid, t0, net)
        dec.append({"kind": "entry", "ms": t0, "order_id": pid, "pool": pool, "meta": {"mint": "M_" + pid, "signal_slot": slot, "signal_t_recv_ms": t0 - 800}})
        dec.append({"kind": "exit", "ms": t0 + 2 * H, "order_id": pid, "pool": pool, "reason": "tp_1.5x"})
    mp, out = TB.make_book(tmp, "A", rows)
    d = out / "runs" / "0001" / "decisions" / "l1-floor-v2"
    d.mkdir(parents=True)
    (d / "2026-11-14.jsonl").write_text("".join(json.dumps(r) + "\n" for r in dec))
    return mp


def live_order(pid, i, stake=0.10, **kw):
    t0 = entry_ms(i)
    pos_price = None
    o = {"kind": "order", "order_id": "L" + pid, "has_host_entry": True, "pool": "P_" + pid, "trig_slot": 1000 + i, "trig_ms": t0 - 800, "decision_ms": t0, "stake_sol": stake, "mark0": 1e-8,
         "sent": True, "send_ms": t0 + 100, "stake_lamports": int(stake * 1e9), "refused_why": None, "refused_kind": None, "landed_ms": t0 + 1800, "landed_slot": 5, "decision_slot": 1, "buy_failed": False,
         "exit_reason": "tp_1.5x", "exit_ms": t0 + 2 * H, "has_host_exit": True, "sell_send_ms": t0 + 2 * H, "sell_reason_bridge": "tp_1.5x", "sell_landed_ms": t0 + 2 * H + 1800,
         "led_intent_ms": t0 + 100, "led_net_lamports": int(5_000_000 * stake / 0.25), "led_fees_lamports": 160_000, "led_rent_unreclaimed_lamports": 0, "led_close_ev": "exit", "led_close_reason": "tp_1.5x",
         "led_close_ms": t0 + 2 * H, "led_ok_buy": True, "led_estimated_rows": 0, "led_stake_lamports": int(stake * 1e9),
         "fill_spend_lamports": int(stake * 1e9), "fill_tokens_received": None, "fill_price_vs_quote_bps": 10, "fill_tokens_source": "meta", "fill_estimated": False}
    # live tokens chosen so the live price equals A's landing price (slip 0) unless the test moves it
    sp = R.sim_price({"landing": {"Qe": 18_100_000_000, "Be": 1_000_000_000_000}}, stake)
    o["fill_tokens_received"] = int(stake * 1e9 / (sp * 1000.0))
    o.update(kw)
    return o


def slip_tokens(stake, slip_pp):
    sp = R.sim_price({"landing": {"Qe": 18_100_000_000, "Be": 1_000_000_000_000}}, stake)
    return int(stake * 1e9 / (sp * (1 + slip_pp / 100.0) * 1000.0))


def write_extract(d, rows, as_of=TB.END):
    d.mkdir(parents=True, exist_ok=True)
    hdr = {"kind": "header", "schema": R.EXTRACT_SCHEMA, "since_ms": TB.ms(14, 12), "as_of_ms": as_of}
    body = "".join(json.dumps(r) + "\n" for r in [hdr] + rows).encode()
    (d / R.EXTRACT_NAME).write_bytes(body)
    (d / R.META_NAME).write_text(json.dumps({"extract_sha256": hashlib.sha256(body).hexdigest()}))
    return d


def recon(tmp, specs, live_rows, now=TB.END + 60_000, extract_mut=None):
    mp = sim_book(tmp, specs)
    ex = write_extract(tmp / "extract", live_rows)
    out = tmp / "recon"
    rc = R.main(["--extract-dir", str(ex), "--manifest", str(mp), "--out-dir", str(out), "--now-ms", str(now)], roots=(str(tmp),), out_roots=(str(out),))
    return rc, out


def load(out):
    return json.loads((out / "recon.json").read_text())


def by_reason(res):
    return res["counts_by_reason"]


def ten(tmp_extra=()):
    """ten matched, in-band pairs (n = 10 is S1's minimum)"""
    specs = [("m%d" % k, k, 5_000_000, 0.10) for k in range(10)]
    live = [live_order("m%d" % k, k) for k in range(10)]
    return specs, live


def test_each_class_and_reason(tmp_path):
    specs = [("m1", 0, 5_000_000, 0.10), ("s_lock", 1, 1, 0.1), ("s_lock2", 2, 1, 0.1), ("s_down", 3, 1, 0.1), ("s_exec", 4, 1, 0.1), ("s_nl", 5, 1, 0.1),
             ("s_edge", 6, 1, 0.1), ("s_edge11", 7, 1, 0.1), ("s_gap", 8, 1, 0.1), ("s_unx", 9, 1, 0.1), ("s_blk", 10, 1, 0.1)]
    live = [live_order("m1", 0), live_order("L1", 20),  # matched; live-only (no A entry)
            live_order("s_exec", 4, sent=False, refused_why="lane_full", led_ok_buy=False, led_close_ev=None),
            live_order("s_nl", 5, led_ok_buy=False, led_close_ev="writeoff", led_close_reason="buy_expired", led_writeoff="buy_expired", landed_ms=None)]
    t = lambda i: entry_ms(i) - 800
    live += [{"kind": "gap_refusal", "t_ms": entry_ms(1), "pool": "P_s_lock", "trig_slot": 1001, "trig_ms": t(1), "reason": "feed_gap", "gap_kind": "host_down"},
             {"kind": "gap_refusal", "t_ms": entry_ms(2), "pool": "P_s_lock2", "trig_slot": 1002, "trig_ms": t(2), "reason": "pool_blocked_after_restart"},
             {"kind": "restart", "t_ms": entry_ms(3) + 5, "failed": False, "down_from_ms": t(3) - 1000, "down_to_ms": t(3) + 1000, "shadow_complete": True},
             # timing edge: a refusal on the same pool at another slot, exactly 10 s away (inside) and 10.001 s away (outside)
             {"kind": "gap_refusal", "t_ms": 1, "pool": "P_s_edge", "trig_slot": 5, "trig_ms": t(6) + 10_000, "reason": "pool_blocked_after_gap"},
             {"kind": "gap_refusal", "t_ms": 1, "pool": "P_s_edge11", "trig_slot": 5, "trig_ms": t(7) + 10_001, "reason": "pool_blocked_after_gap"},
             {"kind": "gap_refusal", "t_ms": entry_ms(8), "pool": "P_s_gap", "trig_slot": 1008, "trig_ms": t(8), "reason": "feed_gap", "gap_kind": "data_loss"},
             {"kind": "gap_refusal", "t_ms": entry_ms(10), "pool": "P_s_blk", "trig_slot": 1010, "trig_ms": t(10), "reason": "pool_blocked_after_gap"}]
    rc, out = recon(tmp_path, specs, live)
    assert rc == 0
    res = load(out)
    c = by_reason(res)
    assert c == {"live_only:superset_violation": 1, "sim_only:restart_lockout": 2, "sim_only:host_down_no_row": 1, "sim_only:executor:lane_full": 1, "sim_only:buy_not_landed": 1,
                 "sim_only:timing_edge": 1, "sim_only:feed_gap_mismatch": 1, "sim_only:unexplained": 3}
    assert res["counts"] == {"matched": 1, "live_only": 1, "sim_only": 10}
    assert res["h1"]["status"] == "FAIL" and res["h2"]["status"] == "FAIL" and res["status"] == "FAIL"
    # the +-10 s edge: 10.000 s is a timing edge, 10.001 s is not
    unx = {r["tid"] for r in res["rows"] if r["reason"] == "unexplained"}
    assert len(unx) == 3
    assert any(r["class"] == "matched" and r["order_id"] == "Lm1" for r in res["rows"])


def test_feed_gap_mismatch_counts_for_h2_and_host_down_does_not(tmp_path):
    specs = [("a", 0, 1, 0.1), ("b", 1, 1, 0.1)]
    live = [{"kind": "gap_refusal", "t_ms": 1, "pool": "P_a", "trig_slot": 1000, "trig_ms": entry_ms(0) - 800, "reason": "feed_gap", "gap_kind": "host_down"},
            {"kind": "gap_refusal", "t_ms": 1, "pool": "P_b", "trig_slot": 1001, "trig_ms": entry_ms(1) - 800, "reason": "feed_gap", "gap_kind": "data_loss"}]
    _, out = recon(tmp_path, specs, live)
    res = load(out)
    assert by_reason(res) == {"sim_only:feed_gap_mismatch": 1, "sim_only:restart_lockout": 1}
    assert res["h2"]["status"] == "FAIL" and res["h2"]["unexplained_by_day"] == {"2026-11-14": 1}


def test_all_in_band_with_ten_matched_passes(tmp_path):
    specs, live = ten()
    _, out = recon(tmp_path, specs, live)
    res = load(out)
    assert res["counts"]["matched"] == 10
    assert [res[k]["status"] for k in ("h1", "h2", "h3", "s1", "s2", "s3", "s4")] == ["PASS"] * 7 and res["status"] == "PASS"
    assert abs(res["s1"]["median_slip_pp"]) < 1e-3 and res["s4"]["p50_ms"] == 1800


def test_insufficient_below_ten(tmp_path):
    specs, live = ten()
    _, out = recon(tmp_path, specs[:9], live[:9])
    res = load(out)
    assert res["s1"]["status"] == "INSUFFICIENT" and res["status"] == "INSUFFICIENT" and res["h1"]["status"] == "PASS"


@pytest.mark.parametrize("mut,band_key", [
    (lambda o: o.update(fill_tokens_received=slip_tokens(0.10, 6.0)), "s1"),          # median slip +6 pp
    (lambda o: o.update(led_net_lamports=-5_000_000), "s2"),                        # live net -5 pp vs sim +2 pp, every trade
    (lambda o: o.update(landed_ms=o["decision_ms"] + 3500), "s4"),                    # p50 3.5 s
    (lambda o: o.update(led_rent_unreclaimed_lamports=2_039_280), "s3"),              # unreclaimed rent
    (lambda o: o.update(exit_reason="time_24h"), "h3"),                               # exit reason differs, uncoded
])
def test_band_fail(tmp_path, mut, band_key):
    specs, live = ten()
    for o in live:
        mut(o)
    _, out = recon(tmp_path, specs, live)
    res = load(out)
    assert res[band_key]["status"] == "FAIL" and res["status"] == "FAIL"


def test_s1_beyond_8pp_count(tmp_path):
    specs, live = ten()
    for o in live[:3]:
        o["fill_tokens_received"] = slip_tokens(0.10, 12.0)
    _, out = recon(tmp_path, specs, live)
    assert load(out)["s1"]["status"] == "FAIL" and load(out)["s1"]["n_beyond"] == 3


def test_h3_coded_exception_host_down_at_take_profit(tmp_path):
    specs, live = ten()
    o = live[0]
    o.update(has_host_exit=False, exit_reason=None, sell_reason_bridge="time_stop_backstop", led_close_reason="time_stop_backstop", exit_ms=None)
    live.append({"kind": "restart", "t_ms": 1, "failed": False, "down_from_ms": entry_ms(0) + H, "down_to_ms": entry_ms(0) + 3 * H, "shadow_complete": False})
    _, out = recon(tmp_path, specs, live)
    res = load(out)
    assert res["h3"]["n_coded"] == 1 and res["h3"]["status"] == "PASS"


def test_no_rung_left_out_of_s1_s2(tmp_path):
    specs, live = ten()
    for o in live[:2]:  # two 0.03 trades: A has no 0.03 rung
        o.update(stake_lamports=30_000_000, led_stake_lamports=30_000_000, stake_sol=0.03)
    _, out = recon(tmp_path, specs, live)
    res = load(out)
    assert res["counts"]["matched"] == 10 and res["s1"]["n"] == 8 and res["s1"]["status"] == "INSUFFICIENT"
    assert sum(1 for r in res["rows"] if r.get("no_rung")) == 2 and res["discordance"]["no_rung"] == 2


def test_live_failure_wilson_and_not_pooled(tmp_path):
    assert R.wilson(0, 0) == (None, None)
    lo, hi = R.wilson(3, 20)
    assert 0.05 < lo < 0.15 < hi < 0.4
    specs, live = ten()
    live.append(live_order("m0", 0, order_id="Lx", pool="P_zz", trig_ms=entry_ms(40), led_ok_buy=False, led_close_ev="writeoff", landed_ms=None))
    _, out = recon(tmp_path, specs, live)
    lf = load(out)["live_failure"]
    assert lf["n_sent"] == 11 and lf["n_not_filled"] == 1 and lf["flat_fail_assumed"] == 0.15 and "not combined" in lf["note"]


def test_output_allow_list_and_stdout(tmp_path, capsys):
    specs, live = ten()
    live.append({"kind": "gap_refusal", "t_ms": 1, "pool": "P_zzz", "trig_slot": 1, "trig_ms": 1, "reason": "feed_gap", "gap_kind": "host_down"})
    live.append(live_order("odd", 30, sent=False, refused_why="stale_slot_price_X!", led_ok_buy=False))  # an unlisted refusal word
    live.append(live_order("odd2", 31))
    _, out = recon(tmp_path, specs + [("odd", 30, 1, 0.1)], live)
    text = (out / "recon.json").read_text() + (out / "recon.md").read_text() + capsys.readouterr().out
    for s in FIXTURE_STRINGS:
        assert s not in text
    res = load(out)
    allowed = {"order_id", "tid", "class", "reason", "entry_utc", "stake_sol", "no_rung", "entry_slip_pp", "landing_ms", "landing_k", "exit_reason_host", "exit_reason_live", "exit_reason_sim", "exit_dt_ms", "exit_coded",
               "net_live_sol", "net_sim_sol", "net_live_pp", "net_sim_pp", "net_sim_press_sol", "fees_live_pp", "fees_model_pp", "rent_unreclaimed", "gap_in_hold", "blind_s", "no_sim_price"} | set(R.SLIP_FIELDS)
    assert all(set(r) <= allowed for r in res["rows"])
    assert res["executor_unlisted"] == 1 and not any(r["reason"].startswith("executor:") for r in res["rows"])  # an unlisted word is never an explained reason
    assert "|" in (out / "recon.md").read_text()


def test_refusals(tmp_path):
    specs, live = ten()
    mp = sim_book(tmp_path, specs)
    ex = write_extract(tmp_path / "extract", live)
    out = tmp_path / "recon"
    base = ["--manifest", str(mp), "--now-ms", str(TB.END)]
    kw = dict(roots=(str(tmp_path),), out_roots=(str(out),))
    assert R.main(["--extract-dir", "/data2/mal/scratch/floor-open-sim/live-extract", "--out-dir", str(out), *base], **kw) == 2  # a real root under pytest
    assert R.main(["--extract-dir", str(ex), "--out-dir", "/data2/mal/scratch/floor-open-sim/recon", *base], **kw) == 2
    assert R.main(["--extract-dir", str(ex), "--out-dir", str(tmp_path / "elsewhere"), *base], **kw) == 2  # outside the out roots
    (ex / R.EXTRACT_NAME).write_bytes((ex / R.EXTRACT_NAME).read_bytes() + b"\n{}\n")
    assert R.main(["--extract-dir", str(ex), "--out-dir", str(out), *base], **kw) == 2  # the meta sha256 does not match
    ex2 = write_extract(tmp_path / "extract2", live)
    body = (ex2 / R.EXTRACT_NAME).read_text().replace(R.EXTRACT_SCHEMA, "other")
    (ex2 / R.EXTRACT_NAME).write_text(body)
    (ex2 / R.META_NAME).write_text(json.dumps({"extract_sha256": hashlib.sha256(body.encode()).hexdigest()}))
    assert R.main(["--extract-dir", str(ex2), "--out-dir", str(out), *base], **kw) == 2  # another schema
    assert not (out / "recon.json").exists()


def test_lock_is_held_refuses(tmp_path):
    import fcntl
    specs, live = ten()
    mp = sim_book(tmp_path, specs)
    ex = write_extract(tmp_path / "extract", live)
    out = tmp_path / "recon"
    out.mkdir()
    with open(out / ".osb-recon.lock", "a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        assert R.main(["--extract-dir", str(ex), "--manifest", str(mp), "--out-dir", str(out), "--now-ms", str(TB.END)], roots=(str(tmp_path),), out_roots=(str(out),)) == 2


def test_atomic_outputs_no_tmp(tmp_path):
    specs, live = ten()
    _, out = recon(tmp_path, specs, live)
    assert sorted(p for p in os.listdir(out) if not p.startswith(".")) == ["recon.json", "recon.md"]
    assert not [p for p in os.listdir(out) if ".tmp" in p]


# ------------------------------------------------------------------------------------------------------------------------------ review round 2
ID58 = "7xKXtg2CW87d97TXJSDpbD5jBkheTqA83TZRuJosgAsU"  # an id-shaped (base58, 44 characters) fixture string


def texts(out, capsys):
    so = capsys.readouterr()
    return (out / "recon.json").read_text() + (out / "recon.md").read_text() + so.out + so.err


def test_id_in_exit_reason_latched_and_refusal_word_never_reach_any_output(tmp_path, capsys):
    specs, live = ten()
    live[0].update(sell_reason_bridge="tp_" + ID58, led_close_reason="tp_" + ID58, exit_reason="tp_" + ID58)
    live[1].update(sell_reason_bridge="pool_gone_" + ID58)
    live.append(live_order("x1", 40, sent=False, refused_why="latched:" + ID58, led_ok_buy=False))
    live.append(live_order("x2", 41, sent=False, refused_why="who_" + ID58, led_ok_buy=False))
    _, out = recon(tmp_path, specs + [("x1", 40, 1, 0.1), ("x2", 41, 1, 0.1)], live)
    text = texts(out, capsys)
    assert ID58 not in text and ID58[:20] not in text and ID58.lower()[:20] not in text
    res = load(out)
    reasons = res["counts_by_reason"]
    assert reasons["sim_only:executor:latched"] == 1 and reasons["sim_only:unexplained"] == 1 and res["executor_unlisted"] == 1
    assert {r["exit_reason_live"] for r in res["rows"] if r.get("exit_reason_live")} >= {"other"}


def test_write_time_rule_refuses_an_id_and_names_the_field_not_the_value(capsys):
    res = {"rows": [{"order_id": "0123456789abcdef", "reason": "x", "exit_reason_live": "tp_" + ID58}], "book_id": "A"}
    with pytest.raises(R.Refusal) as e:
        R.check_output(res, "")
    assert "rows[].exit_reason_live" in str(e.value) and "id-shaped" in str(e.value) and ID58 not in str(e.value)
    with pytest.raises(R.Refusal) as e2:
        R.check_output({"rows": [{"order_id": "0123456789abcdef", "reason": "pool_gone_" + ID58}]}, "")
    assert "forbidden word" in str(e2.value) and ID58 not in str(e2.value)
    with pytest.raises(R.Refusal) as e3:
        R.check_output({"rows": [{"order_id": ID58}]}, "")  # an id in the order id field itself
    assert ID58 not in str(e3.value)
    with pytest.raises(R.Refusal):
        R.check_output({"rows": []}, "| x | " + "a" * 16 + " |")  # a hex run in the md
    R.check_output({"rows": [{"order_id": "0123456789abcdef"}]}, "| 0123456789abcdef | x |")  # our own 16-hex order id is fine


def test_a_refusal_in_main_prints_no_value(tmp_path, capsys, monkeypatch):
    specs, live = ten()
    monkeypatch.setattr(R, "xr", lambda raw: raw)  # break the mapping on purpose: the write-time rule must still hold
    live[0].update(sell_reason_bridge="tp_" + ID58, led_close_reason="tp_" + ID58)
    rc, out = recon(tmp_path, specs, live)
    so = capsys.readouterr()
    assert rc == 2 and ID58 not in so.out + so.err and "id-shaped" in so.err and not (out / "recon.json").exists()


def test_b1_unsent_host_entry_without_sim_entry_is_live_only(tmp_path):
    specs, live = ten()
    live.append(live_order("u1", 50, sent=False, refused_why="lane_full", led_ok_buy=False))
    _, out = recon(tmp_path, specs, live)
    res = load(out)
    assert res["counts_by_reason"] == {"live_only:superset_violation": 1} and res["h1"]["status"] == "FAIL"
    assert res["live_failure"]["n_sent"] == 10  # an unsent order is not a send


def test_b2_executor_allow_list(tmp_path):
    words = {"a3_pause:burst": "executor:a3_pause", "lane_budget_stop": "executor:lane_budget", "lane_daily_stop": "executor:lane_daily_stop", "weird_word": "unexplained", "other": "unexplained"}
    specs = [("w%d" % i, i, 1, 0.1) for i in range(len(words))]
    live = [live_order("w%d" % i, i, sent=False, refused_why=w, led_ok_buy=False) for i, w in enumerate(words)]
    _, out = recon(tmp_path, specs, live)
    res = load(out)
    got = sorted(r["reason"] for r in res["rows"])
    assert got == sorted(words.values()) and res["executor_unlisted"] == 2 and res["h2"]["status"] == "FAIL"


def test_b2b_committed_loss_stop_and_entry_drift_are_listed_words(tmp_path):
    words = {"committed_loss_stop": "executor:committed_loss_stop", "entry_drift": "executor:entry_drift"}
    specs = [("c%d" % i, i, 1, 0.1) for i in range(len(words))]
    live = [live_order("c%d" % i, i, sent=False, refused_why=w, led_ok_buy=False) for i, w in enumerate(words)]
    _, out = recon(tmp_path, specs, live)
    res = load(out)
    assert sorted(r["reason"] for r in res["rows"]) == sorted(words.values())
    assert res["counts_by_reason"] == {"sim_only:executor:committed_loss_stop": 1, "sim_only:executor:entry_drift": 1}
    assert res["executor_unlisted"] == 0 and res["h2"]["status"] != "FAIL"


def test_b2c_near_miss_words_stay_unexplained(tmp_path):
    words = ["committed_loss", "entry_drift_x", "drift"]
    specs = [("m%d" % i, i, 1, 0.1) for i in range(len(words))]
    live = [live_order("m%d" % i, i, sent=False, refused_why=w, led_ok_buy=False) for i, w in enumerate(words)]
    _, out = recon(tmp_path, specs, live)
    res = load(out)
    assert res["counts_by_reason"] == {"sim_only:unexplained": 3} and res["executor_unlisted"] == 3 and res["h2"]["status"] == "FAIL"


def test_b3_buy_not_landed_needs_positive_evidence(tmp_path):
    specs = [("n%d" % i, i, 1, 0.1) for i in range(4)]
    base = dict(led_ok_buy=False, led_close_ev=None, landed_ms=None)
    live = [live_order("n0", 0, buy_failed=True, **base),                                           # a bridge buy_failed row
            live_order("n1", 1, led_writeoff="not_sent", **base),                                   # a ledger writeoff not_sent
            live_order("n2", 2, **base),                                                            # no evidence at all
            live_order("n3", 3, led_writeoff="buy_expired", led_ok_buy=False, led_close_ev=None)]   # a buy_landed row exists (landed_ms set)
    _, out = recon(tmp_path, specs, live)
    assert load(out)["counts_by_reason"] == {"sim_only:buy_not_landed": 2, "sim_only:unexplained": 2}


def test_b4_nearby_feed_gap_is_never_a_timing_edge(tmp_path):
    specs = [("g1", 0, 1, 0.1)]
    live = [{"kind": "gap_refusal", "t_ms": 1, "pool": "P_g1", "trig_slot": 7, "trig_ms": entry_ms(0) - 800 + 5_000, "reason": "feed_gap", "gap_kind": "data_loss"},
            {"kind": "gap_refusal", "t_ms": 1, "pool": "P_g1", "trig_slot": 8, "trig_ms": entry_ms(0) - 800 + 6_000, "reason": "pool_blocked_after_gap"}]
    _, out = recon(tmp_path, specs, live)
    assert load(out)["counts_by_reason"] == {"sim_only:feed_gap_mismatch": 1}


def test_c_s4_landing_step_test(tmp_path):
    assert (R.S4_K_P50, R.S4_K_P90) == (5, 8)
    specs, live = ten()
    for o in live:
        o["landed_slot"] = o["decision_slot"] + 6  # 6 steps: ms fine (1.8 s), steps above p50 <= 5
    _, out = recon(tmp_path, specs, live)
    res = load(out)
    assert res["s4"]["status"] == "FAIL" and res["s4"]["landing_k_p50"] == 6 and "slot" not in json.dumps(res).lower()
    specs, live = ten()
    for o in live:
        o["landed_slot"] = None
    _, out2 = recon(tmp_path / "again", specs, live) if (tmp_path / "again").mkdir() is None else (None, None)
    assert load(out2)["s4"]["status"] == "INSUFFICIENT"


def test_d_exit_reason_rules(tmp_path):
    def h3(mut, n=10):
        d = tmp_path / ("d%d" % len(list(tmp_path.iterdir())))
        d.mkdir()
        specs, live = ten()
        mut(live[0])
        _, out = recon(d, specs, live)
        return load(out)["h3"]

    assert h3(lambda o: None)["n_mismatch_uncoded"] == 0
    assert h3(lambda o: o.update(sell_reason_bridge="time_stop_backstop", led_close_reason="time_stop_backstop"))["n_mismatch_uncoded"] == 1  # host row exists: not coded
    assert h3(lambda o: o.update(sell_reason_bridge=None, led_close_reason=None))["n_mismatch_uncoded"] == 1  # a missing reason on a closed live trade
    assert h3(lambda o: o.update(sell_reason_bridge="tp_1.5x", exit_reason="time_24h"))["n_mismatch_uncoded"] == 1  # host row differs from the executor's sell
    assert h3(lambda o: o.update(led_close_ev=None, sell_landed_ms=None, led_net_lamports=None, led_close_ms=None))["n_mismatch_uncoded"] == 1  # live open, sim closed > 1 h ago
    assert h3(lambda o: o.update(sell_reason_bridge="x" * 5))["n_mismatch_uncoded"] == 1  # an unknown word is a plain difference, shown as other


def test_d_coded_exception_exactness(tmp_path):
    specs, live = ten()
    o = live[0]
    o.update(has_host_exit=False, exit_reason=None, sell_reason_bridge="time_stop", led_close_reason="time_stop")
    live.append({"kind": "restart", "t_ms": 1, "failed": False, "down_from_ms": entry_ms(0) + H, "down_to_ms": entry_ms(0) + 3 * H})
    _, out = recon(tmp_path, specs, live)
    assert load(out)["h3"]["n_coded"] == 0 and load(out)["h3"]["status"] == "FAIL"  # only time_stop_backstop is coded
    o.update(sell_reason_bridge="time_stop_backstop", led_close_reason="time_stop_backstop")
    live[-1]["failed"] = True  # a failed restart row is no down span
    _, out2 = recon(tmp_path / "x", specs, live) if (tmp_path / "x").mkdir() is None else (None, None)
    assert load(out2)["h3"]["status"] == "FAIL"


def test_e_rolling_set_only_last_seven_days():
    old = [{"_t": 1_000 + i, "no_rung": False, "entry_slip_pp": 0.0, "net_live_pp": 1.0, "net_sim_pp": 1.0, "net_live_sol": 0.0, "net_sim_sol": 0.0, "stake_sol": 0.1, "fees_live_pp": 0.3, "fees_model_pp": 0.32,
            "rent_unreclaimed": 0, "landing_ms": 1800, "landing_k": 4, "_h3": "ok"} for i in range(12)]
    extras = {"executor_unlisted": 0, "duplicate_keys": 0}
    bands, status = R.evaluate([], old, 1_000 + 8 * R.DAY_MS, extras)
    assert bands["s1"]["status"] == "INSUFFICIENT" and bands["s4"]["status"] == "INSUFFICIENT" and status == "INSUFFICIENT"
    bands2, status2 = R.evaluate([], old, 1_000 + 6 * R.DAY_MS, extras)
    assert bands2["s1"]["status"] == "PASS" and status2 == "PASS"


def test_e_s3_gating_and_rent():
    base = {"_t": 5, "no_rung": False, "entry_slip_pp": 0.0, "net_live_pp": 1.0, "net_sim_pp": 1.0, "net_live_sol": 0.0, "net_sim_sol": 0.0, "stake_sol": 0.1, "fees_live_pp": 0.3, "fees_model_pp": 0.32,
            "rent_unreclaimed": 0, "landing_ms": 1800, "landing_k": 4, "_h3": "ok"}
    extras = {"executor_unlisted": 0, "duplicate_keys": 0}
    assert R.evaluate([], [dict(base)], 10, extras)[0]["s3"]["status"] == "INSUFFICIENT"  # one fee row never decides the mean
    assert R.evaluate([], [dict(base, rent_unreclaimed=1)], 10, extras)[0]["s3"]["status"] == "FAIL"  # rent above 0 fails at any n
    many = [dict(base, fees_live_pp=1.0) for _ in range(10)]
    assert R.evaluate([], many, 10, extras)[0]["s3"]["status"] == "FAIL"  # mean excess 0.68 pp > 0.5


def test_f_duplicate_live_order_on_one_sim_entry_is_live_only(tmp_path):
    specs, live = ten()
    live.append(live_order("m0", 0, order_id="Ldup"))
    _, out = recon(tmp_path, specs, live)
    res = load(out)
    assert res["counts"]["matched"] == 10 and res["counts_by_reason"] == {"live_only:duplicate_key": 1} and res["h1"]["status"] == "FAIL"


@pytest.mark.parametrize("bad", ["meta_list", "header_not_dict", "stake_string", "order_no_id", "row_not_object"])
def test_f_malformed_extract_is_a_counted_refusal(tmp_path, capsys, bad):
    specs, live = ten()
    mp = sim_book(tmp_path, specs)
    ex = tmp_path / "extract"
    write_extract(ex, live)
    rows = [json.loads(x) for x in (ex / R.EXTRACT_NAME).read_text().splitlines()]
    if bad == "stake_string":
        rows[1]["stake_lamports"] = "100"
    elif bad == "order_no_id":
        rows[1].pop("order_id")
    elif bad == "row_not_object":
        rows.append(["x"])
    elif bad == "header_not_dict":
        rows[0] = "h"
    body = "".join(json.dumps(r) + "\n" for r in rows).encode()
    (ex / R.EXTRACT_NAME).write_bytes(body)
    meta = [1] if bad == "meta_list" else {"extract_sha256": hashlib.sha256(body).hexdigest()}
    (ex / R.META_NAME).write_text(json.dumps(meta))
    out = tmp_path / "recon"
    rc = R.main(["--extract-dir", str(ex), "--manifest", str(mp), "--out-dir", str(out), "--now-ms", str(TB.END)], roots=(str(tmp_path),), out_roots=(str(out),))
    err = capsys.readouterr().err
    assert rc == 2 and "Traceback" not in err and "refused" in err


def test_f_sell_failure_rate_is_separate(tmp_path):
    specs, live = ten()
    live[0]["sell_failed"] = True
    _, out = recon(tmp_path, specs, live)
    sells = load(out)["live_failure"]["sells"]
    assert sells["n_sent"] == 10 and sells["n_failed"] == 1 and sells["wilson95_hi"] is not None


# ------------------------------------------------------------------------------------------------------------------------------ follow-up: the gap-in-hold twin (QP ruling Q4) and the #1378 minors
GAP_PIDS = ("g0", "g1", "g2")


def twin_world(tmp, gap_reasons=None, twin_over=None, twin_rows_mut=None, write_twin=True, a_md5="a" * 32, t_md5="a" * 32, a_excl_real=False):
    """A = 7 plain tp trades + 3 strict-excluded (feed_gap) trades; the twin prices the 3 through their holes (gap_in_hold, blind_s, gap_count, gap_holes) unless gap_reasons says it still excludes them.
    -> (A manifest path, twin manifest path | None, live rows)"""
    plain = [("m%d" % k, k, 5_000_000, 0.10) for k in range(7)]
    gaps = [(pid, 7 + j, 5_000_000, 0.10) for j, pid in enumerate(GAP_PIDS)]
    specs = plain + gaps
    mp = sim_book(tmp, specs)
    a_rows = []
    for pid, i, net, _ in plain:
        a_rows += TB.tp(pid, entry_ms(i), net)
    for pid, i, net, _ in gaps:
        a_rows += TB.excluded(pid, entry_ms(i))
        if a_excl_real:  # the strict excluded row as the engine writes it: with its decision instants (the twin prices the same decisions)
            for r in a_rows:
                if r["kind"] == "excluded" and r["position_id"] == pid:
                    r["decision_ms"] = {"entry": entry_ms(i), "exit": entry_ms(i) + 2 * 3_600_000}
    out_a = Path(json.loads(mp.read_text())["out_root"])
    (out_a / "runs" / "0001" / "ledger" / "l1-floor-v2" / "trades-x.jsonl").write_text("\n".join(json.dumps(r) for r in a_rows) + "\n")
    if a_md5:
        (out_a / "decisions.md5").write_text(a_md5 + "\n")
    tmp_path = None
    if write_twin:
        t_rows = []
        for pid, i, net, _ in plain:
            t_rows += TB.tp(pid, entry_ms(i), net)
        for j, (pid, i, net, _) in enumerate(gaps):
            why = (gap_reasons or {}).get(pid)
            if why:
                t_rows += [TB.op(pid, entry_ms(i))] + [{"kind": "excluded", "position_id": pid, "stake_sol": s, "exclusion_reason": why} for s in (0.10, 0.25)]
            else:
                rows = TB.tp(pid, entry_ms(i), net)
                for r in rows:
                    if r["kind"] == "trade":
                        r.update(gap_in_hold=True, blind_s=120.0 + j, gap_count=1, gap_holes=[[entry_ms(i) + 3_600_000, entry_ms(i) + 3_700_000]])
                t_rows += rows
        if twin_rows_mut:
            twin_rows_mut(t_rows)
        over = {"twin_of": "A", "gap_exclusion": "hold"}
        over.update(twin_over or {})
        tm, tout = TB.make_book(tmp, "B", t_rows, **over)
        if t_md5:
            (tout / "decisions.md5").write_text(t_md5 + "\n")
        tmp_path = tm
    live = [live_order(pid, i) for pid, i, _, _ in specs]
    return mp, tmp_path, live


def run_twin(tmp, mp, tm, live, extra_meta=None):
    ex = write_extract(tmp / "extract", live)
    if extra_meta is not None:
        meta = json.loads((ex / R.META_NAME).read_text())
        meta.update(extra_meta)
        (ex / R.META_NAME).write_text(json.dumps(meta))
    out = tmp / "recon"
    argv = ["--extract-dir", str(ex), "--manifest", str(mp), "--out-dir", str(out), "--now-ms", str(TB.END + 60_000)]
    if tm is not None:
        argv += ["--twin-manifest", str(tm)]
    rc = R.main(argv, roots=(str(tmp),), out_roots=(str(out),))
    return rc, out


def rows_by_oid(res):
    return {r["order_id"]: r for r in res["rows"] if r.get("order_id")}


def test_twin_prices_gap_trades_flags_them_and_s1_s2_include_them(tmp_path):
    mp, tm, live = twin_world(tmp_path)
    rc, out = run_twin(tmp_path, mp, tm, live)
    assert rc == 0
    res = load(out)
    rows = rows_by_oid(res)
    for j, pid in enumerate(GAP_PIDS):
        r = rows["L" + pid]
        assert r["class"] == "matched" and r["gap_in_hold"] is True and r["blind_s"] == 120.0 + j and r["no_sim_price"] is None
        assert r["entry_slip_pp"] is not None and r["net_sim_sol"] is not None
    assert rows["Lm0"]["gap_in_hold"] is False and rows["Lm0"]["blind_s"] is None and rows["Lm0"]["no_sim_price"] is None
    assert res["s1"]["n"] == 10 and res["s2"]["n"] == 10
    assert res["s2"]["by_flag"]["flagged"]["n"] == 3 and res["s2"]["by_flag"]["unflagged"]["n"] == 7
    assert res["s2"]["by_flag"]["flagged"]["median_diff_pp"] is not None and res["s2"]["by_flag"]["flagged"]["sum_live_sol"] > 0
    assert res["gap_in_hold_n"] == 3 and res["no_sim_price_counts"] == {"gap_entry": 0, "gap_exit": 0, "missing_v": 0, "other": 0} and res["twin_book_id"] == "B"
    md = (out / "recon.md").read_text()
    assert "S2 by flag" in md and "flagged n 3" in md and "unflagged n 7" in md


def test_without_twin_a_gap_excluded_trade_is_no_sim_price_other_and_outside_s1_s2(tmp_path):
    mp, _, live = twin_world(tmp_path, write_twin=False)
    rc, out = run_twin(tmp_path, mp, None, live)
    assert rc == 0
    res = load(out)
    rows = rows_by_oid(res)
    for pid in GAP_PIDS:
        r = rows["L" + pid]
        assert r["class"] == "matched" and r["no_sim_price"] == "other" and r["gap_in_hold"] is False and r["entry_slip_pp"] is None and r["net_sim_sol"] is None
    assert res["no_sim_price_counts"]["other"] == 3 and res["twin_book_id"] is None
    assert res["s1"]["n"] == 7 and res["s1"]["status"] == "INSUFFICIENT" and res["s2"]["by_flag"]["flagged"]["n"] == 0
    assert res["counts"] == {"matched": 10, "live_only": 0, "sim_only": 0}  # as before: a matched row without a sim figure


def test_trades_still_excluded_in_the_twin_carry_the_fixed_word(tmp_path):
    mp, tm, live = twin_world(tmp_path, gap_reasons={"g0": "feed_gap_entry", "g1": "feed_gap_exit", "g2": "missing_v"})
    rc, out = run_twin(tmp_path, mp, tm, live)
    assert rc == 0
    res = load(out)
    rows = rows_by_oid(res)
    assert [rows["L" + p]["no_sim_price"] for p in GAP_PIDS] == ["gap_entry", "gap_exit", "missing_v"]  # the twin's own reason decides, mapped to the fixed list
    assert all(rows["L" + p]["gap_in_hold"] is False and rows["L" + p]["entry_slip_pp"] is None for p in GAP_PIDS)
    assert res["s1"]["n"] == 7 and res["s2"]["n"] == 7 and res["s2"]["by_flag"]["flagged"]["n"] == 0
    assert sum(res["no_sim_price_counts"].values()) == 3 and res["no_sim_price_counts"]["gap_entry"] == 1 and res["no_sim_price_counts"]["gap_exit"] == 1 and res["no_sim_price_counts"]["missing_v"] == 1


def test_missing_v_and_an_unknown_word_map_into_the_fixed_list():
    assert [R.no_sim_word(x) for x in ("feed_gap_entry", "feed_gap_exit", "missing_v", "missing_v_at_exit", "guard_ref_missing", "feed_gap", None, "pool_gone_" + ID58)] == [
        "gap_entry", "gap_exit", "missing_v", "missing_v", "other", "other", "other", "other"]


def test_live_tp_inside_a_sim_hole_is_the_coded_case_and_outside_it_is_a_mismatch(tmp_path):
    def sim_time_stop(rows):  # the twin was blind in the hole: it exits on time, not on the take-profit
        for r in rows:
            if r["kind"] == "trade" and r["position_id"] == "g0":
                r["exit_reason"] = "time_24h"
    mp, tm, live = twin_world(tmp_path, twin_rows_mut=sim_time_stop)
    for o in live:  # the live host's take-profit instant: inside the hole [t0+3.6e6, t0+3.7e6] for g0
        if o["order_id"] == "Lg0":
            o.update(exit_ms=entry_ms(7) + 3_650_000)
    rc, out = run_twin(tmp_path, mp, tm, live)
    assert rc == 0
    res = load(out)
    r = rows_by_oid(res)["Lg0"]
    assert r["reason"] == "tp_in_sim_gap" and r["exit_coded"] is True
    assert res["h3"]["n_tp_in_sim_gap"] == 1 and res["h3"]["n_mismatch_uncoded"] == 0 and res["h3"]["status"] == "PASS"
    # outside every hole: a plain mismatch, H3 fails
    (tmp_path / "y").mkdir()
    mp2, tm2, live2 = twin_world(tmp_path / "y", twin_rows_mut=sim_time_stop)
    for o in live2:
        if o["order_id"] == "Lg0":
            o.update(exit_ms=entry_ms(7) + 5_000_000)
    rc3, out3 = run_twin(tmp_path / "y", mp2, tm2, live2)
    res3 = load(out3)
    assert res3["h3"]["status"] == "FAIL" and res3["h3"]["n_tp_in_sim_gap"] == 0 and rows_by_oid(res3)["Lg0"]["reason"] == ""


def test_twin_refusals_name_no_value(tmp_path, capsys):
    cases = [dict(twin_over={"twin_of": "Z"}), dict(twin_over={"gap_exclusion": "on"}), dict(a_md5="aaaa", t_md5="bbbb")]
    for n, kw in enumerate(cases):
        d = tmp_path / ("c%d" % n)
        d.mkdir()
        mp, tm, live = twin_world(d, **kw)
        rc, _ = run_twin(d, mp, tm, live)
        err = capsys.readouterr().err
        assert rc == 2 and err.startswith("osb_recon: refused:")
        assert "aaaa" not in err and "bbbb" not in err and "P_" not in err and "M_" not in err


def test_twin_decisions_md5_file_no_file_and_mixed(tmp_path, capsys):
    import osb_follow as OF
    # files on both sides, equal: ok; files that differ: refused
    (tmp_path / "f").mkdir()
    mp, tm, live = twin_world(tmp_path / "f")
    assert run_twin(tmp_path / "f", mp, tm, live)[0] == 0
    (tmp_path / "fd").mkdir()
    mp, tm, live = twin_world(tmp_path / "fd", t_md5="b" * 32)
    assert run_twin(tmp_path / "fd", mp, tm, live)[0] == 2 and "differs" in capsys.readouterr().err
    # no file on either side: each side is computed from its rows; equal decisions: ok, never written
    (tmp_path / "n").mkdir()
    mp, tm, live = twin_world(tmp_path / "n", a_md5=None, t_md5=None, a_excl_real=True)
    assert run_twin(tmp_path / "n", mp, tm, live)[0] == 0
    assert not (Path(json.loads(mp.read_text())["out_root"]) / "decisions.md5").exists()
    # no file, rows that differ (A's excluded rows carry no decision instants here): refused
    (tmp_path / "nd").mkdir()
    mp, tm, live = twin_world(tmp_path / "nd", a_md5=None, t_md5=None)
    assert run_twin(tmp_path / "nd", mp, tm, live)[0] == 2 and "differs" in capsys.readouterr().err
    # mixed: A has no file, the twin has the file with A's computed value
    (tmp_path / "m").mkdir()
    mp, tm, live = twin_world(tmp_path / "m", a_md5=None, t_md5=None, a_excl_real=True)
    (Path(json.loads(tm.read_text())["out_root"]) / "decisions.md5").write_text(OF.book_decisions_md5(json.loads(mp.read_text())["out_root"]) + "\n")
    assert run_twin(tmp_path / "m", mp, tm, live)[0] == 0
    # a side whose rows cannot be read (no file, no book link): refused
    (tmp_path / "u").mkdir()
    mp, tm, live = twin_world(tmp_path / "u", a_md5=None, t_md5=None, a_excl_real=True)
    (Path(json.loads(mp.read_text())["out_root"]) / "book").unlink()
    assert run_twin(tmp_path / "u", mp, tm, live)[0] == 2


@pytest.mark.parametrize("over,key", [({"send_lamports": 1}, "send_lamports"), ({"stakes_sol": [0.10]}, "stakes_sol"), ({"rule_overrides": {"TP": 1.6}}, "rule_overrides"), ({"host": "hostv2"}, "host")])
def test_twin_manifest_must_equal_a_except_the_allowed_keys(tmp_path, capsys, over, key):
    mp, tm, live = twin_world(tmp_path, twin_over=over)
    rc, _ = run_twin(tmp_path, mp, tm, live)
    err = capsys.readouterr().err
    assert rc == 2 and ("key " + key in err or "refused" in err)


def test_twin_may_differ_in_title_and_start_keys(tmp_path):
    mp, tm, live = twin_world(tmp_path, twin_over={"title": "another title", "seed_from_hour": "2026-11-04T00"})
    assert run_twin(tmp_path, mp, tm, live)[0] == 0


def test_twin_priced_trade_without_the_flag_is_no_sim_price_other_not_clean(tmp_path):
    def drop(rows):
        for r in rows:
            if r["kind"] == "trade" and r["position_id"] == "g1":
                r.pop("gap_in_hold")
            if r["kind"] == "trade" and r["position_id"] == "g2":
                r["gap_in_hold"] = False
    mp, tm, live = twin_world(tmp_path, twin_rows_mut=drop)
    rc, out = run_twin(tmp_path, mp, tm, live)
    res = load(out)
    rows = rows_by_oid(res)
    assert rc == 0 and rows["Lg1"]["no_sim_price"] == "other" and rows["Lg2"]["no_sim_price"] == "other" and rows["Lg0"]["gap_in_hold"] is True
    assert rows["Lg1"]["gap_in_hold"] is False and rows["Lg1"]["entry_slip_pp"] is None and rows["Lg1"]["net_sim_sol"] is None
    assert res["s2"]["by_flag"]["flagged"]["n"] == 1 and res["s2"]["by_flag"]["unflagged"]["n"] == 7


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), -1.0])
def test_blind_s_must_be_finite_and_non_negative(tmp_path, capsys, bad):
    def mut(rows):
        for r in rows:
            if r["kind"] == "trade" and r["position_id"] == "g0":
                r["blind_s"] = bad
    mp, tm, live = twin_world(tmp_path, twin_rows_mut=mut)
    rc, _ = run_twin(tmp_path, mp, tm, live)
    assert rc == 2 and "blind_s" in capsys.readouterr().err


def _tp_world(tmp, sim_reason="time_24h", live_mut=None, hole=None):
    def mut(rows):
        for r in rows:
            if r["kind"] == "trade" and r["position_id"] == "g0":
                r["exit_reason"] = sim_reason
                if hole is not None:
                    r["gap_holes"] = [hole]
    mp, tm, live = twin_world(tmp, twin_rows_mut=mut)
    for o in live:
        if o["order_id"] == "Lg0":
            o.update(exit_ms=entry_ms(7) + 3_650_000)
            if live_mut:
                o.update(live_mut)
    rc, out = run_twin(tmp, mp, tm, live)
    assert rc == 0
    return load(out)


@pytest.mark.parametrize("n,kw,coded", [
    (0, {}, True),
    (1, {"sim_reason": "time_stop"}, False),                          # the twin's exit is not time_24h
    (2, {"live_mut": {"exit_reason": "time_stop"}}, False),           # host exit reason is not the take-profit
    (3, {"live_mut": {"has_host_exit": False}}, False),               # no host exit row: no fallback to the sell landing
    (4, {"live_mut": {"sell_reason_bridge": "time_stop_backstop", "led_close_reason": "time_stop_backstop"}}, False),  # the executor did not sell on the take-profit
    (5, {"hole": [0, 1]}, False),                                     # the hole is outside the trade's hold
    (6, {"hole": [entry_ms(7) - 10, entry_ms(7) + 3_700_000]}, False),  # starts before the entry decision
])
def test_tp_in_sim_gap_needs_every_condition(tmp_path, n, kw, coded):
    res = _tp_world(tmp_path, **kw)
    r = rows_by_oid(res)["Lg0"]
    assert (r["reason"] == "tp_in_sim_gap") is coded
    assert res["h3"]["n_tp_in_sim_gap"] == (1 if coded else 0)
    if coded:
        assert res["h3"]["status"] == "PASS"
    assert "tp_in_sim_gap): %d" % (1 if coded else 0) in (tmp_path / "recon" / "recon.md").read_text()


def test_a_twin_that_is_book_a_itself_is_refused(tmp_path, capsys):
    mp, _, live = twin_world(tmp_path, write_twin=False)
    rc, _ = run_twin(tmp_path, mp, mp, live)
    assert rc == 2 and "refused" in capsys.readouterr().err


def test_twin_outputs_and_stdio_carry_no_forbidden_string(tmp_path, capsys):
    mp, tm, live = twin_world(tmp_path)
    rc, out = run_twin(tmp_path, mp, tm, live)
    assert rc == 0
    text = texts(out, capsys)
    low = text.lower()
    for s in FIXTURE_STRINGS:
        assert s not in text
    for w in B.FORBIDDEN:
        assert w not in low.replace("no_sim_price", "")  # the owner-visible field name itself is the only allowed 'price'
    for k in ("gap_in_hold", "blind_s", "no_sim_price"):
        assert k in text


def test_dropped_bridge_only_goes_to_json_and_md_and_defaults_to_zero(tmp_path):
    mp, _, live = twin_world(tmp_path, write_twin=False)
    rc, out = run_twin(tmp_path, mp, None, live)
    assert load(out)["dropped_bridge_only"] == 0 and "dropped from the extract (not ours): 0" in (out / "recon.md").read_text()
    (tmp_path / "z").mkdir()
    mp2, _, live2 = twin_world(tmp_path / "z", write_twin=False)
    rc, out2 = run_twin(tmp_path / "z", mp2, None, live2, extra_meta={"stats": {"dropped_bridge_only": 3}})
    assert load(out2)["dropped_bridge_only"] == 3 and "dropped from the extract (not ours): 3" in (out2 / "recon.md").read_text()


def test_check_output_has_no_dead_loop():
    import inspect
    assert "pass" not in inspect.getsource(R.check_output).replace("password", "")


# ---------------------------------------------------------------------------------------------------- QP ruling 2026-11-14, point 1: all refusal rows per key
def _ref(pool_id, i, reason, gap_kind=None, trig_ms=None, **kw):
    r = {"kind": "gap_refusal", "t_ms": 1, "pool": "P_" + pool_id, "trig_slot": 1000 + i, "trig_ms": entry_ms(i) - 800 if trig_ms is None else trig_ms, "reason": reason, "gap_kind": gap_kind}
    r.update(kw)
    return r


def _h2_reason(tmp, rows, i=0):
    _, out = recon(tmp, [("a", i, 1, 0.1)], rows)
    res = load(out)
    return [r["reason"] for r in res["rows"] if r["class"] == "sim_only"], res


def _sub(tmp, name):
    d = tmp / name
    d.mkdir()
    return d


@pytest.mark.parametrize("host_down_first", [True, False])
def test_h2_real_shape_one_host_down_plus_29_blocked_rows_on_one_key(tmp_path, host_down_first):
    hd = _ref("a", 0, "feed_gap", "host_down")
    blocked = [_ref("a", 0, "pool_blocked_after_gap") for _ in range(29)]
    rows = [hd] + blocked if host_down_first else blocked + [hd]
    reasons, res = _h2_reason(tmp_path, rows)
    assert reasons == ["restart_lockout"] and res["h2"]["status"] == "PASS"


def test_h2_branch_a_any_restart_type_row_wins(tmp_path):
    for n, extra in enumerate([_ref("a", 0, "pool_blocked_after_restart"), _ref("a", 0, "lane_restart_shadow")]):
        reasons, _ = _h2_reason(_sub(tmp_path, "a%d" % n), [_ref("a", 0, "feed_gap", "data_loss"), extra, _ref("a", 0, "cooldown")])
        assert reasons == ["restart_lockout"]  # (a) beats a data_loss feed_gap on the same key


def test_h2_branch_b_feed_gap_not_host_down_is_a_mismatch(tmp_path):
    for n, rows in enumerate([[_ref("a", 0, "feed_gap", "data_loss")], [_ref("a", 0, "pool_blocked_after_gap"), _ref("a", 0, "feed_gap", None)]]):
        reasons, res = _h2_reason(_sub(tmp_path, "b%d" % n), rows)
        assert reasons == ["feed_gap_mismatch"] and res["h2"]["status"] == "FAIL"


def test_h2_branch_c_blocked_only_keys_look_at_earlier_feed_gap_rows_of_the_pool(tmp_path):
    t = entry_ms(0) - 800
    blocked = _ref("a", 0, "pool_blocked_after_gap")
    early = lambda kind, **kw: _ref("a", 5, "feed_gap", kind, trig_ms=t - 60_000, **kw)
    cases = {"any_not_host_down": ([early("host_down"), early("data_loss")], "feed_gap_mismatch"),
             "any_not_host_down_reversed": ([early("data_loss"), early("host_down")], "feed_gap_mismatch"),
             "all_host_down": ([early("host_down"), early("host_down")], "restart_lockout"),
             "none": ([], "unexplained"),
             "later_not_earlier": ([_ref("a", 5, "feed_gap", "data_loss", trig_ms=t + 60_000)], "unexplained"),
             "window_does_not_cover": ([early("data_loss", blocked_until_ms=t - 1)], "unexplained"),
             "other_pool": ([dict(early("data_loss"), pool="P_zz")], "unexplained")}
    for name, (extra, want) in cases.items():
        reasons, _ = _h2_reason(_sub(tmp_path, name), [blocked] + extra)
        assert reasons == [want], name


def test_h2_branch_d_any_other_reason_with_no_restart_row_is_unexplained(tmp_path):
    reasons, res = _h2_reason(tmp_path, [_ref("a", 0, "cooldown"), _ref("a", 0, "pool_blocked_after_gap")])
    assert reasons == ["unexplained"] and res["h2"]["status"] == "FAIL"


# ---------------------------------------------------------------------------------------------------- QP ruling 2026-11-14, point 2: live_nonrule_exit
def _nr_world(n_nr=1, n_total=10, mut=None, span=None, starts=True):
    """matched trades; the first n_nr closed by the executor on paper_refused with no host exit; a crash start row whose prev_last_ms is just after the sell landed"""
    specs = [("m%d" % k, k, 5_000_000, 0.10) for k in range(n_total)]
    live = [live_order("m%d" % k, k) for k in range(n_total)]
    for o in live[:n_nr]:
        land = o["decision_ms"] + 3_000
        o.update(has_host_exit=False, exit_reason=None, exit_ms=None, sell_reason_bridge="paper_refused", led_close_reason="paper_refused", sell_landed_ms=land, led_close_ms=land, led_net_lamports=-2_000_000)
        if mut:
            mut(o)
    for k in range(n_nr if starts else 0):
        a = (live[k]["decision_ms"] + 3_000 + 7_000) if span is None else span(live[k])
        live.append({"kind": "start", "t_ms": a + 3 * H, "start_kind": "start", "prev_last_ms": a})
    return specs, live


def test_nonrule_coded_excluded_from_s2_kept_in_s1_s3_s4(tmp_path):
    specs, live = _nr_world()
    _, out = recon(tmp_path, specs, live)
    res = load(out)
    h3 = res["h3"]
    assert h3["n_live_nonrule_exit"] == 1 and h3["n_mismatch_uncoded"] == 0 and h3["status"] == "PASS" and h3["nonrule_net_live_sol"] == [-0.002]
    row = [r for r in res["rows"] if r["reason"] == "live_nonrule_exit"]
    assert len(row) == 1 and row[0]["exit_coded"] is True and row[0]["net_live_sol"] == -0.002
    assert res["s2"]["n"] == 9  # excluded from S2
    assert res["s1"]["n"] == 10 and res["s3"]["n"] == 10 and res["s4"]["n"] == 10  # kept in S1, S3, S4
    md = (out / "recon.md").read_text()
    assert "live_nonrule_exit" in md and "post hoc" in md and "live net -0.00 SOL" in md


@pytest.mark.parametrize("name", ["a_close_word_other", "b_host_exit_row_exists", "c_no_span", "c_span_before_decision", "c_span_after_landing_plus_60s"])
def test_nonrule_each_condition_failing_leaves_an_uncoded_mismatch(tmp_path, name):
    mut = {"a_close_word_other": lambda o: o.update(sell_reason_bridge="sl_backstop", led_close_reason="sl_backstop"),
           "b_host_exit_row_exists": lambda o: o.update(has_host_exit=True, exit_reason="tp_1.5x")}.get(name)
    span = {"c_span_before_decision": lambda o: o["decision_ms"] - 1, "c_span_after_landing_plus_60s": lambda o: o["decision_ms"] + 3_000 + 60_001}.get(name)
    specs, live = _nr_world(mut=mut, span=span, starts=name != "c_no_span")
    _, out = recon(tmp_path, specs, live)
    h3 = load(out)["h3"]
    assert h3["n_live_nonrule_exit"] == 0 and h3["n_mismatch_uncoded"] == 1 and h3["status"] == "FAIL", name


def test_nonrule_span_at_landing_plus_60s_is_inside(tmp_path):
    specs, live = _nr_world(span=lambda o: o["decision_ms"] + 3_000 + 60_000)
    _, out = recon(tmp_path, specs, live)
    assert load(out)["h3"]["n_live_nonrule_exit"] == 1


def test_nonrule_failed_restart_is_no_span_and_a_good_restart_is(tmp_path):
    specs, live = _nr_world(starts=False)
    bad = live + [{"kind": "restart", "t_ms": 1, "failed": True, "down_from_ms": entry_ms(0) + 5_000, "down_to_ms": entry_ms(0) + 9_000}]
    _, out = recon(_sub(tmp_path, "f"), specs, bad)
    assert load(out)["h3"]["n_live_nonrule_exit"] == 0 and load(out)["h3"]["status"] == "FAIL"
    good = live + [{"kind": "restart", "t_ms": 1, "failed": False, "down_from_ms": entry_ms(0) + 6_000, "down_to_ms": entry_ms(0) + 9_000_000}]
    _, out = recon(_sub(tmp_path, "g"), specs, good)
    assert load(out)["h3"]["n_live_nonrule_exit"] == 1


def test_start_rows_do_not_widen_h2_host_down_no_row(tmp_path):
    t = entry_ms(0)
    live = [{"kind": "start", "t_ms": t + H, "start_kind": "start", "prev_last_ms": t - H}]
    reasons, _ = _h2_reason(tmp_path, live)
    assert reasons == ["unexplained"]


def test_nonrule_cap_one_of_ten_ok_two_fail_one_of_five_fails(tmp_path):
    for name, n_nr, n_total, status in (("one_of_ten", 1, 10, "PASS"), ("two_of_twenty", 2, 20, "FAIL"), ("one_of_five", 1, 5, "FAIL"), ("two_of_thirty", 2, 30, "FAIL")):
        specs, live = _nr_world(n_nr=n_nr, n_total=n_total)
        _, out = recon(_sub(tmp_path, name), specs, live)
        h3 = load(out)["h3"]
        assert h3["n_live_nonrule_exit"] == n_nr and h3["status"] == status and h3["nonrule_cap_exceeded"] == (status == "FAIL"), name


# ---------------------------------------------------------------------------------------------------- fix round for PR #1382 (QP + reviewer verdicts at bdc33ff7)
def test_nonrule_last_host_row_equal_to_the_entry_is_coded(tmp_path):
    specs, live = _nr_world(span=lambda o: o["decision_ms"])  # the host's own entry row is its last row: prev_last_ms == decision_ms
    _, out = recon(tmp_path, specs, live)
    h3 = load(out)["h3"]
    assert h3["n_live_nonrule_exit"] == 1 and h3["n_mismatch_uncoded"] == 0


def test_nonrule_a_host_row_two_minutes_after_the_close_is_uncoded(tmp_path):
    specs, live = _nr_world(span=lambda o: o["decision_ms"] + 3_000 + 120_000)
    _, out = recon(tmp_path, specs, live)
    h3 = load(out)["h3"]
    assert h3["n_live_nonrule_exit"] == 0 and h3["n_mismatch_uncoded"] == 1 and h3["status"] == "FAIL"


def _planned_restart(live, o, after_sell_ms=6 * H, failed=False, lag_ms=5_000):
    """a start row whose own restart row (down 60 s before the start) comes lag_ms after it; prev_last_ms is the quiet host's last row 1 s after the entry"""
    land = o["decision_ms"] + 3_000
    st = land + after_sell_ms
    return live + [{"kind": "start", "t_ms": st, "start_kind": "start", "prev_last_ms": o["decision_ms"] + 1_000},
                   {"kind": "restart", "t_ms": st + lag_ms, "failed": failed, "down_from_ms": st - 60_000, "down_to_ms": st, "shadow_complete": True}]


def test_nonrule_planned_restart_hours_after_the_sell_with_its_own_restart_row_is_not_coded(tmp_path):
    specs, live = _nr_world(starts=False)
    live = _planned_restart(live, live[0])
    _, out = recon(tmp_path, specs, live)
    h3 = load(out)["h3"]
    assert h3["n_live_nonrule_exit"] == 0 and h3["n_mismatch_uncoded"] == 1 and h3["status"] == "FAIL"


def test_nonrule_restart_row_that_belongs_to_a_start_wins_over_the_start_gap_and_failed_gives_no_span(tmp_path):
    specs, live = _nr_world(starts=False)
    o = live[0]
    land = o["decision_ms"] + 3_000
    # the restart row's own down_from is 10 s after the sell: coded by that span, though prev_last_ms is far earlier
    ok = live + [{"kind": "start", "t_ms": land + 3 * H, "start_kind": "start", "prev_last_ms": o["decision_ms"]},
                 {"kind": "restart", "t_ms": land + 3 * H + 1_000, "failed": False, "down_from_ms": land + 10_000, "down_to_ms": land + 3 * H, "shadow_complete": True}]
    _, out = recon(_sub(tmp_path, "ok"), specs, ok)
    assert load(out)["h3"]["n_live_nonrule_exit"] == 1
    bad = live + [{"kind": "start", "t_ms": land + 3 * H, "start_kind": "start", "prev_last_ms": o["decision_ms"]},
                  {"kind": "restart", "t_ms": land + 3 * H + 1_000, "failed": True, "down_from_ms": land + 10_000, "down_to_ms": land + 3 * H}]
    _, out = recon(_sub(tmp_path, "bad"), specs, bad)
    assert load(out)["h3"]["n_live_nonrule_exit"] == 0 and load(out)["h3"]["status"] == "FAIL"  # a failed row belongs too: no span at all


def test_down_spans_belongs_rule_bounds():
    S = 1_000_000_000
    st = [{"kind": "start", "t_ms": S, "prev_last_ms": S - 500_000}]
    rs = lambda t: {"kind": "restart", "t_ms": t, "failed": False, "down_from_ms": 1, "down_to_ms": 2}
    crash = [(S - 500_000, S)]
    assert R.down_spans(st + [rs(S)], True) == [(1, 2)]  # at the start instant: belongs
    assert R.down_spans(st + [rs(S + R.RESTART_BELONGS_MS - 1)], True)[-1:] == [(1, 2)] and (S - 500_000, S) not in R.down_spans(st + [rs(S + R.RESTART_BELONGS_MS - 1)], True)
    assert R.down_spans(st + [rs(S + R.RESTART_BELONGS_MS)], True) == [(1, 2)] + crash  # at the bound: does not belong
    assert R.down_spans(st + [rs(S - 1)], True) == [(1, 2)] + crash  # before the start: does not belong
    nxt = st + [{"kind": "start", "t_ms": S + 1_000, "prev_last_ms": S + 500}]
    assert (S - 500_000, S) in R.down_spans(nxt + [rs(S + 1_000)], True)  # a restart row at the NEXT start belongs to the next one
    assert R.down_spans(st + [rs(S)], False) == [(1, 2)]


def test_h2_c_feed_gap_row_without_blocked_until_covers_only_24h(tmp_path):
    t = entry_ms(0) - 800
    blocked = _ref("a", 0, "pool_blocked_after_gap")
    old = lambda age: _ref("a", 5, "feed_gap", "data_loss", trig_ms=t - age)
    reasons, _ = _h2_reason(_sub(tmp_path, "in"), [blocked, old(R.FEED_GAP_LOCK_MS)])
    assert reasons == ["feed_gap_mismatch"]
    reasons, _ = _h2_reason(_sub(tmp_path, "out"), [blocked, old(R.FEED_GAP_LOCK_MS + 1)])
    assert reasons == ["unexplained"]
    reasons, _ = _h2_reason(_sub(tmp_path, "explicit"), [blocked, dict(old(R.FEED_GAP_LOCK_MS + 5 * H), blocked_until_ms=t + 1)])
    assert reasons == ["feed_gap_mismatch"]  # an explicit blocked_until_ms is used as is


# ---- missed (sim-only) rows valued at the 0.25 rung -------------------------------------------------------------------------------------------------------------------
NEW_ROW_KEYS = ("net_sim_sol", "net_sim_pp", "net_sim_press_sol")
# (pid, entry index, kind, flat net at 0.25 in lamports)
MISSED_SPECS = [("m1", 0, "tp", 5_000_000), ("s_lane", 4, "tp", 8_000_000), ("s_lock", 1, "tp", -2_000_000), ("s_open", 2, "open", None),
                ("s_strand", 5, "stranded", -252_200_000), ("s_guard", 6, "guarded", -160_000), ("s_excl", 7, "excluded", None)]


def missed_world(tmp, dup_entry=None):
    """one matched trade; sim-only: s_lane (executor:lane_full, closed), s_lock / s_open / s_strand / s_guard / s_excl (restart_lockout: closed, open, stranded, guarded, engine-excluded)"""
    rows, dec = [], []
    for pid, i, kind, net in MISSED_SPECS:
        t0 = entry_ms(i)
        if kind == "tp":
            rows += TB.tp(pid, t0, net)
        elif kind == "open":
            rows += [TB.op(pid, t0)]
        elif kind == "excluded":
            rows += TB.excluded(pid, t0)
        else:
            rows += [TB.op(pid, t0)] + [TB.tr(pid, s_, net, t0, t0 + 2 * H, "time_stop", state=kind) for s_ in (0.10, 0.25)]
        dec.append({"kind": "entry", "ms": t0, "order_id": pid, "pool": "P_" + pid, "meta": {"mint": "M_" + pid, "signal_slot": 1000 + i, "signal_t_recv_ms": t0 - 800}})
        if kind in ("tp", "stranded", "guarded"):
            dec.append({"kind": "exit", "ms": t0 + 2 * H, "order_id": pid, "pool": "P_" + pid, "reason": "tp_1.5x"})
    if dup_entry:  # a repeated decision row for the same order
        dec.append(next(r for r in dec if r["kind"] == "entry" and r["order_id"] == dup_entry))
    mp, out = TB.make_book(tmp, "A", rows)
    d = out / "runs" / "0001" / "decisions" / "l1-floor-v2"
    d.mkdir(parents=True)
    (d / "2026-11-14.jsonl").write_text("".join(json.dumps(r) + "\n" for r in dec))
    t = lambda i: entry_ms(i) - 800
    live = [live_order("m1", 0), live_order("s_lane", 4, sent=False, refused_why="lane_full", led_ok_buy=False, led_close_ev=None)]
    live += [{"kind": "gap_refusal", "t_ms": entry_ms(i), "pool": "P_" + pid, "trig_slot": 1000 + i, "trig_ms": t(i), "reason": "pool_blocked_after_restart"}
             for pid, i, _k, _n in MISSED_SPECS if pid.startswith("s_") and pid != "s_lane"]
    return mp, live


def run_missed(tmp, dup_entry=None):
    mp, live = missed_world(tmp, dup_entry)
    ex = write_extract(tmp / "extract", live)
    out = tmp / "recon"
    rc = R.main(["--extract-dir", str(ex), "--manifest", str(mp), "--out-dir", str(out), "--now-ms", str(TB.END + 60_000)], roots=(str(tmp),), out_roots=(str(out),))
    assert rc == 0
    return out


def test_missed_every_closed_025_trade_is_valued_including_stranded_and_guarded(tmp_path):
    out = run_missed(tmp_path)
    res = load(out)
    sim_only = [r for r in res["rows"] if r["class"] == "sim_only"]
    lane = next(r for r in sim_only if r["reason"] == "executor:lane_full")
    assert lane["net_sim_sol"] == 8_000_000 / 1e9 and lane["net_sim_pp"] == 8_000_000 / (0.25 * 1e9) * 100.0
    assert lane["net_sim_press_sol"] == int(8_000_000 * 0.9) / 1e9  # the board's pressure leg at the 0.25 rung
    nets = sorted(r["net_sim_sol"] for r in sim_only if r["net_sim_sol"] is not None)
    assert nets == sorted([-252_200_000 / 1e9, -2_000_000 / 1e9, -160_000 / 1e9, 8_000_000 / 1e9])  # stranded (a loss) and guarded are valued, not dropped
    assert sum(1 for r in sim_only if r["net_sim_sol"] is None) == 2 and all(r["net_sim_pp"] is None and r["net_sim_press_sol"] is None for r in sim_only if r["net_sim_sol"] is None)
    m = res["missed"]
    assert m["rung_sol"] == 0.25
    assert m["by_reason"]["executor:lane_full"]["n_valued"] == 1 and m["by_reason"]["executor:lane_full"]["sum_net_sim_sol"] == 8_000_000 / 1e9
    lock = m["by_reason"]["restart_lockout"]
    assert (lock["n"], lock["n_valued"], lock["n_open"], lock["n_gap_excluded"], lock["n_not_filled"], lock["n_press"], lock["n_duplicate"], lock["n_other"]) == (5, 3, 1, 1, 2, 3, 0, 0)
    assert lock["sum_net_sim_sol"] == (-2_000_000 - 252_200_000 - 160_000) / 1e9
    assert lock["sum_net_sim_sol"] < 0 and "n_priced" not in lock
    assert lock["sum_net_sim_press_sol"] == sum(r["net_sim_press_sol"] for r in sim_only if r["reason"] == "restart_lockout" and r["net_sim_press_sol"] is not None)
    assert set(m["by_reason"]) == {"executor:lane_full", "restart_lockout"}
    md = (out / "recon.md").read_text()
    assert "Missed (sim-only, valued at 0.25, paper model" in md and "restart_lockout n 5, valued 3 (not filled 2), open 1, gap-excluded 1" in md and "sum -0.2544 SOL" in md


def test_missed_duplicate_tid_is_valued_once(tmp_path):
    res = load(run_missed(tmp_path, dup_entry="s_lane"))
    rows = [r for r in res["rows"] if r["class"] == "sim_only" and r["net_sim_sol"] == 8_000_000 / 1e9]
    assert len(rows) == 1
    unx = res["missed"]["by_reason"]["unexplained"]
    assert unx["n"] == 1 and unx["n_valued"] == 0 and unx["n_duplicate"] == 1 and unx["sum_net_sim_sol"] == 0.0
    assert res["missed"]["by_reason"]["executor:lane_full"]["sum_net_sim_sol"] == 8_000_000 / 1e9


def test_missed_pricing_changes_no_existing_field(tmp_path, monkeypatch):
    new = load(run_missed(_sub(tmp_path, "new")))
    # baseline: the same run with the new step switched off (no new row keys; an empty summary so the md renders)
    monkeypatch.setattr(R, "price_missed", lambda rows, sim, skip=(): {"rung_sol": 0.25, "by_reason": {}})
    old = load(run_missed(_sub(tmp_path, "old")))
    assert not any(k in r for r in old["rows"] if r["class"] == "sim_only" for k in NEW_ROW_KEYS)

    def strip(res):
        res = json.loads(json.dumps(res))
        res.pop("missed")
        res.pop("generated_utc", None)
        for r in res["rows"]:
            if r["class"] == "sim_only":
                for k in NEW_ROW_KEYS:
                    r.pop(k, None)
        return json.dumps(res, sort_keys=True).encode()

    assert strip(new) == strip(old)


# ------------------------------------------------------------------------------------------ v4 switch (DEC-035 Am.16): --arm, --live-arm
def _book(tmp):
    return sim_book(tmp, ten()[0])


def test_arm_default_is_the_old_constant_and_output_is_identical(tmp_path):
    assert R.ARM == "l1-floor-v2"
    mp = _book(tmp_path)
    res = []
    for name, extra in (("r0", []), ("r1", ["--arm", "l1-floor-v2"])):
        ex = write_extract(tmp_path / "extract", ten()[1])
        out = tmp_path / name
        assert R.main(["--extract-dir", str(ex), "--manifest", str(mp), "--out-dir", str(out), "--now-ms", str(TB.END + 60_000), *extra], roots=(str(tmp_path),), out_roots=(str(out),)) == 0
        res.append((hashlib.md5((out / "recon.json").read_bytes()).hexdigest(), hashlib.md5((out / "recon.md").read_bytes()).hexdigest()))
    assert res[0] == res[1]
    assert load(tmp_path / "r0")["counts"]["matched"] == 10


def test_arm_reads_the_given_decision_dir(tmp_path):
    mp = _book(tmp_path)
    dirs = list(tmp_path.glob("**/decisions/l1-floor-v2"))
    assert len(dirs) == 1
    dirs[0].rename(dirs[0].parent / "l1-floor-v4")
    ex = write_extract(tmp_path / "extract", ten()[1])
    outs = {}
    for name, extra in (("d", []), ("v4", ["--arm", "l1-floor-v4"])):
        out = tmp_path / name
        R.main(["--extract-dir", str(ex), "--manifest", str(mp), "--out-dir", str(out), "--now-ms", str(TB.END + 60_000), *extra], roots=(str(tmp_path),), out_roots=(str(out),))
        outs[name] = load(out) if (out / "recon.json").exists() else None
    assert outs["v4"] is not None and outs["v4"]["counts"]["matched"] == 10
    assert outs["d"] is None or outs["d"]["counts"]["matched"] != 10  # the v2 default no longer finds the sim's decision rows


def test_live_arm_is_checked_against_the_extract_header(tmp_path):
    mp = _book(tmp_path)
    for header_arm, extra, want in (("l1-floor-v4", ["--live-arm", "l1-floor-v4"], 0), ("l1-floor-v2", ["--live-arm", "l1-floor-v4"], 2), ("l1-floor-v4", ["--live-arm", "l1-floor-v2"], 2), ("l1-floor-v2", [], 0), ("l1-floor-v4", [], 0)):
        ex = write_extract(tmp_path / "extract", ten()[1])
        body = (ex / R.EXTRACT_NAME).read_bytes().split(b"\n", 1)
        hdr = json.loads(body[0])
        hdr["arm"] = header_arm
        new = (json.dumps(hdr) + "\n").encode() + body[1]
        (ex / R.EXTRACT_NAME).write_bytes(new)
        (ex / R.META_NAME).write_text(json.dumps({"extract_sha256": hashlib.sha256(new).hexdigest()}))
        out = tmp_path / ("o_%s_%d" % (header_arm, len(extra)) + (extra[1] if extra else ""))
        assert R.main(["--extract-dir", str(ex), "--manifest", str(mp), "--out-dir", str(out), "--now-ms", str(TB.END + 60_000), *extra], roots=(str(tmp_path),), out_roots=(str(out),)) == want


def test_post_switch_extract_window_ignores_pre_switch_rows(tmp_path):
    """the recon window starts at max(extract since, book start): a v4 extract with since = the switch hour drops v2-era sim entries from the compared window"""
    mp = _book(tmp_path)
    ex = write_extract(tmp_path / "extract", [live_order("m%d" % k, k) for k in range(5, 10)])  # v4-era live rows only (entries 5..9)
    body = (ex / R.EXTRACT_NAME).read_bytes().split(b"\n", 1)
    hdr = json.loads(body[0])
    hdr["arm"], hdr["since_ms"] = "l1-floor-v4", entry_ms(5) - 1000  # T = just before entry 5
    new = (json.dumps(hdr) + "\n").encode() + body[1]
    (ex / R.EXTRACT_NAME).write_bytes(new)
    (ex / R.META_NAME).write_text(json.dumps({"extract_sha256": hashlib.sha256(new).hexdigest()}))
    out = tmp_path / "post"
    assert R.main(["--extract-dir", str(ex), "--manifest", str(mp), "--out-dir", str(out), "--now-ms", str(TB.END + 60_000), "--live-arm", "l1-floor-v4"], roots=(str(tmp_path),), out_roots=(str(out),)) == 0
    res = load(out)
    assert res["counts"]["matched"] == 5 and res["counts"]["sim_only"] == 0  # the five pre-T sim entries (0..4) are outside the window, not counted as sim-only


# ------------------------------------------------------------------------------------------------------------------------------ peer join (--peer-book), host_open_ghosts
GOLDEN_NO_PEER = {"recon.json": "71019b5e3454b817f241df59b0454d6eb1330db3e4627aa6c4ff4e876d51d513", "recon.md": "fbc29aa3eb4d0e9e76dc99f435f1152538cf2947e78e3ef4ef58d3120a69ab87"}  # sha256 of the outputs of the pre-change script on peer_fixture() with no --peer-book (taken at b9f7e78f)


def peer_book(tmp, specs, bid="P", dec_extra=()):
    """specs: [(pid, i, net, dt_ms)]: the peer book's ledger (tp trades at 0.10/0.25) and its decision rows; dt_ms moves the peer's decision instant (the trigger key stays equal to the main book's)"""
    rows, dec = [], []
    for pid, i, net, dt in specs:
        t0 = entry_ms(i) + dt
        rows += TB.tp(pid, t0, net)
        dec.append({"kind": "entry", "ms": t0, "order_id": pid, "pool": "P_" + pid.split("#")[0], "meta": {"mint": "M_" + pid, "signal_slot": 1000 + i, "signal_t_recv_ms": entry_ms(i) - 800}})
        dec.append({"kind": "exit", "ms": t0 + 2 * H, "order_id": pid, "pool": "P_" + pid.split("#")[0], "reason": "tp_1.5x"})
    dec += list(dec_extra)
    mp, out = TB.make_book(tmp, bid, rows)
    d = out / "runs" / "0001" / "decisions" / "l1-floor-v2"
    d.mkdir(parents=True)
    (d / "2026-11-14.jsonl").write_text("".join(json.dumps(r) + "\n" for r in dec))
    return mp


def run_peer(tmp, specs, live, peer_specs=None, extra=(), peer_id="P", shift=None, **kw):
    mp = sim_book(tmp, specs, shift)
    pm = peer_book(tmp, peer_specs or [], **kw)
    ex = write_extract(tmp / "extract", live)
    out = tmp / "recon"
    argv = ["--extract-dir", str(ex), "--manifest", str(mp), "--out-dir", str(out), "--now-ms", str(TB.END + 60_000)]
    if peer_id is not None:
        argv += ["--peer-book", peer_id, "--peer-manifest", str(pm)]
    rc = R.main(argv + list(extra), roots=(str(tmp),), out_roots=(str(out),))
    return rc, out


def peer_fixture():
    specs = [("m1", 0, 5_000_000, 0.10), ("s1", 1, 1, 0.1), ("s_exec", 2, 1, 0.1)]
    live = [live_order("m1", 0), live_order("L1", 20), live_order("s_exec", 2, sent=False, refused_why="lane_full", led_ok_buy=False, led_close_ev=None)]
    return specs, live


def rows_of(res):
    return {(r.get("order_id") or r.get("tid")): r for r in res["rows"]}


def strip_slip_keys(name, text):
    """remove only the R1 additions: the row keys R.SLIP_FIELDS, the top-level slip_identity, and the one md line; re-serialise exactly as write_atomic's caller does"""
    if name == "recon.md":
        return "".join(ln for ln in text.splitlines(True) if not ln.startswith("- Slip identity"))
    res = json.loads(text)
    res.pop("slip_identity")
    for r in res["rows"]:
        for k in R.SLIP_FIELDS:
            r.pop(k, None)
    return json.dumps(res, indent=1, sort_keys=False) + "\n"


def test_default_output_is_byte_identical_without_peer_book(tmp_path):
    specs, live = peer_fixture()
    rc, out = run_peer(tmp_path, specs, live, peer_id=None)
    assert rc == 0
    res = load(out)
    assert not any(k.startswith("peer") or k.startswith("host_") for k in res) and not any(k.startswith("peer") for r in res["rows"] for k in r)
    # QP-RULING-1202-stake-impact-ADD1 R1 added keys: with exactly those stripped, the bytes equal the pre-change golden
    got = {n: hashlib.sha256(strip_slip_keys(n, (out / n).read_text()).encode()).hexdigest() for n in ("recon.json", "recon.md")}
    assert got == GOLDEN_NO_PEER


def test_peer_join_all_three_classes_and_fields(tmp_path):
    specs, live = peer_fixture()
    peers = [("m1", 0, 7_000_000, 5000), ("s1", 1, -2_000_000, -2000), ("L1", 20, 3_000_000, 0)]  # a peer trade on the matched, the sim-only and the live-only row
    rc, out = run_peer(tmp_path, specs, live, peers)
    assert rc == 0
    res = load(out)
    rw = rows_of(res)
    m, s, lo = rw["Lm1"], rw[next(r["tid"] for r in res["rows"] if r["class"] == "sim_only" and r["entry_utc"] == R.utc(entry_ms(1) - 800))], rw["LL1"]
    assert (m["class"], lo["class"]) == ("matched", "live_only")
    assert m["peer_tid"] == "P-00000" or m["peer_tid"].startswith("P-")
    assert m["peer_entry_utc"] == R.utc(entry_ms(0) + 5000) and m["peer_exit_utc"] == R.utc(entry_ms(0) + 5000 + 2 * H) and m["peer_dt_s"] == 5.0
    assert m["peer_state"] == "closed" and abs(m["peer_net_flat"] - 7_000_000 / 1e9) < 1e-12 and m["peer_net_press"] is not None and m["peer_flag"] == "ok"
    assert s["peer_dt_s"] == -2.0 and abs(s["peer_net_flat"] + 2_000_000 / 1e9) < 1e-12
    assert lo["peer_flag"] == "ok" and abs(lo["peer_net_flat"] - 3_000_000 / 1e9) < 1e-12 and lo["peer_dt_s"] == 0.0  # LL1 has no sim entry but the peer has the same key
    assert res["peer"]["book_id"] == "P" and res["peer"]["n_rows_joined"] == 3 and res["peer_only"] == []
    for r in res["rows"]:  # every row carries the fields
        assert {"peer_tid", "peer_entry_utc", "peer_exit_utc", "peer_net_flat", "peer_net_press", "peer_dt_s", "peer_flag", "peer_state"} <= set(r)


def test_row_without_a_peer_trade_has_none_and_a_flag(tmp_path):
    specs, live = peer_fixture()
    rc, out = run_peer(tmp_path, specs, live, [("m1", 0, 1, 0)])
    res = load(out)
    x = rows_of(res)["LL1"]
    assert x["peer_flag"] == "no_peer" and x["peer_tid"] is None and x["peer_net_flat"] is None and x["peer_dt_s"] is None
    assert res["peer"]["flag_counts"]["no_peer"] == 3


def test_peer_open_trade_has_no_net(tmp_path):
    specs, live = peer_fixture()
    # an open peer trade: the ledger has only the open row at the 0.25 rung
    mp = sim_book(tmp_path, specs)
    rows = [TB.op("m1", entry_ms(0))]
    pm, out = TB.make_book(tmp_path, "P", rows)
    d = out / "runs" / "0001" / "decisions" / "l1-floor-v2"
    d.mkdir(parents=True)
    (d / "2026-11-14.jsonl").write_text(json.dumps({"kind": "entry", "ms": entry_ms(0), "order_id": "m1", "pool": "P_m1", "meta": {"mint": "M", "signal_slot": 1000, "signal_t_recv_ms": entry_ms(0) - 800}}) + "\n")
    ex = write_extract(tmp_path / "extract", live)
    outd = tmp_path / "recon"
    assert R.main(["--extract-dir", str(ex), "--manifest", str(mp), "--out-dir", str(outd), "--now-ms", str(TB.END + 60_000), "--peer-book", "P", "--peer-manifest", str(pm)],
                  roots=(str(tmp_path),), out_roots=(str(outd),)) == 0
    m = rows_of(load(outd))["Lm1"]
    assert m["peer_state"] == "open" and m["peer_net_flat"] is None and m["peer_net_press"] is None and m["peer_exit_utc"] is None and m["peer_flag"] == "ok"


def test_peer_join_is_one_to_one_nearest_and_flags_ambiguity(tmp_path):
    # two live-style rows on the SAME key cannot exist for one order id, so use two peer entries on one key: the nearer is taken, the other goes to peer_only
    specs, live = peer_fixture()
    extra = [{"kind": "entry", "ms": entry_ms(0) + 40_000, "order_id": "m1#b", "pool": "P_m1", "meta": {"mint": "M", "signal_slot": 1000, "signal_t_recv_ms": entry_ms(0) - 800}}]
    peers = [("m1", 0, 7_000_000, 30_000)]  # decision +30 s; the extra entry is +40 s
    mp = sim_book(tmp_path, specs)
    pm = peer_book(tmp_path, peers, dec_extra=extra)
    ex = write_extract(tmp_path / "extract", live)
    outd = tmp_path / "recon"
    assert R.main(["--extract-dir", str(ex), "--manifest", str(mp), "--out-dir", str(outd), "--now-ms", str(TB.END + 60_000), "--peer-book", "P", "--peer-manifest", str(pm)],
                  roots=(str(tmp_path),), out_roots=(str(outd),)) == 0
    res = load(outd)
    m = rows_of(res)["Lm1"]
    assert m["peer_dt_s"] == 30.0 and m["peer_flag"] == "ambiguous_multi_peer"
    assert len(res["peer_only"]) == 1 and res["peer_only"][0]["entry_utc"] == R.utc(entry_ms(0) + 40_000) and res["peer_only"][0]["exit_utc"] is None  # the second entry has no exit row/trade: used once only
    assert res["peer"]["n_peer_entries_in_window"] == 2 and res["peer"]["n_rows_joined"] == 1


def test_two_rows_on_one_key_share_one_peer_trade_once(tmp_path):
    # the duplicate-key row: a second live order on the same sim entry (QP: duplicate_key) shares the key; the peer trade goes to the nearer row only
    specs = [("m1", 0, 5_000_000, 0.10)]
    live = [live_order("m1", 0), live_order("m1", 0, order_id="Lm1b", decision_ms=entry_ms(0) + 9_000)]
    rc, out = run_peer(tmp_path, specs, live, [("m1", 0, 7_000_000, 8_000)])
    res = load(out)
    a, b = rows_of(res)["Lm1"], rows_of(res)["Lm1b"]
    assert {a["class"], b["class"]} == {"matched", "live_only"}
    assert b["peer_tid"] is not None and b["peer_dt_s"] == -1.0 and b["peer_flag"] == "ambiguous_shared_key"  # the later row is 1 s from the peer, the earlier 8 s: the nearer wins
    assert a["peer_tid"] is None and a["peer_flag"] == "peer_taken"
    assert res["peer_only"] == []


def test_peer_only_entry_with_no_row(tmp_path):
    specs, live = peer_fixture()
    rc, out = run_peer(tmp_path, specs, live, [("m1", 0, 1, 0), ("zz", 40, 4_000_000, 0)])
    res = load(out)
    assert [p["tid"].startswith("P-") for p in res["peer_only"]] == [True] and res["peer_only"][0]["entry_utc"] == R.utc(entry_ms(40))
    assert res["peer_only"][0]["exit_utc"] == R.utc(entry_ms(40) + 2 * H) and abs(res["peer_only"][0]["net_flat"] - 4_000_000 / 1e9) < 1e-12 and res["peer_only"][0]["state"] == "closed"


def test_host_open_ghosts_and_hourly_slots(tmp_path):
    t_end = TB.END
    g_open = live_order("g1", 1, sent=False, refused_why="lane_full", led_ok_buy=False, led_close_ev=None, has_host_exit=False, exit_ms=None, exit_reason=None, decision_ms=t_end - 3 * H)
    g_old = live_order("g2", 2, sent=False, refused_why="wallet_floor", led_ok_buy=False, led_close_ev=None, has_host_exit=False, exit_ms=None, exit_reason=None, decision_ms=t_end - 30 * H)  # hold over
    g_exited = live_order("g3", 3, sent=False, refused_why="lane_full", led_ok_buy=False, led_close_ev=None, decision_ms=t_end - 5 * H, exit_ms=t_end - 4 * H)  # the host closed it
    g_nofill = live_order("g4", 4, led_ok_buy=False, led_close_ev=None, refused_why=None, has_host_exit=False, exit_ms=None, exit_reason=None, decision_ms=t_end - 2 * H)  # sent, never filled
    filled = live_order("f1", 5, has_host_exit=False, exit_ms=None, led_close_ev=None, led_close_ms=None, sell_landed_ms=None, decision_ms=t_end - 2 * H)  # filled and still open
    live = [g_open, g_old, g_exited, g_nofill, filled]
    rc, out = run_peer(tmp_path, [("m1", 0, 5_000_000, 0.10)], live, [])
    assert rc == 0
    res = load(out)
    gh = res["host_open_ghosts"]
    assert {g["order_id"] for g in gh} == {"Lg1", "Lg4"}  # g2: hold over; g3: host exit row; f1: executor filled
    g1 = next(g for g in gh if g["order_id"] == "Lg1")
    assert g1["refused_why"] == "executor:lane_full" and g1["host_open_until_utc"] == R.utc(t_end - 3 * H + 86_400_000 + 1_900) and g1["sent"] is False
    assert next(g for g in gh if g["order_id"] == "Lg4")["refused_why"] is None
    hr = {h["hour_utc"]: h for h in res["host_slot_hourly"]}
    last = hr[R.utc(t_end - H)]
    assert last["ghost_open"] == 2 and last["filled_open"] == 1  # g1 and g4 vs f1 in the last hour
    first_h = hr[R.utc(t_end - 18 * H)]  # g2 was open from t_end-30h to t_end-6h
    assert first_h["ghost_open"] >= 1  # g2 (30 h before the end) is counted in the hours it was open, though not listed as open now


def test_peer_arguments_are_checked(tmp_path, capsys):
    specs, live = peer_fixture()
    mp = sim_book(tmp_path, specs)
    pm = peer_book(tmp_path, [("m1", 0, 1, 0)])
    ex = write_extract(tmp_path / "extract", live)
    outd = tmp_path / "recon"
    base = ["--extract-dir", str(ex), "--manifest", str(mp), "--out-dir", str(outd), "--now-ms", str(TB.END + 60_000)]
    kw = dict(roots=(str(tmp_path),), out_roots=(str(outd),))
    assert R.main(base + ["--peer-book", "P"], **kw) == 2
    assert R.main(base + ["--peer-manifest", str(pm)], **kw) == 2
    assert R.main(base + ["--peer-arm", "l1-floor-v2"], **kw) == 2
    assert R.main(base + ["--peer-book", "WRONG", "--peer-manifest", str(pm)], **kw) == 2
    assert R.main(base + ["--peer-book", "A", "--peer-manifest", str(mp)], **kw) == 2  # the main book as its own peer
    assert not (outd / "recon.json").exists()
    assert R.main(base + ["--peer-book", "P", "--peer-manifest", str(pm), "--lt-twin-manifest", str(pm)], **kw) == 2
    err = capsys.readouterr().err
    assert "P_" not in err


# ------------------------------------------------------------------------------------------------------------------------------ live_arm, lane_stop_file, null peer trigger time, assumed-closed ghosts
def test_live_arm_is_written_only_with_peer_book_or_live_arm(tmp_path, monkeypatch):
    real = write_extract

    def with_arm(d, rows):
        ex = real(d, rows)
        body = (ex / R.EXTRACT_NAME).read_bytes().split(b"\n", 1)
        hdr = json.loads(body[0])
        hdr["arm"] = "l1-floor-v4"
        nb = (json.dumps(hdr) + "\n").encode() + body[1]
        (ex / R.EXTRACT_NAME).write_bytes(nb)
        (ex / R.META_NAME).write_text(json.dumps({"extract_sha256": hashlib.sha256(nb).hexdigest()}))
        return ex
    monkeypatch.setitem(globals(), "write_extract", with_arm)
    specs, live = peer_fixture()
    rc, out = run_peer(tmp_path / "a", specs, live, peer_id=None)
    assert rc == 0 and "live_arm" not in load(out)
    rc, out = run_peer(tmp_path / "b", specs, live, [("m1", 0, 1, 0)])
    assert load(out)["live_arm"] == "l1-floor-v4"
    rc, out = run_peer(tmp_path / "c", specs, live, peer_id=None, extra=["--live-arm", "l1-floor-v4"])
    res = load(out)
    assert res["live_arm"] == "l1-floor-v4" and "peer" not in res


def test_lane_stop_file_is_an_executor_refusal_not_unexplained(tmp_path):
    assert R.executor_code("lane_stop_file") == "executor:lane_stop_file" and R.executor_code("stop_file") == "executor:stop_file"
    specs = [("w0", 0, 1, 0.1)]
    live = [live_order("w0", 0, sent=False, refused_why="lane_stop_file", led_ok_buy=False)]
    _, out = recon(tmp_path, specs, live)
    res = load(out)
    assert [r["reason"] for r in res["rows"]] == ["executor:lane_stop_file"] and res["executor_unlisted"] == 0


def test_peer_entry_with_null_trigger_time_is_skipped_and_counted(tmp_path, monkeypatch):
    specs, live = peer_fixture()
    real = R.read_sim

    def patched(*a, **k):
        s = real(*a, **k)
        if s["book_id"] == "P":
            s["entries"][0]["trig_ms"] = None
        return s
    monkeypatch.setattr(R, "read_sim", patched)
    rc, out = run_peer(tmp_path, specs, live, [("m1", 0, 7_000_000, 0), ("s1", 1, 1, 0)])
    assert rc == 0
    res = load(out)
    assert res["peer"]["peer_skipped_no_time"] == 1 and res["peer"]["n_peer_entries_in_window"] == 1


def test_ghost_without_host_exit_row_past_24h_is_assumed_closed_24h(tmp_path):
    t_end = TB.END
    g_old = live_order("g2", 2, sent=False, refused_why="wallet_floor", led_ok_buy=False, led_close_ev=None, has_host_exit=False, exit_ms=None, exit_reason=None, decision_ms=t_end - 30 * H)
    g_exited = live_order("g3", 3, sent=False, refused_why="lane_full", led_ok_buy=False, led_close_ev=None, decision_ms=t_end - 5 * H, exit_ms=t_end - 4 * H)
    rc, out = run_peer(tmp_path, [("m1", 0, 5_000_000, 0.10)], [g_old, g_exited], [])
    res = load(out)
    assert res["peer"]["n_ghost_assumed_closed_24h"] == 1
    a = res["host_assumed_closed_ghosts"]
    assert [g["order_id"] for g in a] == ["Lg2"] and a[0]["assumed_closed_24h"] is True and a[0]["assumed_closed_utc"] == R.utc(t_end - 30 * H + 86_400_000 + 1_900)
    assert sum(h["ghost_open_assumed_24h"] for h in res["host_slot_hourly"]) >= 1


# ------------------------------------------------------------------------------------------------------------------------------ peer join near-key fallback, already_bought
GOLDEN_PEER_NEAR0 = {"recon.json": "cca2a718ffba91a2cdb5cb6dc7f823f240389fdddc8906c515ef95c5d46e7403", "recon.md": "410fb97bd9247a56f2a1d88cbf5787d673c776bcb76b37a663b0f751c1fdf2d2"}  # md5 57cc45cb0fce508fe516bdd55126b6d8 / 35933b2d92b4dcf087f8fcb3eee893a1; sha256 of recon.json / recon.md of the PRE-change script (origin/main 373c8f5e, exact-only join) on near_zero_world(); see test_near_zero_is_byte_identical_to_the_pre_change_script


def near_entry(i, pool, oid, dslot=3, dms=383, ms_off=0):
    """a peer decision row on `pool` whose trigger slot / trigger ms differ from the main book's key (slot + dslot, ms + dms) and whose decision instant is entry_ms(i) + ms_off"""
    return {"kind": "entry", "ms": entry_ms(i) + ms_off, "order_id": oid, "pool": pool, "meta": {"mint": "M_" + oid, "signal_slot": 1000 + i + dslot, "signal_t_recv_ms": entry_ms(i) - 800 + dms}}


def near_world(tmp, extra_peers=(), extra_args=(), default_on=True):
    specs, live = peer_fixture()
    peers = [("m1", 0, 7_000_000, 0)]  # an exact key on the matched row
    rc, out = run_peer(tmp, specs, live, peers, extra=(["--peer-near-ms", "2000"] if default_on else []) + list(extra_args), dec_extra=list(extra_peers))  # the flag defaults to 0 (off); later flags win
    assert rc == 0
    return load(out), out


def near_rows(res, flag):
    return [r for r in res["rows"] if r.get("peer_flag") == flag]


def test_near_exact_match_is_still_ok_and_exact_count_unchanged(tmp_path):
    res, _ = near_world(tmp_path)
    assert rows_of(res)["Lm1"]["peer_flag"] == "ok" and res["peer"]["n_rows_joined"] == 1 and res["peer"]["n_rows_joined_near"] == 0


def test_near_trigger_383ms_same_pool_is_near_key(tmp_path):
    res, _ = near_world(tmp_path, [near_entry(1, "P_s1", "n1a", ms_off=-1000)])  # sim-only row s1: slot +3, trigger +383 ms, decision 1 s before
    got = near_rows(res, "near_key")
    assert len(got) == 1 and got[0]["peer_dt_s"] == -1.0 and got[0]["peer_entry_utc"] == R.utc(entry_ms(1) - 1000)
    assert res["peer"]["n_rows_joined"] == 1 and res["peer"]["n_rows_joined_near"] == 1 and res["peer_only"] == []
    assert res["peer"]["flag_counts"]["near_key"] == 1


def test_near_different_pool_within_5s_stays_no_peer(tmp_path):
    res, _ = near_world(tmp_path, [near_entry(1, "P_other", "n2a", ms_off=-1000)])
    assert not near_rows(res, "near_key") and not near_rows(res, "near_key_ambiguous")
    assert res["peer"]["n_rows_joined_near"] == 0 and len(res["peer_only"]) == 1


def test_near_outside_window_stays_no_peer(tmp_path):
    res, _ = near_world(tmp_path, [near_entry(1, "P_s1", "n3a", ms_off=2001), near_entry(1, "P_s1", "n3b", ms_off=-2001)])
    assert res["peer"]["n_rows_joined_near"] == 0 and len(res["peer_only"]) == 2


def test_near_boundary_2000ms_is_inside(tmp_path):
    res, _ = near_world(tmp_path, [near_entry(1, "P_s1", "n4a", ms_off=-2000)])
    assert res["peer"]["n_rows_joined_near"] == 1


def test_near_two_peers_in_window_is_ambiguous_nearest_taken(tmp_path):
    res, _ = near_world(tmp_path, [near_entry(1, "P_s1", "n5far", ms_off=-1900), near_entry(1, "P_s1", "n5near", ms_off=-500)])
    got = near_rows(res, "near_key_ambiguous")
    assert len(got) == 1 and got[0]["peer_dt_s"] == -0.5
    assert res["peer"]["n_rows_joined_near"] == 1 and len(res["peer_only"]) == 1 and res["peer_only"][0]["entry_utc"] == R.utc(entry_ms(1) - 1900)


def test_near_exact_pass_results_are_not_touched(tmp_path):
    base, _ = near_world(tmp_path / "a")
    ex, _ = near_world(tmp_path / "b", [near_entry(0, "P_m1", "n7a", ms_off=-1000)])  # a second peer on m1's pool within the window
    mb, me = rows_of(base)["Lm1"], rows_of(ex)["Lm1"]
    assert me == mb  # m1 keeps its exact peer and flag; the extra peer goes to peer_only (m1 has no no_peer status, so the fallback never looks at it)
    assert ex["peer"]["n_rows_joined"] == 1 and ex["peer"]["n_rows_joined_near"] == 0 and len(ex["peer_only"]) == 1


def test_near_zero_is_byte_identical_to_the_pre_change_script(tmp_path):
    extra = [near_entry(1, "P_s1", "n8a", ms_off=1000), near_entry(1, "P_other", "n8b", ms_off=500)]
    res, out = near_world(tmp_path, extra, ["--peer-near-ms", "0"])
    assert "n_rows_joined_near" not in res["peer"] and not near_rows(res, "near_key")
    got = {n: hashlib.sha256((out / n).read_bytes()).hexdigest() for n in ("recon.json", "recon.md")}
    assert got == GOLDEN_PEER_NEAR0


def test_near_flag_default_is_off_and_2000_is_the_window_constant(tmp_path):
    assert R.NEAR_MS == 2000
    res, _ = near_world(tmp_path / "d", [near_entry(1, "P_s1", "n9a", ms_off=-1500)], default_on=False)  # no flag: off, as before
    assert "n_rows_joined_near" not in res["peer"] and not near_rows(res, "near_key")
    res2, _ = near_world(tmp_path / "e", [near_entry(1, "P_s1", "n9a", ms_off=-1500)], ["--peer-near-ms", "1000"])
    assert res2["peer"]["n_rows_joined_near"] == 0
    res3, _ = near_world(tmp_path / "f", [near_entry(1, "P_s1", "n9a", ms_off=-1500)])
    assert res3["peer"]["n_rows_joined_near"] == 1


def test_near_candidate_after_the_live_send_is_flagged_and_not_taken(tmp_path):
    # the sim-only row s1 has no send: its cut is its decision ms; a peer decided 500 ms after it is never taken and stays in peer_only
    res, _ = near_world(tmp_path, [near_entry(1, "P_s1", "n10a", ms_off=500)])
    got = near_rows(res, "near_key_after_send")
    assert len(got) == 1 and got[0]["peer_tid"] is None and got[0]["peer_dt_s"] is None
    assert res["peer"]["n_rows_joined_near"] == 0 and len(res["peer_only"]) == 1 and res["peer"]["flag_counts"]["near_key_after_send"] == 1


def contend_world(tmp, second_live, peers_ms=(0,)):
    """two sim entries on pool P_x (different trigger slots, decisions 1.5 s apart) and a live order on each: Lx1 at entry_ms(0), Lx2 1.5 s later; second_live overrides Lx2's fields;
    the peer book has decision rows on P_x at entry_ms(0) + peers_ms with yet another trigger slot (so the exact pass finds nothing)"""
    specs = [("x1", 0, 5_000_000, 0.10), ("x2", 0, 5_000_000, 0.10)]
    shift = {"x1": ("P_x", 0, 1500), "x2": ("P_x", 1500, 1501)}
    l1 = live_order("x1", 0, pool="P_x", trig_slot=1500)
    l2 = dict(live_order("x2", 0, pool="P_x", trig_slot=1501, trig_ms=entry_ms(0) + 1500 - 800, decision_ms=entry_ms(0) + 1500), **second_live)
    peers = [near_entry(0, "P_x", "xp%d" % k, ms_off=m) for k, m in enumerate(peers_ms)]
    rc, out = run_peer(tmp, specs, [l1, l2], [], dec_extra=peers, extra=["--peer-near-ms", "2000"], shift=shift)
    assert rc == 0
    return load(out)


def lx(res):
    """-> (the row of Lx1, the other row of pool P_x: Lx2 as a matched row, or the sim_only refusal row)"""
    r = [r for r in res["rows"] if r.get("order_id") == "Lx1"]
    o = [r for r in res["rows"] if r.get("order_id") == "Lx2" or r.get("reason") == "executor:already_bought"]
    assert len(r) == 1 and len(o) == 1
    return r[0], o[0]


REFUSED = dict(sent=False, refused_why="already_bought", led_ok_buy=False)


def test_near_matched_row_beats_a_refused_row_on_one_peer(tmp_path):
    # (a) a sim_only executor:already_bought row 1.5 s after the matched Lx1, one peer at Lx1's decision: the matched row takes it
    res = contend_world(tmp_path, REFUSED, peers_ms=(0,))
    m, o = lx(res)
    assert m["class"] == "matched" and o["class"] == "sim_only" and o["reason"] == "executor:already_bought"
    assert m["peer_flag"] == "near_key" and m["peer_dt_s"] == 0.0
    assert o["peer_flag"] == "peer_taken" and o["peer_tid"] is None
    assert res["peer"]["n_rows_joined_near"] == 1 and res["peer_only"] == []


def test_near_refused_row_cannot_take_any_peer_in_range_of_a_matched_row(tmp_path):
    # the matched row takes its nearest peer; the refused row may not take the second peer, which is also in the matched row's window
    res = contend_world(tmp_path, REFUSED, peers_ms=(0, 100))
    m, o = lx(res)
    assert m["peer_flag"] == "near_key_ambiguous" and o["peer_flag"] == "peer_taken" and len(res["peer_only"]) == 1


def test_near_two_matched_rows_contending_one_ambiguous_one_peer_taken(tmp_path):
    # (b) both rows bought; one peer in range of both: the nearer takes it as near_key_ambiguous, the other is peer_taken
    res = contend_world(tmp_path, {}, peers_ms=(0,))
    m, o = lx(res)
    assert m["class"] == "matched" and o["class"] == "matched"
    assert m["peer_flag"] == "near_key_ambiguous" and o["peer_flag"] == "peer_taken"
    assert res["peer"]["flag_counts"]["near_key_ambiguous"] == 1 and res["peer"]["flag_counts"]["peer_taken"] == 1


def test_near_matched_row_with_a_peer_after_its_send_is_flagged(tmp_path):
    # Lx1's send is 100 ms after its decision; a peer decided 500 ms after Lx1's decision is after the send: Lx1 gets near_key_after_send and does not take it
    res = contend_world(tmp_path, REFUSED, peers_ms=(500,))
    m, o = lx(res)
    assert m["peer_flag"] == "near_key_after_send" and m["peer_tid"] is None
    assert o["peer_flag"] == "near_key"  # the refused row's cut is its own decision (1.5 s later): the peer is before it


GOLDEN_NEAR_2000 = {"recon.json": "ceed8472cf70a9c624b9be0fe02e5373fd35d72920e2a514b435adfa13de732e", "recon.md": "c952bc4dfdf8375472474fef16fbbfb8d86db0f4ec35fe421ac427acea013107"}  # sha256 of recon.json / recon.md at --peer-near-ms 2000 on near_golden_world(); pins the new flags (a regression pin taken from this code)


def near_golden_world(tmp, window):
    """exact-pass cases (a duplicate-key row sharing one peer, a second exact peer) next to the near-pass cases (near_key_ambiguous + peer_taken, near_key, near_key_after_send)"""
    specs = [("m1", 0, 5_000_000, 0.10), ("x1", 2, 5_000_000, 0.10), ("x2", 2, 5_000_000, 0.10), ("s1", 4, 1, 0.1), ("s2", 5, 1, 0.1)]
    shift = {"x1": ("P_x", 0, 1500), "x2": ("P_x", 1500, 1501)}
    live = [live_order("m1", 0), live_order("m1", 0, order_id="Lm1b", decision_ms=entry_ms(0) + 9_000),
            live_order("x1", 2, pool="P_x", trig_slot=1500), live_order("x2", 2, pool="P_x", trig_slot=1501, trig_ms=entry_ms(2) + 700, decision_ms=entry_ms(2) + 1500)]
    extra = [{"kind": "entry", "ms": entry_ms(0) + 40_000, "order_id": "m1#b", "pool": "P_m1", "meta": {"mint": "M", "signal_slot": 1000, "signal_t_recv_ms": entry_ms(0) - 800}},  # a second exact peer on m1's key
             near_entry(2, "P_x", "g1", ms_off=0),  # in range of both x rows
             near_entry(4, "P_s1", "g2", ms_off=-700),  # near_key for the sim-only s1
             near_entry(5, "P_s2", "g3", ms_off=300)]  # after the sim-only s2's decision: near_key_after_send
    pm = peer_book(tmp, [("m1", 0, 7_000_000, 8_000)], dec_extra=extra)
    mp = sim_book(tmp, specs, shift)
    ex = write_extract(tmp / "extract", live)
    out = tmp / "recon"
    assert R.main(["--extract-dir", str(ex), "--manifest", str(mp), "--out-dir", str(out), "--now-ms", str(TB.END + 60_000), "--peer-book", "P", "--peer-manifest", str(pm), "--peer-near-ms", str(window)],
                  roots=(str(tmp),), out_roots=(str(out),)) == 0
    return out


def test_near_golden_nonzero_window_and_exact_pass_invariance(tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    off, on = load(near_golden_world(tmp_path / "a", 0)), near_golden_world(tmp_path / "b", 2000)
    onr = load(on)
    flags_off = [r["peer_flag"] for r in off["rows"]]
    flags_on = [r["peer_flag"] for r in onr["rows"]]
    assert "ambiguous_both" in flags_off  # the exact pass has its own ambiguity flags (two rows and two peers on one key)
    for a, b in zip(flags_off, flags_on):
        if a != "no_peer":
            assert a == b  # the near pass never changes a row the exact pass handled
    assert {"near_key_ambiguous", "peer_taken", "near_key", "near_key_after_send"} <= set(flags_on)
    got = {n: hashlib.sha256((on / n).read_bytes()).hexdigest() for n in ("recon.json", "recon.md")}
    assert got == GOLDEN_NEAR_2000, got


def test_b2d_already_bought_is_a_listed_executor_word(tmp_path):
    specs = [("ab", 0, 1, 0.1), ("ab_x", 1, 1, 0.1)]
    live = [live_order("ab", 0, sent=False, refused_why="already_bought", refused_kind="buy_port_refused", led_ok_buy=False), live_order("ab_x", 1, sent=False, refused_why="already_bought_x", led_ok_buy=False)]
    _, out = recon(tmp_path, specs, live)
    res = load(out)
    assert res["counts_by_reason"] == {"sim_only:executor:already_bought": 1, "sim_only:unexplained": 1} and res["executor_unlisted"] == 1
    assert R.executor_code("already_bought") == "executor:already_bought" and R.executor_code("already_bought_x") is None


def test_near_negative_window_is_refused(tmp_path):
    specs, live = peer_fixture()
    rc, _out = run_peer(tmp_path, specs, live, [("m1", 0, 7_000_000, 0)], extra=["--peer-near-ms", "-1"])
    assert rc == 2
    rc, _out = run_peer(tmp_path / "nopeer", specs, live, peer_id=None, extra=["--peer-near-ms", "-1"])  # refused also without --peer-book
    assert rc == 2


def test_near_peer_after_send_does_not_make_a_matched_row_ambiguous(tmp_path):
    # Lx1 has one peer 300 ms before its decision and one 500 ms after (after its send): only the first counts, so Lx1 is a clean near_key and enters test 2 (DEC-035 Am.16 Erratum 1 item 1)
    res = contend_world(tmp_path, REFUSED, peers_ms=(-300, 500))
    m, _o = lx(res)
    assert m["peer_flag"] == "near_key" and m["peer_dt_s"] == -0.3
