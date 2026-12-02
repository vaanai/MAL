"""Tests for jup_organic_price and jup_organic_creations_index on SYNTHETIC rows only. No network, no real tape, no recorder rows."""
import json
import os
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent.parent))
import jup_organic_creations_index as CI  # noqa: E402
import jup_organic_price as P  # noqa: E402
import jup_organic_resolve as J  # noqa: E402
from tools import arena_stack as A  # noqa: E402

ms = J.parse_iso_ms
WSOL = P.PT.WSOL
V = 17_580_000_000
POOL = "PoolAAAA"
KNOWN = ms("2026-11-25T12:00:00.500Z")          # fetch_ts of the event (ceil -> 12:00:01, entry threshold 12:00:07.9)
T0 = KNOWN // 1000 - 7200
SEND = 160_000
END6 = KNOWN // 1000 + 6 * 3600                  # prints run to 6 h after the event


def trade(bt, side="buy", q=5_000_000_000, b=10**15, v=V, pool=POOL, quote=WSOL, sol=10_000_000, tok=10**11, **kw):
    r = {"type": "trade", "prog": "pumpswap", "venue": "pumpswap", "pool": pool, "quote_mint": quote, "side": side, "sol_lamports": sol, "token_raw": tok,
         "quote_reserve": q, "base_reserve": b, "block_time": bt, "slot": int(bt / 0.4), "tx_index": 1, "event_index": 0}
    if v is not None:
        r["virtual_quote_reserves"] = v
    r.update(kw)
    return r


def write_hours(root, rows):
    """group rows by the UTC hour of block_time and write tape-<hour>.jsonl files"""
    root.mkdir(parents=True, exist_ok=True)
    by = {}
    for r in rows:
        h = r.get("block_time", r.get("event_ts"))
        key = J.dt.datetime.fromtimestamp(h, J.dt.timezone.utc).strftime("%Y-%m-%dT%H")
        by.setdefault(key, []).append(r)
    for k, rs in by.items():
        (root / ("tape-%s.jsonl" % k)).write_text("".join(json.dumps(r) + "\n" for r in rs))


def flat_prints(start_bt, end_bt, step=10, **kw):
    return [trade(bt, side=("buy" if (bt // step) % 2 else "sell"), **kw) for bt in range(start_bt, end_bt, step)]


def series(rows):
    return P.PoolSeries(sorted([P.parse_trade(r, {POOL}, __import__("collections").Counter()) for r in rows], key=lambda p: (p["slot"], p["tx"], p["ev"])))


CELL_TIME = P.CELLS["b|E1d|H1h"]
CELL_SL = P.CELLS["b|E1d|H1h_SL15"]


# ---------------------------------------------------------------- cells
def test_ten_cells_fixed():
    assert len(P.CELLS) == 10
    assert sum(1 for c in P.CELLS.values() if c["variant"] == "b") == 8
    a = [c for c in P.CELLS.values() if c["variant"] == "a"]
    assert len(a) == 2 and all(c["tp"] == 1.5 and c["hold_s"] == 86400.0 for c in a)
    holds = {(c["hold_s"], c["stop"]) for c in P.CELLS.values() if c["variant"] == "b"}
    assert holds == {(3600.0, None), (3600.0, 0.15), (21600.0, None), (21600.0, 0.15)}


# ---------------------------------------------------------------- design ceiling 2026-12-02T00Z
def test_design_window_ceiling_and_buffer_refused():
    assert P.check_window(ms("2026-11-23T00:00:00Z"), ms("2026-12-01T00:00:00Z")) == ms("2026-12-02T00:00:00Z")
    with pytest.raises(P.Refused):
        P.check_window(ms("2026-11-23T00:00:00Z"), ms("2026-12-01T00:00:01Z"))      # buffer
    with pytest.raises(P.Refused):
        P.check_window(ms("2026-12-03T00:00:00Z"), ms("2026-12-04T00:00:00Z"))      # holdout events in design mode
    with pytest.raises(P.Refused):
        P.check_window(ms("2026-11-20T00:00:00Z"), ms("2026-11-25T00:00:00Z"))      # before 11-21


def test_tape_hours_at_or_after_ceiling_are_never_opened(tmp_path):
    root = tmp_path / "tapecopy"
    write_hours(root, [trade(ms("2026-12-01T23:30:00Z") // 1000)])
    bad = root / "tape-2026-12-02T00.jsonl"
    bad.write_text("this is not json and must never be read\n")
    bad.chmod(0)                                   # an open() would raise
    st = __import__("collections").Counter()
    hours = P.list_hours(str(root), P.DESIGN_TAPE_CEILING_MS, ms("2026-12-01T00:00:00Z"), ms("2026-12-03T00:00:00Z"), st)
    assert sorted(os.path.basename(p) for p in hours.values()) == ["tape-2026-12-01T23.jsonl"]
    assert st["hours_refused_ceiling"] == 1
    prints, gaps, end, st = P.load_prints(str(root), {POOL: (ms("2026-12-01T00:00:00Z"), ms("2026-12-03T00:00:00Z"))}, P.DESIGN_TAPE_CEILING_MS)
    assert len(prints[POOL]) == 1 and st["hours_read"] == 1
    bad.chmod(0o644)


def test_price_run_design_reads_no_hour_at_ceiling_and_refuses_late_window(tmp_path):
    root = tmp_path / "tapecopy"
    write_hours(root, flat_prints(T0, T0 + 3 * 3600))
    with pytest.raises(P.Refused):
        P.price_run([], {}, str(root), ms("2026-11-23T00:00:00Z"), ms("2026-12-02T00:00:00Z"))


# ---------------------------------------------------------------- PICK lock
def make_pick(tmp_path, cell="b|E1d|H1h", schema=P.PICK_SCHEMA):
    p = tmp_path / ("pick-%d.json" % abs(hash(cell)))
    p.write_text(json.dumps({"schema": schema, "cell": cell}))
    return str(p), P.pick_digest(str(p))


def test_holdout_needs_pick_record(tmp_path):
    with pytest.raises(P.Refused):
        P.check_window(ms("2026-12-03T00:00:00Z"), ms("2026-12-13T00:00:00Z"), holdout=True, pick=None)
    with pytest.raises(P.Refused):
        P.load_pick(None, None, out_root=str(tmp_path))
    with pytest.raises(P.Refused):
        P.load_pick(str(tmp_path / "missing.json"), "0" * 64, out_root=str(tmp_path))
    path, sha = make_pick(tmp_path)
    with pytest.raises(P.Refused):
        P.load_pick(path, "f" * 64, out_root=str(tmp_path))                         # wrong hash
    bp, bs = make_pick(tmp_path, cell="not|a|cell")
    with pytest.raises(P.Refused):
        P.load_pick(bp, bs, out_root=str(tmp_path))                                  # not one of the 10 cells
    rec = P.load_pick(path, sha, out_root=str(tmp_path))
    assert rec["cell"] == "b|E1d|H1h" and rec["_sha256"] == sha


def test_holdout_window_rules_and_pick_not_for_design(tmp_path):
    path, sha = make_pick(tmp_path)
    pk = P.load_pick(path, sha, out_root=str(tmp_path))
    assert P.check_window(ms("2026-12-03T00:00:00Z"), ms("2026-12-13T00:00:00Z"), True, pk) == ms("2026-12-13T00:00:00Z") + 25 * 3600_000
    for a, b in (("2026-12-02T00:00:00Z", "2026-12-13T00:00:00Z"), ("2026-12-03T00:00:00Z", "2026-12-20T00:00:01Z"), ("2026-12-03T00:00:00Z", "2026-12-13T12:00:00Z")):
        with pytest.raises(P.Refused):
            P.check_window(ms(a), ms(b), True, pk)
    with pytest.raises(P.Refused):
        P.check_window(ms("2026-11-23T00:00:00Z"), ms("2026-12-01T00:00:00Z"), False, pk)


def test_cli_refuses_holdout_without_pick(tmp_path, monkeypatch):
    monkeypatch.setattr(P, "OUT_ROOT", str(tmp_path))
    with pytest.raises(SystemExit) as ex:
        P.main(["price", "--run-dir", str(tmp_path), "--out-dir", str(tmp_path / "o"), "--d0", "2026-12-03T00:00:00Z", "--end", "2026-12-13T00:00:00Z", "--holdout"])
    assert "REFUSED" in str(ex.value) or "refused" in str(ex.value)


def fill_hours(root, start_ms, end_ms):
    """link an (empty) closed hour file for every required hour that has no file yet, as the link job would"""
    for h in P.required_hours(start_ms, end_ms):
        name = "tape-%s.jsonl" % J.dt.datetime.fromtimestamp(h / 1000, J.dt.timezone.utc).strftime("%Y-%m-%dT%H")
        if not (root / name).exists() and not (root / (name + ".zst")).exists():
            (root / name).write_text("")


def holdout_world(tmp_path):
    day = ms("2026-12-03T00:00:00Z")
    k = day + 12 * 3600_000 + 500
    root = tmp_path / "tapecopy"
    write_hours(root, flat_prints(k // 1000 - 7200, k // 1000 + 5 * 3600))
    fill_hours(root, ms("2026-12-03T00:00:00Z"), ms("2026-12-13T00:00:00Z"))
    recs = {"M1": {"mint": "M1", "status": "graduated", "pool": POOL, "created_ms": k - 3 * 86400_000}}
    evs = [{"type": "E1d", "mint": "M1", "known_ms": k}, {"type": "E2d", "mint": "M1", "known_ms": k + 26 * 3600_000}]
    return root, recs, evs


def test_holdout_prices_only_the_picked_cell(tmp_path):
    root, recs, evs = holdout_world(tmp_path)
    path, sha = make_pick(tmp_path, cell="b|E1d|H1h")
    pk = P.load_pick(path, sha, out_root=str(tmp_path))
    rep = P.price_run(evs, recs, str(root), ms("2026-12-03T00:00:00Z"), ms("2026-12-13T00:00:00Z"), holdout=True, pick=pk)
    assert list(rep["cells"]) == ["b|E1d|H1h"] and rep["mode"] == "holdout" and rep["pick_sha256"] == sha
    assert rep["cells"]["b|E1d|H1h"]["stake0.25_d0"]["n"] == 1
    assert "gate_at_0.25" in rep


# ---------------------------------------------------------------- path refusals
@pytest.mark.parametrize("path", ["/var/lib/mal/sealed/fast-trades-tip/x", "/var/lib/mal-live/x", "/data/mal/arena/tape/tape-2026-11-25T01.jsonl",
                                  "/home/claude/mal-data/arena-mirror/tape/x", "/data/mal/meta-capture/x", "/data2/mal/x/walk2/y", "/data2/mal/scratch/jup-organic/tapecopy/probe/x",
                                  "/data2/mal/hv4/x", "/data2/mal/q50/x", "/data/mal/blocks/forward-1016/x", "/data2/mal/floor-cpmm/x", "/data2/mal/scratch/floor-open-sim/x",
                                  "/data2/mal/osb-x/y", "/data2/mal/arena-tip-feed/hv7/tape-2026-11-25T01.jsonl.zst", "/etc/passwd"])
def test_refused_paths(path):
    assert J.refusal(path, (J.TAPECOPY_ROOT,)) is not None


def test_cli_refuses_tape_outside_tapecopy_root(tmp_path):
    with pytest.raises(SystemExit) as ex:
        P.main(["price", "--run-dir", J.OUT_ROOT + "/x", "--tapecopy", "/data2/mal/arena-tip-feed/hv7", "--out-dir", J.OUT_ROOT + "/y", "--d0", "2026-11-23T00:00:00Z", "--end", "2026-12-01T00:00:00Z"])
    assert "REFUSED" in str(ex.value)


def test_symlinked_hour_refused_and_hardlink_ok(tmp_path):
    root = tmp_path / "tapecopy"
    real = tmp_path / "elsewhere.jsonl"
    real.write_text(json.dumps(trade(T0)) + "\n")
    root.mkdir()
    os.symlink(real, root / "tape-2026-11-25T10.jsonl")
    os.link(real, root / "tape-2026-11-25T11.jsonl")
    st = __import__("collections").Counter()
    hours = P.list_hours(str(root), P.DESIGN_TAPE_CEILING_MS, ms("2026-11-25T00:00:00Z"), ms("2026-11-26T00:00:00Z"), st)
    assert [os.path.basename(p) for p in hours.values()] == ["tape-2026-11-25T11.jsonl"] and st["hours_refused_symlink"] == 1


def test_quote_not_wsol_row_refused():
    st = __import__("collections").Counter()
    assert P.parse_trade(trade(T0, quote="OtherQuote"), {POOL}, st) is None and st["refused_quote_not_wsol"] == 1
    assert P.parse_trade(trade(T0, pool="OtherPool"), {POOL}, st) is None          # not the resolved canonical pool


# ---------------------------------------------------------------- V required, pre-trade reserves
def test_row_without_v_is_counted_and_never_priced_with_v0():
    st = __import__("collections").Counter()
    p = P.parse_trade(trade(T0, v=None), {POOL}, st)
    assert p["v"] is None and st["refused_no_v"] == 1
    ps = series([trade(T0, v=None), trade(T0 + 10, v=None)])
    assert ps.state(0) is None and ps.after(0) is None


def test_entry_without_v_is_refused_not_priced():
    rows = flat_prints(T0, END6)
    # the print after the entry print carries no V: the entry state (state after print e) is unknown
    ps = series(rows)
    e = ps.first_at_or_after(int(round((-(-KNOWN // 1000) + 6.9) * 1000)))
    rows2 = [dict(r, **{}) for r in rows]
    for r in rows2:
        if r["block_time"] == ps.bt[e + 1]:
            r.pop("virtual_quote_reserves")
    t = P.simulate(series(rows2), KNOWN, CELL_TIME, 0.25, 0, SEND)
    assert t == {"skip": "v_missing"}


def test_v_is_in_q_and_state_after_print_is_next_pre_trade_state():
    # distinct reserves per print so the state after print j can only be print j+1's PRE-trade state (V included)
    rows = []
    for i, bt in enumerate(range(T0, END6, 10)):
        rows.append(trade(bt, side="buy" if i % 2 else "sell", q=5_000_000_000 + i * 1_000, b=10**15 - i * 10**6, v=V + i))
    ps = series(rows)
    j = 100
    q, b, real = ps.after(j)
    assert (q, b, real) == (5_000_000_000 + 101 * 1_000 + V + 101, float(10**15 - 101 * 10**6), 5_000_000_000 + 101 * 1_000)
    t = P.simulate(ps, KNOWN, CELL_TIME, 0.25, 0, SEND)
    e = ps.first_at_or_after(int(round((-(-KNOWN // 1000) + 6.9) * 1000)))
    Qe, Be, _ = ps.after(e)
    sj = ps.last_known_by(KNOWN)
    s = ps.after(sj)
    due = ps.bt[e] * 1000 + 3600_000 + 550
    k = ps.first_at_or_after(due)
    Qx, Bx, _ = ps.after(k)                                            # apply the print, then our sell (same convention as the entry)
    want, filled = A.round_trip(0.25e9, Qe, Be, s[0] / s[1], Qx, Bx, send=SEND)
    assert t["pnl"] == pytest.approx(float(want)) and t["filled"] == bool(filled)
    # with V = 0 the same trade would price differently (V is part of Q)
    want0, _ = A.round_trip(0.25e9, Qe - ps.v[e + 1], Be, (s[0] - ps.v[sj + 1]) / s[1], Qx - ps.v[k + 1], Bx, send=SEND)
    assert float(want0) != float(want)


def test_derived_state_after_last_print_uses_final_fee():
    rows = [trade(100, side="buy", q=7_000_000_000, b=10**15, sol=2_000_000_000, tok=3 * 10**13)]
    ps = series(rows)
    assert ps.rq[1] == pytest.approx(7_000_000_000 + 2_000_000_000 * (1 - A.FINAL_FEE)) and ps.b[1] == 10**15 - 3 * 10**13


# ---------------------------------------------------------------- refractory and fetch_ts
RECS = {m: {"mint": m, "status": "graduated", "pool": "P" + m, "created_ms": KNOWN - 3 * 86400_000} for m in ("M1", "M2")}
RECS["MY"] = {"mint": "MY", "status": "graduated", "pool": "PY", "created_ms": KNOWN - 3600_000}
RECS["MU"] = {"mint": "MU", "status": "unresolved", "reason": "x"}
H = 3600_000


def test_refractory_24h_first_event_wins():
    ev = [{"type": "E1d", "mint": "M1", "known_ms": KNOWN}, {"type": "E2d", "mint": "M1", "known_ms": KNOWN + 23 * H},
          {"type": "E2d", "mint": "M1", "known_ms": KNOWN + 25 * H}, {"type": "E1d", "mint": "M2", "known_ms": KNOWN + H}]
    c = __import__("collections").Counter()
    out = P.select_events(ev, RECS, KNOWN - H, KNOWN + 100 * H, c)
    assert [(e["mint"], e["known_ms"]) for e in out] == [("M1", KNOWN), ("M2", KNOWN + H), ("M1", KNOWN + 25 * H)]
    assert c["repeat"] == 1


def test_select_events_age_resolution_and_window():
    ev = [{"type": "E1d", "mint": "MY", "known_ms": KNOWN}, {"type": "E1d", "mint": "MU", "known_ms": KNOWN}, {"type": "E1d", "mint": "ZZ", "known_ms": KNOWN},
          {"type": "E1d", "mint": "M1", "known_ms": KNOWN - 10 * H}]
    c = __import__("collections").Counter()
    assert P.select_events(ev, RECS, KNOWN - H, KNOWN + H, c) == []
    assert (c["young"], c["unresolved"], c["outside_window"]) == (1, 2, 1)


def test_known_at_is_fetch_ts_only():
    decoys = {"updated_ms": KNOWN - 999_000, "cycle_start_ms": KNOWN - 777_000, "updatedAt": "2020-01-01T00:00:00Z"}
    ev = [dict({"type": "E1d", "mint": "M1", "known_ms": KNOWN}, **decoys), dict({"type": "E1d", "mint": "M2", **decoys})]
    c = __import__("collections").Counter()
    out = P.select_events(ev, RECS, KNOWN - H, KNOWN + H, c)
    assert [e["mint"] for e in out] == ["M1"] and c["refused_no_fetch_ts"] == 1
    # entry is ceil_s(known_ms) + 6.9 s: first print at or after 12:00:07.9 on a 10 s grid
    ps = series(flat_prints(T0, END6))
    t = P.simulate(ps, out[0]["known_ms"], CELL_TIME, 0.25, 0, SEND)
    assert t["entry_bt"] == KNOWN // 1000 + 10 - (KNOWN // 1000) % 10 and t["entry_bt"] * 1000 >= (-(-KNOWN // 1000)) * 1000 + 6900


def test_entry_delay_legs_and_no_fill_window():
    ps = series(flat_prints(T0, END6))
    t0 = P.simulate(ps, KNOWN, CELL_TIME, 0.25, 0, SEND)
    t60 = P.simulate(ps, KNOWN, CELL_TIME, 0.25, 60, SEND)
    assert t60["entry_bt"] - t0["entry_bt"] in (60, 50, 70) and t60["entry_bt"] >= -(-KNOWN // 1000) + 66.9
    gap = series([trade(T0, ), trade(KNOWN // 1000 + 700)])                    # next print 700 s later: outside the 600 s window
    assert P.simulate(gap, KNOWN, CELL_TIME, 0.25, 0, SEND) == {"skip": "no_fill"}


# ---------------------------------------------------------------- exits
def falling_world(drop_at):
    rows = []
    for bt in range(T0, T0 + 4 * 3600, 10):
        if bt >= drop_at:
            rows.append(trade(bt, side="sell", q=4_000_000_000, b=int(10**15 * 1.4)))     # price (q+V)/b falls ~ 36%
        else:
            rows.append(trade(bt, side="buy" if (bt // 10) % 2 else "sell"))
    return series(rows)


def test_stop_loss_fires_and_time_exit_otherwise():
    ps = falling_world(KNOWN // 1000 + 600)
    st = P.simulate(ps, KNOWN, CELL_SL, 0.25, 0, SEND)
    nt = P.simulate(ps, KNOWN, CELL_TIME, 0.25, 0, SEND)
    assert st["exit"] == "stop" and nt["exit"] == "time"
    assert st["exit_bt"] < nt["exit_bt"]                                    # the stop exits earlier than the 1 h hold


def test_open_at_ceiling_label_and_gap_label():
    ps = series(flat_prints(T0, KNOWN // 1000 + 1800))
    end = (KNOWN // 1000 + 1800) * 1000
    t = P.simulate(ps, KNOWN, CELL_TIME, 0.25, 0, SEND, tape_end_ms=end + 500, gaps=[(KNOWN + 60_000, KNOWN + 61_000)])
    assert t["label"] == "open_at_ceiling+gap_in_hold"


def test_variant_classification():
    big = series(flat_prints(T0, END6, q=5_000_000_000))
    assert P.classify_variant(big, KNOWN) == ("b", None)
    drained = series(flat_prints(T0, END6, q=100_000_000))
    assert P.classify_variant(drained, KNOWN) == ("a", None)
    outband = series(flat_prints(T0, END6, q=100_000_000, v=16_000_000_000))
    assert P.classify_variant(outband, KNOWN) == (None, "not_floor_universe")
    dead = series(flat_prints(T0 - 20 * 3600, T0 - 10 * 3600, q=100_000_000))
    assert P.classify_variant(dead, KNOWN) == (None, "not_floor_universe")
    assert P.classify_variant(series([trade(KNOWN // 1000 + 500)]), KNOWN) == (None, "no_prior_print")


# ---------------------------------------------------------------- legs, report, pick
def test_both_fail_legs_are_the_arena_stack_legs():
    rows = [{"day": "2026-11-25", "pnl": 3.0e7, "filled": True, "ssb": 2.0, "nearby": 1e9}]
    rep = P.cell_report(rows, {"2026-11-25"}, SEND)
    assert rep["flat"]["mean"] * 1e9 == pytest.approx(0.85 * 3.0e7 - 0.15 * SEND)
    flat, press, c, p = A.fail_legs([3.0e7], [True], [2.0], [1e9], send=SEND)
    assert rep["press"]["mean"] * 1e9 == pytest.approx(float(press[0])) and rep["press_mean_p"] == pytest.approx(A.PRESS_P_TARGET)


def test_full_design_run_report_and_outputs(tmp_path):
    root = tmp_path / "tapecopy"
    write_hours(root, flat_prints(T0, T0 + 8 * 3600))
    recs = {"M1": {"mint": "M1", "status": "graduated", "pool": POOL, "created_ms": KNOWN - 3 * 86400_000}}
    evs = [{"type": "E1d", "mint": "M1", "known_ms": KNOWN}, {"type": "E2d", "mint": "M1", "known_ms": KNOWN + 30 * H}]
    out = tmp_path / "out"
    rep = P.price_run(evs, recs, str(root), ms("2026-11-23T00:00:00Z"), ms("2026-12-01T00:00:00Z"), out_dir=str(out))
    assert rep["label"].startswith("IN-SAMPLE") and rep["event_counts"]["variant_b"] == 2
    c = rep["cells"]["b|E1d|H1h"]
    for key in ("stake0.25_d0", "stake0.25_d60", "stake0.25_d300", "stake0.75_d0"):
        assert c[key]["n"] == 1 and "flat" in c[key] and "press" in c[key]
    assert rep["cells"]["b|E2d|H1h"]["stake0.25_d0"]["n"] == 0                  # its event is past the tape: no print
    assert (out / "trades.jsonl").exists() and (out / "report.json").exists()
    assert "median_cell_mean_flat" in rep


def fake_report(cells):
    return {"mode": "design", "cells": {cid: {"stake0.25_d0": {"n": n, "flat": {"ci_lo": lo_f}, "press": {"ci_lo": lo_p}}} for cid, (n, lo_f, lo_p) in cells.items()}}


def test_pick_rule_is_mechanical(tmp_path):
    rep = fake_report({"c1": (50, 0.002, -0.001), "c2": (40, -0.0005, 0.003), "c3": (29, 0.9, 0.9), "c4": (60, -0.0005, 0.01), "c5": (45, -0.0005, -0.0005)})
    rec = P.pick_cell(rep)
    assert rec["cell"] == "c4" or rec["cell"] == "c5"                          # c3 is ineligible (n < 30)
    # the score is min over the two legs: c4 scores -0.0005, c2 -0.0005, c5 -0.0005, c1 -0.001; tie goes to the larger n
    assert rec["cell"] == "c4" and rec["n"] == 60
    assert P.pick_cell(fake_report({"c": (29, 1, 1)})) is None
    with pytest.raises(P.Refused):
        P.pick_cell({"mode": "holdout", "cells": {}})
    rp = tmp_path / "report.json"
    rp.write_text(json.dumps({"mode": "design", "cells": {"b|E1d|H1h": {"stake0.25_d0": {"n": 31, "flat": {"ci_lo": 0.1}, "press": {"ci_lo": 0.2}}}}}))
    out = tmp_path / "pick.json"
    rec, sha = P.write_pick(str(rp), str(out), out_root=str(tmp_path))
    assert sha == P.pick_digest(str(out)) and rec["cell"] == "b|E1d|H1h"
    assert rec["k2"]["kill"]                                                          # a bare report has no O3 and no +60 s leg: K2 kills it
    with pytest.raises(P.Refused):
        P.load_pick(str(out), sha, out_root=str(tmp_path))                            # and the PICK lock then refuses the holdout


def test_gate_statistics():
    good = {"flat": {"n": 120, "days_with_trades": 6, "majority_days_positive": True, "ci_lo": 0.01, "ex_top3_total": 1.0},
            "press": {"n": 120, "days_with_trades": 6, "majority_days_positive": True, "ci_lo": 0.01, "ex_top3_total": 1.0}}
    assert P.gate(good)["both"]
    bad = json.loads(json.dumps(good))
    bad["press"]["n"] = 99
    g = P.gate(bad)
    assert g["flat"] and not g["press"] and not g["both"]


# ---------------------------------------------------------------- creations index
def create_row(pool, bt, quote=WSOL, **kw):
    r = {"type": "pool_create", "prog": "pumpswap", "pool": pool, "mint": "m-" + pool, "quote_mint": quote, "block_time": bt, "slot": 1}
    r.update(kw)
    return r


def test_creations_index_roundtrip_with_resolver(tmp_path, monkeypatch):
    root = tmp_path / "tapecopy"
    root.mkdir()
    h1 = ms("2026-11-22T06:00:00Z") // 1000
    nobt = create_row("p3", None, event_ts=h1 + 7300)
    nobt.pop("block_time")
    rows = [create_row("old", h1 - 5000), create_row("p1", h1 + 100), create_row("p1", h1 + 50), create_row("p2", h1 + 7200, quote="Other"),
            nobt, create_row("p4", None), trade(h1 + 10)]
    (root / "tape-2026-11-22T06.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    (root / "tape-2026-12-02T01.jsonl").write_text(json.dumps(create_row("late", ms("2026-12-02T01:00:00Z") // 1000)) + "\n")
    out = tmp_path / "out"
    idx, first, names, st = CI.build_index(str(root), P.DESIGN_TAPE_CEILING_MS)
    assert idx == {"p1": (h1 + 50) * 1000, "p3": (h1 + 7300) * 1000} and first == h1 * 1000
    assert st["skipped_quote_not_wsol"] == 1 and st["skipped_before_first_hour"] == 1 and st["skipped_bad_row"] == 1 and st["hours_refused_ceiling"] == 1
    # not outside the out area / inside the tapecopy / named tape-*
    with pytest.raises(P.Refused):
        CI.write_index(idx, first, names, st, P.DESIGN_TAPE_CEILING_MS, str(root), out_root=str(tmp_path), tapecopy_root=str(root))
    path, sha, man = CI.write_index(idx, first, names, st, P.DESIGN_TAPE_CEILING_MS, str(out), out_root=str(tmp_path), tapecopy_root=str(root))
    assert sha == P.pick_digest(path) and man["pools"] == 2 and not any(k in json.dumps(man) for k in ("reserve", "price"))
    assert Path(path + ".sha256").read_text().split()[0] == sha
    # the resolver's own reader accepts it, with the sha256 pin, and refuses a wrong pin
    got, dig = J.load_tape_index(path, out_root=str(tmp_path), tapecopy_root=str(root), sha256=sha)
    assert got == idx and dig == sha
    with pytest.raises(SystemExit):
        J.load_tape_index(path, out_root=str(tmp_path), tapecopy_root=str(root), sha256="0" * 64)
    with pytest.raises(P.Refused):
        CI.write_index(idx, first, names, st, P.DESIGN_TAPE_CEILING_MS, str(out), out_root=str(tmp_path), tapecopy_root=str(root), name="tape-2026-11-22T06.jsonl")


def test_creations_index_cli_refuses_late_ceiling_without_pick(tmp_path):
    with pytest.raises(SystemExit) as ex:
        CI.main(["--out-dir", J.OUT_ROOT + "/z", "--ceiling", "2026-12-05T00:00:00Z"])
    assert "REFUSED" in str(ex.value)
    with pytest.raises(SystemExit):
        CI.main(["--tapecopy", "/data2/mal/arena-tip-feed/hv7", "--out-dir", J.OUT_ROOT + "/z"])


# ================================================================ fee schedule by block time
B1 = ms("2026-11-20T19:27:54Z") // 1000
B2 = ms("2026-11-25T21:08:54Z") // 1000


def sched_extra(*extras):
    """default schedule with extra_bps per segment"""
    s = P.default_schedule()
    for g, x in zip(s, extras):
        g["extra_bps"] = float(x)
    return s


def test_default_schedule_segments_and_boundaries():
    s = P.default_schedule()
    assert [g["from_ms"] for g in s] == [0, B1 * 1000, B2 * 1000] and P.check_schedule(s) is s
    # both sides of each change; the boundary instant itself belongs to the new segment
    assert P.segment_at(s, B1 - 1)["name"].startswith("pre") and P.segment_at(s, B1)["name"].startswith("fees_redeploy")
    assert P.segment_at(s, B2 - 1)["name"].startswith("fees_redeploy") and P.segment_at(s, B2)["name"].startswith("fee_config")
    # the repo evidences no rate change at either instant (F5 triples, W1 watch): every default table is the lab's, extra 0
    assert all(g["tiers"] == [list(t) for t in A.FEE_TIERS] and g["extra_bps"] == 0 for g in s)
    assert P.schedule_sha256(s) == P.schedule_sha256(P.default_schedule())


def test_schedule_validation_refuses_bad_tables():
    s = P.default_schedule()
    s[1]["from_ms"] = 0
    with pytest.raises(P.Refused):
        P.check_schedule(s)
    s = P.default_schedule()
    s[0]["tiers"] = [[5, 12_500]]
    with pytest.raises(P.Refused):
        P.check_schedule(s)
    with pytest.raises(P.Refused):
        P.check_schedule([])


def test_leg_fees_routes_exactly_two_calls_and_restores():
    orig = A.fee_ppm
    s = sched_extra(0, 0, 0)
    a, b = dict(s[0], extra_bps=10.0), dict(s[0], extra_bps=70.0)
    with P.leg_fees(a, b) as n:
        A.round_trip(0.25e9, 22.6e9, 1e15, 2.26e-5, 22.6e9, 1e15, send=SEND)
    assert n["i"] == 2 and A.fee_ppm is orig
    with pytest.raises(RuntimeError):
        with P.leg_fees(a, b):
            A.fee_ppm(1.0, 1.0)
            A.fee_ppm(1.0, 1.0)
            A.fee_ppm(1.0, 1.0)
    assert A.fee_ppm is orig
    with pytest.raises(RuntimeError):                   # fewer than two calls is also an error
        with P.leg_fees(a, b):
            pass
    # the segment fee is the arena_stack fee plus extra_bps * 100 ppm
    assert float(P.fee_ppm_seg(a, 22.6e9, 1e15)) == float(A.fee_ppm(22.6e9, 1e15)) + 1000.0


def boundary_world(b, span=3 * 3600):
    return series(flat_prints(b - span, b + span))


@pytest.mark.parametrize("boundary", [B1, B2])
def test_fee_in_force_at_each_legs_block_time(boundary):
    ps = boundary_world(boundary)
    new_only = P.default_schedule()
    idx = 1 if boundary == B1 else 2
    new_only[idx]["extra_bps"] = 100.0
    base = sched_extra(0, 0, 0)
    before, after = (boundary - 20) * 1000, boundary * 1000            # decision instants: entry 6.9 s later
    run = lambda known, sch: P.simulate(ps, known, CELL_TIME, 0.25, 0, SEND, schedule=sch)     # noqa: E731
    # both legs before the change: schedule change after the legs does not matter
    b_base, b_new = run(before - 7200_000, base), run(before - 7200_000, new_only)
    assert b_base["fee_seg_in"] == b_base["fee_seg_out"] and b_base["pnl"] == b_new["pnl"]
    # entry before, exit after: only the sell leg pays the new fee
    x_base, x_new = run(before, base), run(before, new_only)
    assert x_base["fee_seg_in"] != x_base["fee_seg_out"] and x_new["pnl"] < x_base["pnl"]
    # both legs after: both legs pay it, so it costs more than the one leg
    a_base, a_new = run(after + 120_000, base), run(after + 120_000, new_only)
    assert a_new["fee_seg_in"] == a_new["fee_seg_out"] == new_only[idx]["name"]
    assert (a_base["pnl"] - a_new["pnl"]) > (x_base["pnl"] - x_new["pnl"]) > 0


def test_schedule_in_report_and_cli_flag(tmp_path):
    root = tmp_path / "tapecopy"
    write_hours(root, flat_prints(T0, END6))
    recs = {"M1": {"mint": "M1", "status": "graduated", "pool": POOL, "created_ms": KNOWN - 3 * 86400_000}}
    ev = [{"type": "E1d", "mint": "M1", "known_ms": KNOWN}]
    sch = sched_extra(0, 25, 0)
    rep = P.price_run(ev, recs, str(root), ms("2026-11-23T00:00:00Z"), ms("2026-12-01T00:00:00Z"), schedule=sch)
    assert rep["fee_schedule_sha256"] == P.schedule_sha256(sch) != P.schedule_sha256(P.default_schedule())
    assert rep["cells"]["b|E1d|H1h"]["fee_segment_of_entry"] == {sch[1]["name"]: 1}
    rep0 = P.price_run(ev, recs, str(root), ms("2026-11-23T00:00:00Z"), ms("2026-12-01T00:00:00Z"))
    assert rep["cells"]["b|E1d|H1h"]["stake0.25_d0"]["flat"]["mean"] < rep0["cells"]["b|E1d|H1h"]["stake0.25_d0"]["flat"]["mean"]
    f = tmp_path / "sch.json"
    f.write_text(json.dumps(sch))
    import hashlib
    sha = hashlib.sha256(f.read_bytes()).hexdigest()
    assert P.load_schedule(str(f), sha) == sch
    with pytest.raises(P.Refused):
        P.load_schedule(str(f))                          # the pin is required
    with pytest.raises(P.Refused):
        P.load_schedule(str(f), "0" * 64)                # and must match the bytes


# ================================================================ FLOOR overlap O1-O3 and K2
from tools import arena_rule_l1 as L1  # noqa: E402


def floor_world(trigger=True, start_h=50):
    """pool aged 3 days; coarse prints (10 min) then fine prints (10 s) in the last 3 h before KNOWN; base reserve +40% from KNOWN-8h (the FLOOR r6 < 0.80 test)"""
    k = KNOWN // 1000
    rows = []
    for bt in range(k - start_h * 3600, k - 3 * 3600, 600):
        b = int(1.4e15) if (trigger and bt >= k - 8 * 3600) else 10**15
        rows.append(trade(bt, side="buy" if (bt // 600) % 2 else "sell", q=300_000_000, b=b, sol=20_000_000))
    for bt in range(k - 3 * 3600, k + 6 * 3600, 10):
        rows.append(trade(bt, side="buy" if (bt // 10) % 2 else "sell", q=300_000_000, b=int(1.4e15) if trigger else 10**15, sol=10_000_000))
    return rows


def test_floor_trigger_is_the_l1_rule():
    created = KNOWN - 3 * 86400_000
    ps = series(floor_world(True))
    trig = P.floor_triggers(ps, created)
    assert trig and all(not ps.p[k]["buy"] for k in trig)                     # sells only
    first = ps.bt[trig[0]]
    assert first >= KNOWN // 1000 - 8 * 3600                                  # not before the 6 h price drop shows
    assert P.floor_triggers(series(floor_world(False)), created) == []         # r6 stays 1.0: _floor_option refuses
    assert P.floor_triggers(ps, KNOWN - 3 * 3600 * 1000) == []                # age < 24 h
    assert P.floor_triggers(ps, KNOWN - 300 * 3600 * 1000) == []              # age > 200 h
    outband = series([dict(r, virtual_quote_reserves=16_000_000_000) for r in floor_world(True)])
    assert P.floor_triggers(outband, created) == []                           # V outside [V_LO, V_HI]
    big = series([dict(r, quote_reserve=900_000_000) for r in floor_world(True)])
    assert P.floor_triggers(big, created) == []                               # qpost above Q_STAR 0.5 SOL


def test_floor_constants_come_from_arena_rule_l1():
    assert P.FLOOR_CELL["tp"] == L1.TP == 1.5 and P.FLOOR_CELL["hold_s"] == L1.HOLD_S == 86400.0
    assert P.FLOOR_ENTRY_LEG_S == pytest.approx(L1.FEED_D * P.SLOT_S + L1.LAT_DECIDING)


def test_overlaps_interval_logic():
    pos = [(1000, 5000), (9000, None)]
    assert P.overlaps(pos, 4000, 6000) and not P.overlaps(pos, 5000, 8000) and P.overlaps(pos, 20000, 30000) and not P.overlaps([], 0, 1)


def run_floor(tmp_path, trigger, start_h=50, **kw):
    root = tmp_path / "tapecopy"
    write_hours(root, floor_world(trigger, start_h))
    recs = {"M1": {"mint": "M1", "status": "graduated", "pool": POOL, "created_ms": KNOWN - 3 * 86400_000}}
    return P.price_run([{"type": "E1d", "mint": "M1", "known_ms": KNOWN}], recs, str(root), ms("2026-11-23T00:00:00Z"), ms("2026-12-01T00:00:00Z"), **kw)


def test_o1_o2_when_floor_position_is_open(tmp_path):
    rep = run_floor(tmp_path, True)
    cid = "a|E1d|FLOORv2_TP1.5_24h"
    assert rep["event_counts"]["variant_a"] == 1 and "floor_history_short" not in rep["event_counts"]
    ov = rep["cells"][cid]["floor_overlap"]
    assert ov["o1_share"] == 1.0 and ov["o2_share"] == 1.0 and ov["floor_filter"] and not ov["additive"] and ov["o3"] == {"n": 0}
    assert ov["n_history_short"] == 0


def test_o2_zero_when_no_floor_trigger(tmp_path):
    rep = run_floor(tmp_path, False)
    ov = rep["cells"]["a|E1d|FLOORv2_TP1.5_24h"]["floor_overlap"]
    assert ov["o1_share"] == 0.0 and ov["o2_share"] == 0.0 and ov["o3"]["n"] == 1 and not ov["floor_filter"]


def test_floor_history_short_is_counted_not_guessed(tmp_path):
    rep = run_floor(tmp_path, True, start_h=10)
    ov = rep["cells"]["a|E1d|FLOORv2_TP1.5_24h"]["floor_overlap"]
    assert rep["event_counts"]["floor_history_short"] == 1 and ov["n_history_short"] == 1 and ov["o2_share"] is None and not ov["additive"]


def test_overlap_report_additive_rule():
    mk = lambda o2, pnl: {"day": "2026-11-25", "pnl": pnl, "filled": True, "ssb": 1.0, "nearby": 1e8, "o1": o2, "o2": o2}    # noqa: E731
    rows = [mk(False, 5e7)] * 8 + [mk(True, 5e7)] * 2                 # o2 20%, non-overlap mean positive
    ov = P.overlap_report(rows, {"2026-11-25"}, SEND)
    assert ov["o2_share"] == 0.2 and ov["additive"] and not ov["floor_filter"] and ov["o3"]["n"] == 8
    rows = [mk(False, 5e7)] * 6 + [mk(True, 5e7)] * 4                 # o2 40%: neither additive nor filter
    ov = P.overlap_report(rows, {"2026-11-25"}, SEND)
    assert not ov["additive"] and not ov["floor_filter"]
    rows = [mk(False, 5e7)] * 4 + [mk(True, 5e7)] * 6                 # o2 60%: a FLOOR filter, leaves this path
    assert P.overlap_report(rows, {"2026-11-25"}, SEND)["floor_filter"]
    rows = [mk(False, -5e7)] * 9 + [mk(True, 5e7)]                    # o2 10% but the non-overlap subset loses
    assert not P.overlap_report(rows, {"2026-11-25"}, SEND)["additive"]


def good_leg(mean=0.01):
    return {"n": 40, "mean": mean, "ex_top3_total": 0.1, "majority_days_positive": True}


def k2_report(**over):
    c = {"stake0.25_d0": {"n": 40, "flat": good_leg(), "press": good_leg()}, "stake0.25_d60": {"n": 40, "flat": good_leg(), "press": good_leg()},
         "floor_overlap": {"o3": {"n": 20, "flat": good_leg(), "press": good_leg()}, "o2_share": 0.1, "additive": True, "floor_filter": False}}
    c.update(over)
    return {"mode": "design", "cells": {"c": c}}


def test_k2_passes_and_each_clause_kills():
    assert not P.k2_check(k2_report(), "c")["kill"]
    bad = lambda **kw: P.k2_check(k2_report(**kw), "c")                     # noqa: E731
    assert any("every cell" in r for r in bad(**{"stake0.25_d0": {"n": 40, "flat": good_leg(), "press": good_leg(-0.01)}})["reasons"])
    x = {"stake0.25_d0": {"n": 40, "flat": dict(good_leg(), ex_top3_total=-0.1), "press": good_leg()}, "stake0.25_d60": {"n": 40, "flat": good_leg(), "press": good_leg()}}
    assert any("flat ex-top-3" in r for r in bad(**x)["reasons"])
    x = {"stake0.25_d0": {"n": 40, "flat": good_leg(), "press": dict(good_leg(), majority_days_positive=False)}}
    assert any("press majority" in r for r in bad(**x)["reasons"])
    assert any("+60 s" in r for r in bad(**{"stake0.25_d60": {"n": 40, "flat": good_leg(-0.01), "press": good_leg()}})["reasons"])
    assert any("O3" in r for r in bad(**{"floor_overlap": {"o3": {"n": 0}, "o2_share": 0.1}})["reasons"])


def test_pick_with_passing_k2_is_loadable_and_write_pick_records_k2(tmp_path):
    rep = k2_report()
    rep["cells"] = {"b|E1d|H1h": rep["cells"]["c"]}
    for leg in ("flat", "press"):
        rep["cells"]["b|E1d|H1h"]["stake0.25_d0"][leg]["ci_lo"] = 0.002
    rp = tmp_path / "report.json"
    rp.write_text(json.dumps(rep))
    out = tmp_path / "pick.json"
    rec, sha = P.write_pick(str(rp), str(out), out_root=str(tmp_path))
    assert rec["k2"]["kill"] is False
    assert P.load_pick(str(out), sha, out_root=str(tmp_path))["cell"] == "b|E1d|H1h"


# ================================================================ review round 2: B1, O1, holdout completeness, v4, counts mode, conventions
def long_drained_world(hours_after=27):
    k = KNOWN // 1000
    return flat_prints(k - 3600, k + hours_after * 3600, q=100_000_000)


def test_same_pool_open_position_refuses_the_new_trade(tmp_path):
    root = tmp_path / "tapecopy"
    write_hours(root, long_drained_world())
    recs = {"M1": {"mint": "M1", "status": "graduated", "pool": POOL, "created_ms": KNOWN - 3 * 86400_000}}
    ev = [{"type": "E1d", "mint": "M1", "known_ms": KNOWN}, {"type": "E1d", "mint": "M1", "known_ms": KNOWN + 24 * H}]
    rep = P.price_run(ev, recs, str(root), ms("2026-11-23T00:00:00Z"), ms("2026-12-01T00:00:00Z"))
    cid = "a|E1d|FLOORv2_TP1.5_24h"
    assert rep["event_counts"]["same_pool_open"] == 1 and rep["event_counts"]["events_final"] == 2
    assert rep["n_rows_priced"] == 6                                      # 3 delays x 2 stakes for the FIRST event only; the second is refused in every leg
    for key in ("stake0.25_d0", "stake0.25_d60", "stake0.25_d300", "stake0.75_d0"):
        assert rep["cells"][cid][key]["n"] == 1


def test_same_pool_free_after_the_real_exit_instant(tmp_path):
    root = tmp_path / "tapecopy"
    write_hours(root, long_drained_world(60))
    recs = {"M1": {"mint": "M1", "status": "graduated", "pool": POOL, "created_ms": KNOWN - 3 * 86400_000}}
    ev = [{"type": "E1d", "mint": "M1", "known_ms": KNOWN}, {"type": "E1d", "mint": "M1", "known_ms": KNOWN + 25 * H}]
    rep = P.price_run(ev, recs, str(root), ms("2026-11-23T00:00:00Z"), ms("2026-12-01T00:00:00Z"))
    assert "same_pool_open" not in rep["event_counts"] and rep["n_rows_priced"] == 12


def test_o1_counts_triggers_not_filled_positions(tmp_path, monkeypatch):
    monkeypatch.setattr(P, "floor_positions", lambda *a, **k: [])           # no simulated position at all (busy / guarded / no_fill cases)
    rep = run_floor(tmp_path, True)
    ov = rep["cells"]["a|E1d|FLOORv2_TP1.5_24h"]["floor_overlap"]
    assert ov["o1_share"] == 1.0 and ov["o2_share"] == 0.0


def test_floor_rule_v4_and_schedule():
    assert P.floor_rule_at(P.FLOOR_V4_LIVE_MS - 1) == "v2" and P.floor_rule_at(P.FLOOR_V4_LIVE_MS) == "v4"
    assert P.floor_rule_at(0, "v4") == "v4" and P.floor_rule_at(10**13, "v2") == "v2"
    with pytest.raises(P.Refused):
        P.floor_rule_at(0, "v3")
    assert P.FLOOR_RULES["v4"] == {"q_star": 1_000_000_000.0, "tp": 1.3} and P.FLOOR_RULES["v2"]["tp"] == 1.5
    created = KNOWN - 3 * 86400_000
    ps = series([dict(r, quote_reserve=800_000_000) for r in floor_world(True)])    # vault 0.8 SOL: above v2's 0.5 cap, inside v4's 1.0 cap
    assert P.floor_triggers(ps, created, "v2") == [] and P.floor_triggers(ps, created, "v4") != []
    assert P.floor_triggers(ps, created, "scheduled") == []                          # KNOWN is before 2026-12-03T15:00Z: v2 is live


def test_floor_positions_use_the_tp_of_the_live_rule(monkeypatch):
    seen = []
    monkeypatch.setattr(P, "simulate", lambda ps, t, cell, *a, **k: (seen.append(cell["tp"]) or {"skip": "no_fill"}))
    ps = series(floor_world(True))
    trig = P.floor_triggers(ps, KNOWN - 3 * 86400_000)
    P.floor_positions(ps, trig[:1], 0, 1 << 60, SEND, None, (), P.DEFAULT_SCHEDULE, "v2")
    P.floor_positions(ps, trig[:1], 0, 1 << 60, SEND, None, (), P.DEFAULT_SCHEDULE, "v4")
    assert seen == [1.5, 1.3]


def test_holdout_refuses_incomplete_tapecopy_before_reading_anything(tmp_path):
    path, sha = make_pick(tmp_path)
    pk = P.load_pick(path, sha, out_root=str(tmp_path))
    root = tmp_path / "tapecopy"
    root.mkdir()
    fill_hours(root, ms("2026-12-03T00:00:00Z"), ms("2026-12-13T00:00:00Z"))
    victim = root / "tape-2026-12-13T20.jsonl"
    victim.unlink()                                                                  # the hour holding end + 20 h is not linked
    for f in root.iterdir():
        f.chmod(0)                                                                   # any open() would raise PermissionError: nothing may be read
    with pytest.raises(P.Refused) as ex:
        P.price_run([], {}, str(root), ms("2026-12-03T00:00:00Z"), ms("2026-12-13T00:00:00Z"), holdout=True, pick=pk)
    assert "1 missing" in str(ex.value) and "2026-12-13T20" in str(ex.value)
    for f in root.iterdir():
        f.chmod(0o644)
    assert P.missing_hours(str(root), ms("2026-12-03T00:00:00Z"), ms("2026-12-13T00:00:00Z")) == [ms("2026-12-13T20:00:00Z")]
    victim.write_text("")
    assert P.missing_hours(str(root), ms("2026-12-03T00:00:00Z"), ms("2026-12-13T00:00:00Z")) == []
    assert P.required_hours(ms("2026-12-03T00:00:00Z"), ms("2026-12-13T00:00:00Z"))[0] == ms("2026-12-03T00:00:00Z") - 49 * H


def count_world(tmp_path, poison=True):
    k = ms("2026-12-03T12:00:00.500Z")
    root = tmp_path / "tapecopy"
    write_hours(root, flat_prints(k // 1000 - 3600, k // 1000 + 3600, q=5_000_000_000))
    if poison:
        bad = root / "tape-2026-12-04T00.jsonl"
        bad.write_text("never opened\n")
        bad.chmod(0)
    recs = {"M1": {"mint": "M1", "status": "graduated", "pool": POOL, "created_ms": k - 3 * 86400_000},
            "M2": {"mint": "M2", "status": "graduated", "pool": POOL, "created_ms": k - 3 * 86400_000}}
    ev = [{"type": "E1d", "mint": "M1", "known_ms": k}, {"type": "E2d", "mint": "M2", "known_ms": k + 1000}]
    return root, recs, ev


def test_count_mode_reads_no_price_and_never_prices(tmp_path, monkeypatch):
    path, sha = make_pick(tmp_path, cell="b|E1d|H1h")
    pk = P.load_pick(path, sha, out_root=str(tmp_path))
    root, recs, ev = count_world(tmp_path)

    def boom(*a, **k):
        raise AssertionError("the counts mode must not price")
    monkeypatch.setattr(P, "simulate", boom)
    monkeypatch.setattr(P.A, "round_trip", boom)
    monkeypatch.setattr(P.A, "fail_legs", boom)
    res = P.count_holdout_events(ev, recs, str(root), ms("2026-12-03T00:00:00Z"), ms("2026-12-04T00:00:00Z"), pk)
    assert res["events_per_day"] == {"2026-12-03": 1} and res["events_total"] == 1 and res["verdict"] == "EXTEND_BY_WHOLE_UTC_DAYS"
    blob = json.dumps(res)
    assert not any(w in blob for w in ("pnl", "mean", "flat", "press", "ci_lo", "stake"))
    (root / "tape-2026-12-04T00.jsonl").chmod(0o644)


def test_count_mode_needs_pick_and_verdicts(tmp_path):
    with pytest.raises(P.Refused):
        P.load_pick(None, None)
    path, sha = make_pick(tmp_path, cell="b|E1d|H1h")
    pk = P.load_pick(path, sha, out_root=str(tmp_path))
    root, recs, ev = count_world(tmp_path, poison=False)
    with pytest.raises(P.Refused):
        P.count_holdout_events(ev, recs, str(root), ms("2026-11-23T00:00:00Z"), ms("2026-12-01T00:00:00Z"), pk)     # design window with a PICK
    r = P.count_holdout_events(ev, recs, str(root), ms("2026-12-03T00:00:00Z"), ms("2026-12-20T00:00:00Z"), pk)
    assert r["verdict"] == "NOT_DECIDABLE_AT_CAP"                                                                       # < 100 at the cap


def test_cli_count_and_ledger_pin(tmp_path, monkeypatch):
    path, sha = make_pick(tmp_path, cell="b|E1d|H1h")
    led = tmp_path / "ledger.md"
    led.write_text("| other | row |\n")
    with pytest.raises(P.Refused):
        P.check_pick_in_ledger(str(led), sha)
    led.write_text("| JUP-ORGANIC holdout | pick sha256 %s |\n" % sha)
    assert P.check_pick_in_ledger(str(led), sha)
    monkeypatch.setattr(P, "OUT_ROOT", str(tmp_path))
    with pytest.raises(SystemExit) as ex:                                                # wrong pin: refused before any tape work
        P.main(["count", "--run-dir", str(tmp_path), "--d0", "2026-12-03T00:00:00Z", "--end", "2026-12-04T00:00:00Z", "--pick", path, "--pick-sha256", "0" * 64, "--ledger", str(led)])
    assert "REFUSED" in str(ex.value)


def test_last_known_by_excludes_the_second_known_at_falls_in():
    ps = series(flat_prints(T0, END6))                      # prints on a 10 s grid; KNOWN = :00.500
    j = ps.last_known_by(KNOWN)
    assert ps.bt[j] == KNOWN // 1000 - 10                   # the print stamped KNOWN // 1000 may be up to 999 ms after known_at
    assert ps.bt[ps.last_at_or_before(KNOWN)] == KNOWN // 1000
    ps2 = series([trade(KNOWN // 1000 - 1), trade(KNOWN // 1000)])
    assert ps2.bt[ps2.last_known_by(KNOWN + 500)] == KNOWN // 1000    # whole second over at known_at + 0.5 s


def test_stop_exit_applies_the_print_before_the_sell():
    ps = falling_world(KNOWN // 1000 + 600)
    st = P.simulate(ps, KNOWN, CELL_SL, 0.25, 0, SEND)
    k = ps.bt.index(st["exit_bt"])
    e = ps.first_at_or_after(int(round((-(-KNOWN // 1000) + 6.9) * 1000)))
    Qe, Be, _ = ps.after(e)
    s = ps.after(ps.last_known_by(KNOWN))
    Qx, Bx, _ = ps.after(k)
    want, _ = A.round_trip(0.25e9, Qe, Be, s[0] / s[1], Qx, Bx, send=SEND)
    assert st["pnl"] == pytest.approx(float(want)) and st["exit_ms"] >= st["entry_bt"] * 1000


def test_report_only_505k_run_and_holdout_gate_075(tmp_path):
    root = tmp_path / "tapecopy"
    write_hours(root, flat_prints(T0, END6))
    recs = {"M1": {"mint": "M1", "status": "graduated", "pool": POOL, "created_ms": KNOWN - 3 * 86400_000}}
    rep = P.price_run([{"type": "E1d", "mint": "M1", "known_ms": KNOWN}], recs, str(root), ms("2026-11-23T00:00:00Z"), ms("2026-12-01T00:00:00Z"))
    c = rep["cells"]["b|E1d|H1h"]
    alt = c["report_only_send505000_stake0.25_d0"]
    assert alt["n"] == 1 and alt["flat"]["mean"] < c["stake0.25_d0"]["flat"]["mean"]
    assert rep["send_lamports"] == 160_000 and P.SEND_REPORT_ONLY == 505_000
    r2, recs2, evs2 = holdout_world(tmp_path)
    path, sha = make_pick(tmp_path)
    pk = P.load_pick(path, sha, out_root=str(tmp_path))
    h = P.price_run(evs2, recs2, str(r2), ms("2026-12-03T00:00:00Z"), ms("2026-12-13T00:00:00Z"), holdout=True, pick=pk)
    assert "gate_at_0.75" in h and not any(k.startswith("report_only") for k in h["cells"]["b|E1d|H1h"])
