"""first_send_ms_seed / first_send_ms_restore: the canary clock is never reset or extended by a restart on a fresh state_dir. Synthetic only: no key, no network, no live file.

  /data/mal/venv/bin/python -m pytest tools/test_floor_first_send_seed.py
"""

from __future__ import annotations

import json
import types

import pytest

from tools import arena_live_bridge as B
from tools import floor_arena_executor as F
from tools import floor_lane_executor as X
from tools import probe_executor as pe
from tools.test_floor_arena_executor import Clock, Log, SHA40, cfg_dict, _env  # noqa: F401  (autouse fixture)
from tools.test_floor_lane_executor import (DRIFT_MARK0, DriftInner, STAKE, T0, drift_quote, lane_raw, write_live_ok)
from tools.test_arena_rule_l1 import H0

SEED = 1795474156320  # the approved canary start, 2026-11-23T22:49:16.320Z
LATER = 1796316408064  # the value the fresh-state restart stamped
NOW = LATER + 86_400_000  # a clock after both values: a seed is never in the future


def fs_path(tmp, mode="live"):
    return tmp / "state" / f"floor-state-{mode}.json"


def write_fs(tmp, first, mode="live"):
    p = fs_path(tmp, mode)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"schema": F.FS_SCHEMA, "first_send_ms": first, "gap_hold_until_ms": 0, "starts_seen": 0, "gaps": [], "exits_not_followed": {}, "late_exits": []}))


def read_fs(tmp):
    return json.loads(fs_path(tmp).read_text())


def lane_bridge(tmp, clk, raw=None, inner=None, **kw):
    write_live_ok(tmp)
    raw = raw or lane_raw(tmp)
    cfg, lane, live_ok = X.make_config(raw)
    port = X.FloorLanePort(inner or DriftInner(), cfg)
    port.max_entry_drift_bps = X.parse_max_entry_drift_bps(raw)
    seed, restore = F.first_send_seed(raw)
    return X.FloorLaneBridge(cfg, port, lane, now_ms=clk, live_ok_path=live_ok, root_checks=False, first_send_seed=seed, first_send_restore=restore, **kw)


# ---------------------------------------------------------------------------------------- config parsing
def test_parse_absent_is_none_false():
    assert F.first_send_seed({}) == (None, False)
    assert F.first_send_seed({"first_send_ms_seed": None}) == (None, False)
    assert F.first_send_seed({"first_send_ms_seed": SEED}) == (SEED, False)
    assert F.first_send_seed({"first_send_ms_seed": SEED, "first_send_ms_restore": True}) == (SEED, True)


@pytest.mark.parametrize("raw", [{"first_send_ms_seed": 0}, {"first_send_ms_seed": -5}, {"first_send_ms_seed": True}, {"first_send_ms_seed": 1.5}, {"first_send_ms_seed": "1"},
                                 {"first_send_ms_restore": True}, {"first_send_ms_restore": False}, {"first_send_ms_seed": SEED, "first_send_ms_restore": 1}])
def test_parse_refuses_bad(raw):
    with pytest.raises(ValueError):
        F.first_send_seed(raw)


def test_make_config_validates_the_key(tmp_path):
    with pytest.raises(ValueError):
        X.make_config(lane_raw(tmp_path, first_send_ms_seed=-1))
    X.make_config(lane_raw(tmp_path, first_send_ms_seed=SEED))


# ---------------------------------------------------------------------------------------- bridge: states
def test_fresh_state_with_seed_is_seeded_and_written_before_any_row(tmp_path):
    br = lane_bridge(tmp_path, Clock(NOW), lane_raw(tmp_path, first_send_ms_seed=SEED))
    assert br.fs["first_send_ms"] == SEED and br.first_send_source == "seeded"
    assert read_fs(tmp_path)["first_send_ms"] == SEED  # on disk already
    assert br.first_send_start_fields() == f" first_send_ms_source=seeded first_send_ms={SEED}"


def test_refused_attempt_on_fresh_state_keeps_the_seed(tmp_path, monkeypatch):
    """The 12-03 failure: an entry_drift-refused first attempt used to stamp now. With the seed it must not."""
    monkeypatch.setattr(pe, "entry_quote", lambda snap, spend: drift_quote(DRIFT_MARK0, 0.5))
    clk = Clock(T0)
    seed = T0 - 86_400_000  # inside the 14-day canary window of the test clock, so the attempt is not refused as canary_expired
    br = lane_bridge(tmp_path, clk, lane_raw(tmp_path, first_send_ms_seed=seed, max_entry_drift_bps=100))
    lg = Log(tmp_path)
    lg.start(T0 - 1000)
    lg.entry(T0, "o1", pool="P", mark0=DRIFT_MARK0)
    for r in br.read_new_rows():
        clk.t = r["ms"] + 50
        br.handle_row(r)
    br._save()
    assert br.state.counts.get("port_refused_buy") == 1  # the attempt happened and the drift guard refused it (attempts counter is undone by the lane)
    assert br.fs["first_send_ms"] == seed and read_fs(tmp_path)["first_send_ms"] == seed


def test_same_scenario_without_seed_stamps_now_unchanged(tmp_path, monkeypatch):
    """No key: today's behaviour (the first attempt stamps now). Pins the pre-change semantics."""
    monkeypatch.setattr(pe, "entry_quote", lambda snap, spend: drift_quote(DRIFT_MARK0, 0.5))
    clk = Clock(T0)
    br = lane_bridge(tmp_path, clk, lane_raw(tmp_path, max_entry_drift_bps=100))
    assert br.first_send_source == "fresh" and br.first_send_start_fields() == "" and br.fs["first_send_ms"] is None
    lg = Log(tmp_path)
    lg.start(T0 - 1000)
    lg.entry(T0, "o1", pool="P", mark0=DRIFT_MARK0)
    for r in br.read_new_rows():
        clk.t = r["ms"] + 50
        br.handle_row(r)
    assert br.fs["first_send_ms"] == T0 + 50


def test_no_key_does_not_write_state_at_startup(tmp_path):
    br = lane_bridge(tmp_path, Clock(T0))
    assert br.first_send_seed is None and br.fs["first_send_ms"] is None
    assert br.first_send_start_fields() == ""
    br.release_lane_lock()
    write_fs(tmp_path, LATER)
    br2 = lane_bridge(tmp_path, Clock(T0))
    assert br2.fs["first_send_ms"] == LATER and br2.first_send_source == "state"


def test_state_equal_to_seed_is_no_change(tmp_path):
    write_fs(tmp_path, SEED)
    before = fs_path(tmp_path).read_bytes()
    br = lane_bridge(tmp_path, Clock(NOW), lane_raw(tmp_path, first_send_ms_seed=SEED))
    assert br.first_send_source == "state" and br.fs["first_send_ms"] == SEED
    assert fs_path(tmp_path).read_bytes() == before  # not rewritten by the seed path


def test_state_later_than_seed_refuses_without_restore(tmp_path):
    write_fs(tmp_path, LATER)
    with pytest.raises(SystemExit, match="first_send_ms_state_differs_from_seed"):
        lane_bridge(tmp_path, Clock(NOW), lane_raw(tmp_path, first_send_ms_seed=SEED))
    assert read_fs(tmp_path)["first_send_ms"] == LATER  # untouched


def test_state_later_than_seed_with_restore_moves_back_and_logs(tmp_path):
    write_fs(tmp_path, LATER)
    br = lane_bridge(tmp_path, Clock(NOW), lane_raw(tmp_path, first_send_ms_seed=SEED, first_send_ms_restore=True))
    assert br.first_send_source == "restored" and br.fs["first_send_ms"] == SEED
    assert read_fs(tmp_path)["first_send_ms"] == SEED
    rows = [json.loads(x) for x in br.log_path.read_text().splitlines()]
    row = [r for r in rows if r.get("kind") == "first_send_seed"][0]
    assert row["source"] == "restored" and row["replaced_ms"] == LATER and row["seed_ms"] == SEED
    assert "first_send_ms_source=restored" in br.first_send_start_fields()


@pytest.mark.parametrize("restore", [False, True])
def test_seed_later_than_state_always_refuses(tmp_path, restore):
    """The clock is never extended, restore flag or not."""
    write_fs(tmp_path, SEED)
    with pytest.raises(SystemExit, match="first_send_ms_seed_later_than_state"):
        lane_bridge(tmp_path, Clock(NOW), lane_raw(tmp_path, first_send_ms_seed=LATER, first_send_ms_restore=restore))
    assert read_fs(tmp_path)["first_send_ms"] == SEED


def test_restore_without_seed_refused_at_bridge(tmp_path):
    cfg = F.make_config(cfg_dict(tmp_path))
    with pytest.raises(SystemExit, match="first_send_ms_restore without seed"):
        F.FloorBridge(cfg, B.DryPort(cfg.dry_balance_lamports), now_ms=Clock(H0), first_send_restore=True)


def test_dry_floor_bridge_seed_and_default(tmp_path):
    cfg = F.make_config(cfg_dict(tmp_path, first_send_ms_seed=SEED))
    br = F.FloorBridge(cfg, B.DryPort(cfg.dry_balance_lamports), now_ms=Clock(NOW), first_send_seed=SEED)
    assert br.fs["first_send_ms"] == SEED and br.first_send_source == "seeded"


def test_seeded_clock_expires_on_the_seed_not_on_a_later_stamp(tmp_path):
    """canary_expired runs from the seed: an entry past seed + canary_max_ms is refused as canary_expired."""
    cm = 30 * 86_400_000
    seed = T0 - cm - 10_000
    clk = Clock(T0)
    br = lane_bridge(tmp_path, clk, lane_raw(tmp_path, first_send_ms_seed=seed, canary_max_ms=cm))
    lg = Log(tmp_path)
    lg.start(T0 - 1000)
    lg.entry(T0, "o1", pool="P")
    for r in br.read_new_rows():
        clk.t = r["ms"] + 50
        br.handle_row(r)
    assert br.state.counts.get("refused_canary_expired") == 1 and br.fs["first_send_ms"] == seed


# ---------------------------------------------------------------------------------------- reviewer additions
def test_future_seed_refused_on_fresh_state(tmp_path):
    with pytest.raises(SystemExit, match="first_send_ms_seed_in_future"):
        lane_bridge(tmp_path, Clock(T0), lane_raw(tmp_path, first_send_ms_seed=T0 + 1))
    assert not fs_path(tmp_path).exists()


def test_seed_equal_to_now_is_allowed(tmp_path):
    br = lane_bridge(tmp_path, Clock(T0), lane_raw(tmp_path, first_send_ms_seed=T0))
    assert br.fs["first_send_ms"] == T0


@pytest.mark.parametrize("bad", [True, False, 0, -1, 1.5, "1795474156320"])
def test_constructor_refuses_bad_seed(tmp_path, bad):
    cfg = F.make_config(cfg_dict(tmp_path))
    with pytest.raises(SystemExit, match="first_send_ms_seed"):
        F.FloorBridge(cfg, B.DryPort(cfg.dry_balance_lamports), now_ms=Clock(NOW), first_send_seed=bad)
    assert not fs_path(tmp_path).exists()


@pytest.mark.parametrize("bad", [1, "true", None, 0.0, [True]])
def test_parse_refuses_non_bool_restore(bad):
    with pytest.raises(ValueError, match="first_send_ms_restore"):
        F.first_send_seed({"first_send_ms_seed": SEED, "first_send_ms_restore": bad})


@pytest.mark.parametrize("restore", [False, True])
@pytest.mark.parametrize("bad", [True, False, "5", 1.5, [1]])
def test_state_invalid_branch_exact_reason(tmp_path, bad, restore):
    write_fs(tmp_path, bad, "dry")  # the dry FloorBridge reads floor-state-dry.json
    before = fs_path(tmp_path, "dry").read_bytes()
    cfg = F.make_config(cfg_dict(tmp_path))
    with pytest.raises(SystemExit, match="first_send_ms_state_invalid"):
        F.FloorBridge(cfg, B.DryPort(cfg.dry_balance_lamports), now_ms=Clock(NOW), first_send_seed=SEED, first_send_restore=restore)
    assert fs_path(tmp_path, "dry").read_bytes() == before


def test_start_line_text_exact_for_each_source(tmp_path):
    br = lane_bridge(tmp_path, Clock(T0), lane_raw(tmp_path, first_send_ms_seed=T0 - 5))
    assert br.first_send_start_fields() == f" first_send_ms_source=seeded first_send_ms={T0 - 5}"
    br.release_lane_lock()
    br = lane_bridge(tmp_path, Clock(T0), lane_raw(tmp_path, first_send_ms_seed=T0 - 5))
    assert br.first_send_start_fields() == f" first_send_ms_source=state first_send_ms={T0 - 5}"
    br.release_lane_lock()
    write_fs(tmp_path, T0 - 1)
    br = lane_bridge(tmp_path, Clock(T0), lane_raw(tmp_path, first_send_ms_seed=T0 - 5, first_send_ms_restore=True))
    assert br.first_send_start_fields() == f" first_send_ms_source=restored first_send_ms={T0 - 5}"
