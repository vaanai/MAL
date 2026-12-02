"""Tests for jup_organic_resolve on synthetic data only. No network, no real recorder rows, no tape."""
import base64
import json
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import jup_organic_resolve as J  # noqa: E402

MIN = 60_000
H = 3600_000
T0 = J.parse_iso_ms("2026-11-23T00:00:00Z")
DAY = 86400_000


def iso(ms):
    import datetime as dt
    return dt.datetime.fromtimestamp(ms / 1000, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def cycle_rows(i, start, trend=(), tokens=None, valid=True, step=15 * MIN):
    """rows of cycle i starting at T0 + i*step: list rows, token rows, then the header"""
    s = start + i * step
    rows = []
    fts = iso(s + 5000)
    for rank, m in enumerate(trend):
        rows.append({"mint": m, "ts": fts, "fetch_ts": fts, "source": "jupiter_list",
                     "fields": {"list": "toptrending", "rank": rank}})
    for m, sc in (tokens or {}).items():
        f = {"found": False} if sc is None else {"found": True, "organicScore": sc}
        rows.append({"mint": m, "ts": fts, "fetch_ts": fts, "source": "jupiter_token", "fields": f})
    rows.append({"mint": None, "ts": iso(s + 9000), "source": "recorder", "fields": {
        "kind": "cycle", "cycle_id": "%s#%d" % (iso(s), i), "start": iso(s),
        "lists_ok": [True, True] if valid else [True, False], "capped": False,
        "errors": [] if valid else ["x"], "lists_sha256": "ab" if valid else None}})
    return rows


def run(cycles):
    d = J.Detector()
    for rows in cycles:
        for r in rows:
            p = J.parse_row(r)
            if p:
                d.feed(p)
    return d.events


# ---------------------------------------------------------------- E1d, E2d, valid cycles
def test_e1d_needs_four_absent_valid_cycles():
    cs = [cycle_rows(i, T0) for i in range(4)] + [cycle_rows(4, T0, trend=["A"])]
    ev = run(cs)
    assert [(e["type"], e["mint"]) for e in ev] == [("E1d", "A")]
    assert ev[0]["known_ms"] == T0 + 4 * 15 * MIN + 5000          # fetch_ts, not cycle start


def test_e1d_not_with_only_three_prior_cycles():
    cs = [cycle_rows(i, T0) for i in range(3)] + [cycle_rows(3, T0, trend=["A"])]
    assert run(cs) == []


def test_e1d_blocked_if_mint_in_trending_within_four_cycles():
    cs = [cycle_rows(0, T0), cycle_rows(1, T0, trend=["A"]), cycle_rows(2, T0), cycle_rows(3, T0),
          cycle_rows(4, T0, trend=["A"])]
    assert run(cs) == []
    # cycle 9 (absent in 5..8, the 4 preceding cycles) is an event; cycle 8 would not be (A at 4)
    cs += [cycle_rows(i, T0) for i in range(5, 8)] + [cycle_rows(8, T0, trend=["A"])]
    assert run(cs) == []
    cs = cs[:-1] + [cycle_rows(8, T0)] + [cycle_rows(9, T0, trend=["A"])]
    assert [e["mint"] for e in run(cs)] == ["A"]


def test_e1d_blocked_by_invalid_or_gapped_cycle():
    cs = [cycle_rows(i, T0) for i in range(4)]
    cs[2] = cycle_rows(2, T0, valid=False)
    assert run(cs + [cycle_rows(4, T0, trend=["A"])]) == []
    # a 40 min hole between starts breaks contiguity
    cs = [cycle_rows(i, T0) for i in range(4)]
    late = cycle_rows(4, T0, trend=["A"])
    late = [dict(r) for r in late]
    cs2 = cs + [cycle_rows(6, T0, trend=["A"])]           # cycle 5 missing: gap 30 min
    assert run(cs2) == []
    assert late                                            # (silence unused)


def test_invalid_event_cycle_makes_no_event():
    cs = [cycle_rows(i, T0) for i in range(4)] + [cycle_rows(4, T0, trend=["A"], valid=False)]
    assert run(cs) == []


def test_e2d_cross_with_prior_one_or_two_cycles():
    cs = [cycle_rows(0, T0, tokens={"A": 40.0}), cycle_rows(1, T0, tokens={"A": 55.0})]
    ev = run(cs)
    assert [(e["type"], e["ge80"]) for e in ev] == [("E2d", False)]
    # prior two cycles earlier, nothing in between
    cs = [cycle_rows(0, T0, tokens={"A": 40.0}), cycle_rows(1, T0), cycle_rows(2, T0, tokens={"A": 85.0})]
    ev = run(cs)
    assert len(ev) == 1 and ev[0]["ge80"] is True
    # prior three cycles earlier: no event
    cs = [cycle_rows(0, T0, tokens={"A": 40.0}), cycle_rows(1, T0), cycle_rows(2, T0), cycle_rows(3, T0, tokens={"A": 60.0})]
    assert run(cs) == []


def test_e2d_requires_found_prior_and_prior_below_level_and_valid():
    assert run([cycle_rows(0, T0, tokens={"A": None}), cycle_rows(1, T0, tokens={"A": 60.0})]) == []
    assert run([cycle_rows(0, T0, tokens={"A": 50.0}), cycle_rows(1, T0, tokens={"A": 60.0})]) == []
    assert run([cycle_rows(0, T0, tokens={"A": 40.0}, valid=False), cycle_rows(1, T0, tokens={"A": 60.0})]) == []


def test_e3_verified_turn_is_not_an_event():
    a = cycle_rows(0, T0, tokens={"A": 10.0})
    b = cycle_rows(1, T0, tokens={"A": 10.0})
    for r in a[:-1]:
        r["fields"]["isVerified"] = False
    for r in b[:-1]:
        r["fields"]["isVerified"] = True
    assert run([a, b]) == []


# ---------------------------------------------------------------- refractory / filters / counts
def grad(pool="P", created=T0 - 3 * DAY, source="tape"):
    return {"status": "graduated", "reason": None, "curve_complete": True, "pool": pool, "created_ms": created,
            "source": source, "agree": None, "mint": "x"}


def ev(mint, t, ms, **kw):
    return dict({"type": t, "mint": mint, "known_ms": ms, "cycle_id": "c"}, **kw)


def test_refractory_24h_first_event_wins():
    d0 = J.day_start_ms("2026-11-23")
    recs = {"A": grad()}
    evs = [ev("A", "E1d", d0 + H), ev("A", "E2d", d0 + 10 * H, ge80=False), ev("A", "E1d", d0 + H + 24 * H)]
    res = J.count_events(evs, recs, d0, d0 + 3 * DAY, [])
    d23, d24 = res["days"]["2026-11-23"], res["days"]["2026-11-24"]
    assert d23["final_total"] == 1 and d23["final_E1d"] == 1 and d23["repeat_suppressed"] == 1
    assert d24["final_total"] == 1                      # exactly 24 h later is a new event
    assert d24.get("repeat_suppressed", 0) == 0


def test_refractory_is_per_mint():
    d0 = J.day_start_ms("2026-11-23")
    recs = {"A": grad(), "B": grad()}
    res = J.count_events([ev("A", "E1d", d0 + H), ev("B", "E1d", d0 + 2 * H)], recs, d0, d0 + DAY, [])
    assert res["days"]["2026-11-23"]["final_total"] == 2


def test_age_filter_24h_at_known_at():
    d0 = J.day_start_ms("2026-11-23")
    t = d0 + 6 * H
    recs = {"Y": grad(created=t - 24 * H + 1), "O": grad(created=t - 24 * H), "F": grad(created=t + 1)}
    res = J.count_events([ev("Y", "E1d", t), ev("O", "E1d", t), ev("F", "E1d", t)], recs, d0, d0 + DAY, [])
    d = res["days"]["2026-11-23"]
    assert d["aged_events"] == 1 and d["young_events"] == 2 and d["final_total"] == 1


def test_graduation_filter_and_unresolved_counts():
    d0 = J.day_start_ms("2026-11-23")
    recs = {"G": grad(), "N": {"status": "not_graduated", "reason": "no_curve", "mint": "N"},
            "U": {"status": "unresolved", "reason": "rpc_error_curve", "mint": "U"}}
    res = J.count_events([ev("G", "E1d", d0 + H), ev("N", "E1d", d0 + H), ev("U", "E1d", d0 + H),
                          ev("Z", "E1d", d0 + H)], recs, d0, d0 + DAY, [])
    d = res["days"]["2026-11-23"]
    assert (d["graduated_events"], d["not_graduated_events"], d["unresolved_events"]) == (1, 1, 2)
    assert res["unresolved_mints"] == 2 and res["candidate_event_mints"] == 4
    assert res["verdict"] == "K1_BLOCKED_unresolved_over_10pct"      # also: single day, but K1 wins before the bar


def _days_with(n_per_day, days, unresolved_extra=0):
    d0 = J.day_start_ms("2026-11-23")
    evs, recs = [], {}
    for di in range(days):
        for k in range(n_per_day[di]):
            m = "m%d_%d" % (di, k)
            recs[m] = grad()
            evs.append(ev(m, "E1d", d0 + di * DAY + (k + 1) * H))
    return d0, evs, recs


def test_bar_median_pass_and_kill():
    d0, evs, recs = _days_with([3, 3, 2, 5], 4)
    res = J.count_events(evs, recs, d0, d0 + 4 * DAY, [])
    assert res["median_final_per_complete_day"] == 3 and res["verdict"] == "BAR_PASS_median_at_least_3"
    d0, evs, recs = _days_with([3, 2, 2, 5], 4)
    res = J.count_events(evs, recs, d0, d0 + 4 * DAY, [])
    assert res["median_final_per_complete_day"] == 2.5 and res["verdict"] == "K0_KILL_median_below_3"


def test_complete_days_exclude_partial_gap_and_open_days():
    gap = J.parse_gaps(["2026-11-26T07:36:00Z/2026-11-26T20:38:00Z"])
    d0 = J.parse_iso_ms("2026-11-22T12:00:00Z")
    end = J.parse_iso_ms("2026-11-28T00:00:00Z")
    assert J.complete_days(d0, end, gap) == ["2026-11-23", "2026-11-24", "2026-11-25", "2026-11-27"]
    assert J.complete_days(d0, end, gap, ("2026-11-24",)) == ["2026-11-23", "2026-11-25", "2026-11-27"]


def test_events_inside_a_gap_or_window_edge_are_dropped():
    gap = J.parse_gaps(["2026-11-26T07:36:00Z/2026-11-26T20:38:00Z"])
    d0, end = J.parse_iso_ms("2026-11-23T00:00:00Z"), J.parse_iso_ms("2026-12-01T00:00:00Z")
    e = [ev("A", "E1d", J.parse_iso_ms("2026-11-26T08:00:00Z")), ev("B", "E1d", d0 - 1),
         ev("C", "E1d", end), ev("D", "E1d", d0)]
    assert [x["mint"] for x in J.window_events(e, d0, end, gap)] == ["D"]


def test_e1d_prior_token_disclosure_counted():
    d0 = J.day_start_ms("2026-11-23")
    recs = {"A": grad(), "B": grad()}
    res = J.count_events([ev("A", "E1d", d0 + H, had_prior_token=True), ev("B", "E1d", d0 + 2 * H, had_prior_token=False)],
                         recs, d0, d0 + DAY, [])
    assert res["e1d_prior_token_disclosure"] == {"E1d_total": 2, "E1d_with_prior_token_row": 1}


# ---------------------------------------------------------------- no price field is read
class Spy(dict):
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.touched = set()

    def get(self, k, default=None):
        self.touched.add(k)
        return super().get(k, default)

    def __getitem__(self, k):
        self.touched.add(k)
        return super().__getitem__(k)

    def __iter__(self):
        raise AssertionError("iterated over fields")

    def items(self):
        raise AssertionError("items() on fields")

    def keys(self):
        raise AssertionError("keys() on fields")

    def values(self):
        raise AssertionError("values() on fields")


def test_no_price_field_is_read_from_recorder_rows():
    poison = {"usdPrice": 1.0, "liquidity": 5, "volume24h": 7, "priceChange": 2, "tags": ["x"], "holderCount": 9}
    rows = [
        {"mint": "A", "ts": iso(T0), "fetch_ts": iso(T0), "source": "jupiter_list",
         "fields": Spy(dict({"list": "toptrending", "rank": 1, "organicScore": 3}, **poison))},
        {"mint": "A", "ts": iso(T0), "fetch_ts": iso(T0), "source": "jupiter_token",
         "fields": Spy(dict({"found": True, "organicScore": 51.0}, **poison))},
        {"mint": None, "ts": iso(T0), "source": "recorder",
         "fields": Spy(dict({"kind": "cycle", "cycle_id": "c#1", "start": iso(T0), "lists_ok": [True, True],
                             "capped": False, "errors": [], "lists_sha256": "x"}, **poison))},
    ]
    parsed = [J.parse_row(r) for r in rows]
    assert all(parsed)
    touched = set().union(*(r["fields"].touched for r in rows))
    allowed = set(J.LIST_FIELDS) | set(J.TOKEN_FIELDS) | set(J.HEADER_FIELDS)
    assert touched <= allowed
    assert not touched & set(poison)
    for p in parsed:
        assert not set(p) & set(poison)


def test_resolution_record_has_no_price_or_reserve_keys():
    net, derive = FakeNet(), FakeDerive()
    mint = "MintAAA"
    net.curve[derive.curve_pda(mint)] = (J.PUMP_PROGRAM, b"\x01")
    net.pool[derive.pool_pda(mint)] = (J.PUMPSWAP_PROGRAM, pool_blob(mint))
    recs, _ = J.resolve_mints([mint], net, derive, {derive.pool_pda(mint): T0})
    assert set(recs[mint]) == {"mint", "status", "reason", "curve_complete", "pool", "created_ms", "source", "agree"}


# ---------------------------------------------------------------- path refusals
def test_path_refusals(tmp_path):
    root = tmp_path / "tapecopy"
    root.mkdir()
    ok = root / "creations.jsonl"
    ok.write_text("")
    assert J.tape_index_ok(str(ok), str(root)) is None
    # a tape-* hour file under the root is refused by name
    assert "tape-*" in J.tape_index_ok(str(root / "tape-2026-11-23T01.jsonl.zst"), str(root))
    # outside the root
    assert "not under an allowed root" in J.tape_index_ok(str(tmp_path / "other.jsonl"), str(root))
    # hv7 and every item of the refuse list
    for bad in ("/data2/mal/arena-tip-feed/hv7/tape-2026-11-23T01.jsonl.zst", "/var/lib/mal/sealed/x/creations.jsonl",
                "/var/lib/mal-live/x", "/data2/mal/scratch/jup-organic/tapecopy/arena/tape/a.jsonl",
                "/data2/mal/scratch/jup-organic/tapecopy/arena-mirror/a", "/data2/mal/scratch/jup-organic/tapecopy/meta-capture/a",
                "/data2/mal/scratch/jup-organic/tapecopy/walk2/a", "/data2/mal/scratch/jup-organic/tapecopy/probe/a",
                "/data2/mal/scratch/jup-organic/tapecopy/hv4/a", "/data2/mal/scratch/jup-organic/tapecopy/q50/a",
                "/data2/mal/scratch/jup-organic/tapecopy/forward-1016/a", "/data2/mal/scratch/jup-organic/tapecopy/floor-cpmm/a",
                "/data2/mal/scratch/jup-organic/tapecopy/floor-open-sim/a", "/data2/mal/scratch/jup-organic/tapecopy/osb-x/a",
                "/data/mal/blocks/forward-1016/trades/x", "/data2/mal/arena-tip-feed/hv7"):
        assert J.tape_index_ok(bad) is not None, bad
    # the refuse list wins even when the path is under the allowed root string
    assert J.refusal("/data2/mal/scratch/jup-organic/tapecopy/osb/a", (J.TAPECOPY_ROOT,)) is not None


def test_symlink_out_of_root_is_refused(tmp_path):
    root = tmp_path / "tapecopy"
    root.mkdir()
    outside = tmp_path / "elsewhere.jsonl"
    outside.write_text("")
    link = root / "creations.jsonl"
    os.symlink(outside, link)
    assert "not under an allowed root" in J.tape_index_ok(str(link), str(root))
    with pytest.raises(SystemExit):
        J.load_tape_index(str(link), str(root))


def test_signals_dir_refused_outside_root(tmp_path):
    with pytest.raises(SystemExit):
        list(J.iter_rows(str(tmp_path)))
    with pytest.raises(SystemExit):
        list(J.iter_rows("/data2/mal/arena-tip-feed/hv7"))


def test_out_dir_refused_inside_tapecopy_or_elsewhere():
    assert J.out_ok(J.TAPECOPY_ROOT + "/out") is not None
    assert J.out_ok("/tmp/x") is not None
    assert J.out_ok(J.OUT_ROOT + "/step2a") is None


def test_iter_rows_reads_under_allowed_root(tmp_path):
    d = tmp_path / "out"
    d.mkdir()
    rows = cycle_rows(0, T0, trend=["A"])
    (d / "signals-20261123.jsonl").write_text("\n".join(json.dumps(r) for r in rows) + "\nnot json\n")
    got = list(J.iter_rows(str(d), roots=(str(tmp_path),)))
    assert [r["source"] for r in got] == ["jupiter_list", "recorder"]


# ---------------------------------------------------------------- resolver
class FakeDerive:
    def curve_pda(self, m):
        if m == "BAD":
            raise ValueError("bad")
        return "curve:" + m

    def pool_pda(self, m):
        return "pool:" + m

    def b58(self, raw):
        t = raw.rstrip(b"\0").decode()
        return J.WSOL if t == "WSOL" else t


class FakeNet:
    def __init__(self):
        self.curve = {}
        self.pool = {}
        self.sigs = {}
        self.jup = {}
        self.rpc_calls = {}
        self.jup_log = []
        self.fail_curve = False

    def rpc(self, method, params):
        self.rpc_calls[method] = self.rpc_calls.get(method, 0) + 1
        if method == "getMultipleAccounts":
            keys, cfg = params
            if self.fail_curve and keys and keys[0].startswith("curve:"):
                raise RuntimeError("boom")
            tbl = self.curve if keys and keys[0].startswith("curve:") else self.pool
            sl = cfg["dataSlice"]
            vals = []
            for k in keys:
                if k not in tbl:
                    vals.append(None)
                    continue
                owner, data = tbl[k]
                vals.append({"owner": owner, "data": [base64.b64encode(data).decode(), "base64"]})
            return {"value": vals, "slice": sl}
        if method == "getSignaturesForAddress":
            return self.sigs.get(params[0], [])
        raise AssertionError(method)

    def jup_search(self, mints):
        self.jup_log.append({"n_mints": len(mints), "status": 200})
        return [self.jup[m] for m in mints if m in self.jup]


def pool_blob(mint, quote=None):
    return mint.encode().ljust(32, b"\0") + (quote or "WSOL").encode().ljust(32, b"\0")


def setup_grad(net, d, mint, complete=True, quote=None, pool_owner=None):
    net.curve[d.curve_pda(mint)] = (J.PUMP_PROGRAM, b"\x01" if complete else b"\x00")
    if complete:
        net.pool[d.pool_pda(mint)] = (pool_owner or J.PUMPSWAP_PROGRAM, pool_blob(mint, quote))


def test_graduation_cases():
    n, d = FakeNet(), FakeDerive()
    setup_grad(n, d, "G")
    setup_grad(n, d, "INC", complete=False)
    setup_grad(n, d, "RAY", quote="OtherQuote")
    setup_grad(n, d, "OWN", pool_owner="someone")
    n.curve[d.curve_pda("NOPOOL")] = (J.PUMP_PROGRAM, b"\x01")
    g = J.check_graduation(["G", "INC", "RAY", "OWN", "NOPOOL", "ABSENT", "BAD"], n, d)
    st = {m: (g[m]["status"], g[m]["reason"]) for m in g}
    assert st["G"] == ("graduated", None) and g["G"]["pool"] == "pool:G"
    assert st["INC"] == ("not_graduated", "curve_incomplete")
    assert st["RAY"] == ("not_graduated", "pool_not_wsol_pair_of_mint")     # venue guard: non-WSOL quote
    assert st["OWN"] == ("not_graduated", "pool_bad_owner_or_size")
    assert st["NOPOOL"] == ("not_graduated", "no_canonical_pool")
    assert st["ABSENT"] == ("not_graduated", "no_curve")
    assert st["BAD"] == ("unresolved", "bad_mint")


def test_rpc_failure_is_unresolved_not_not_graduated():
    n, d = FakeNet(), FakeDerive()
    n.fail_curve = True
    g = J.check_graduation(["G"], n, d)
    assert g["G"]["status"] == "unresolved"


def jtok(m, pool, ms):
    import datetime as dt
    return {"id": m, "graduatedPool": pool, "graduatedAt": dt.datetime.fromtimestamp(ms / 1000, dt.timezone.utc).isoformat()}


def test_sources_tape_first_then_jupiter_when_agreement_ok():
    n, d = FakeNet(), FakeDerive()
    mints = ["M%d" % i for i in range(20)]
    for m in mints:
        setup_grad(n, d, m)
    created = {m: T0 - 5 * DAY + i * H for i, m in enumerate(mints)}
    idx = {"pool:" + m: created[m] for m in mints[:10]}                 # tape covers 10
    for m in mints:
        n.jup[m] = jtok(m, "pool:" + m, created[m] + (30_000 if m in mints[:10] else 0))
    recs, s = J.resolve_mints(mints, n, d, idx)
    assert s["agree_n"] == 10 and s["agree_ok"] == 10 and not s["jupiter_banned"]
    assert all(recs[m]["source"] == "tape" and recs[m]["agree"] is True for m in mints[:10])
    assert all(recs[m]["source"] == "jupiter" and recs[m]["created_ms"] == created[m] for m in mints[10:])
    assert "getSignaturesForAddress" not in n.rpc_calls


def test_jupiter_banned_below_95pct_agreement_falls_to_rpc():
    n, d = FakeNet(), FakeDerive()
    mints = ["M%d" % i for i in range(20)]
    for m in mints:
        setup_grad(n, d, m)
    idx = {"pool:" + m: T0 for m in mints[:10]}
    for i, m in enumerate(mints):
        n.jup[m] = jtok(m, "pool:" + m, T0 + (10 * MIN if i < 2 else 0))  # 2 of 10 disagree: 80%
        n.sigs["pool:" + m] = [{"signature": "s", "blockTime": 1_700_000_000}]
    recs, s = J.resolve_mints(mints, n, d, idx)
    assert s["jupiter_banned"] and s["agree_ok"] == 8 and s["agree_n"] == 10
    assert [recs[m]["agree"] for m in mints[:2]] == [False, False]
    assert all(recs[m]["source"] == "rpc" and recs[m]["created_ms"] == 1_700_000_000_000 for m in mints[10:])


def test_no_overlap_cannot_show_95pct_so_jupiter_banned():
    n, d = FakeNet(), FakeDerive()
    setup_grad(n, d, "A")
    n.jup["A"] = jtok("A", "pool:A", T0)
    n.sigs["pool:A"] = [{"signature": "s", "blockTime": 1_700_000_000}]
    recs, s = J.resolve_mints(["A"], n, d, None)
    assert s["jupiter_banned"] and recs["A"]["source"] == "rpc"


def test_jupiter_graduated_pool_must_equal_our_pool():
    n, d = FakeNet(), FakeDerive()
    mints = ["A", "B"]
    for m in mints:
        setup_grad(n, d, m)
    idx = {"pool:B": T0}
    n.jup["A"] = jtok("A", "pool:OTHER", T0)
    n.jup["B"] = jtok("B", "pool:B", T0)
    n.sigs["pool:A"] = [{"signature": "s", "blockTime": 1_700_000_000}]
    recs, s = J.resolve_mints(mints, n, d, idx)
    assert recs["A"]["source"] == "rpc" and recs["B"]["source"] == "tape"


def test_oldest_signature_paging_and_unresolved():
    n, d = FakeNet(), FakeDerive()
    setup_grad(n, d, "A")
    setup_grad(n, d, "B")
    n.sigs["pool:A"] = []                                   # no signature: unresolved
    n.sigs["pool:B"] = [{"signature": "s", "blockTime": None}]   # no block time: unresolved
    recs, _ = J.resolve_mints(["A", "B"], n, d, None)
    assert recs["A"]["status"] == "unresolved" and recs["A"]["reason"] == "no_created_time"
    assert recs["B"]["status"] == "unresolved"


def test_write_and_read_resolutions_roundtrip_sha(tmp_path):
    recs = {"A": {"mint": "A", "status": "graduated", "reason": None, "curve_complete": True, "pool": "P",
                  "created_ms": 5, "source": "tape", "agree": None}}
    s1 = J.write_resolutions(recs, {"x": 1}, str(tmp_path))
    assert J.read_resolutions(str(tmp_path)) == recs
    s2 = J.write_resolutions(recs, {"x": 1}, str(tmp_path))
    assert s1["mints_sha256"] == s2["mints_sha256"]
    assert json.loads((tmp_path / "manifest.json").read_text())["mints_sha256"] == s1["mints_sha256"]


def test_real_derive_returns_base58_strings():
    pytest.importorskip("solders")
    d = J.Derive()
    c, p = d.curve_pda(J.WSOL), d.pool_pda(J.WSOL)
    assert isinstance(c, str) and isinstance(p, str) and c != p
    assert d.b58(bytes(32)) == "11111111111111111111111111111111"
