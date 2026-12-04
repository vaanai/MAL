"""osb_reprice_proof: synthetic book dir only (rows from ArenaEngine.build_rows on invented states; no real ledger, tape, recon or host path)."""
import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts" / "ops"))
import osb_reprice_proof as P  # noqa: E402
from tools.test_osb_reprice import RUNGS, LAT, STATE_FIXTURES, engine_rows, synth_state  # noqa: E402

SEND = 160_000


def excluded_rows(pid, stakes=RUNGS):
    return [{"kind": "excluded", "position_id": pid, "stake_sol": s, "exclusion_reason": "feed_gap", "legs": None, "calc": None} for s in stakes]


def write_book(tmp, rows, name="book"):
    d = tmp / name / "ledger" / "bot1"
    d.mkdir(parents=True)
    (d / "trades-2026-11-20.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows) + '{"kind": "trade", "half": ')  # last line has no newline: a half-written row
    mp = tmp / "manifest.json"
    mp.write_text(json.dumps({"stakes_sol": list(RUNGS), "send_lamports": SEND}))
    return tmp / name, mp


def rows_fixture():
    rows = []
    for i, name in enumerate(sorted(STATE_FIXTURES)):
        prog, kw = STATE_FIXTURES[name]
        rows += [{"kind": "open", "position_id": "p%d" % i}] + engine_rows(synth_state(**kw), prog=prog, pid="p%d" % i)
    return rows + excluded_rows("x1")


N_POS = len(STATE_FIXTURES)


def run(tmp, rows, capsys, *extra):
    book, mp = write_book(tmp, rows)
    rc = P.main(["--book", str(book), "--manifest", str(mp), "--snap-root", str(tmp), *extra])
    cap = capsys.readouterr()
    return rc, cap.out, cap.err


def line1(out):
    return next(l for l in out.splitlines() if l.startswith("priced_comparisons"))


def test_pass_on_engine_priced_fixture(tmp_path, capsys):
    rc, out, _ = run(tmp_path, rows_fixture(), capsys)
    assert rc == 0 and "RESULT PASS" in out
    assert "rows=%d priced=%d excluded=4" % ((N_POS + 1) * 4, N_POS * 4) in out and "differ=0" in line1(out)
    assert "rules=['sc', 'total'] lats=['1p3', '1p9']" in out and "not_compared=[]" in out and "send_mismatch=0" in out
    m = dict(re.findall(r"(md5_\w+)=(\w+)", out))
    assert m["md5_ledger"] == m["md5_repriced"] and len(m["md5_ledger"]) == 32
    for rule in ("sc", "total"):
        for lat in ("1p3", "1p9"):
            for f in P.FIELDS:
                assert re.search(r"rule=%s lat=%s field=%s equal_priced=\d+ both_unpriced=\d+ differ=0" % (rule, lat, f), out)


def test_output_is_counts_and_md5_only(tmp_path, capsys):
    rc, out, _ = run(tmp_path, rows_fixture(), capsys)
    ok = (r"rows=.*|rules=.*|priced_comparisons=.*|own equal_priced=.*|not_compared=.*|code arena_paper=[0-9a-f]{40} arena_stack=[0-9a-f]{40}|rule=\w+ lat=\w+ .*equal_priced=\d+ both_unpriced=\d+ differ=\d+"
          r"|md5_(ledger|repriced)=[0-9a-f]{32}|RESULT (PASS|FAIL)")
    for line in out.splitlines():
        assert re.fullmatch(ok, line), line
    assert "p0" not in out and "pool" not in out and "mint" not in out.lower()


def test_both_unpriced_counted_apart_and_not_in_md5(tmp_path, capsys):
    rc, out, _ = run(tmp_path, rows_fixture(), capsys)
    (tmp_path / "b").mkdir()
    rc2, out2, _ = run(tmp_path / "b", [r for r in rows_fixture() if not str(r.get("position_id")).startswith("x")], capsys)
    assert rc == 0 and rc2 == 0
    assert dict(re.findall(r"(md5_\w+)=(\w+)", out)) == dict(re.findall(r"(md5_\w+)=(\w+)", out2))  # the excluded position changes no md5
    assert "both_unpriced=0" in line1(out2) and "both_unpriced=0" not in line1(out)


def test_tampered_field_fails_each_field(tmp_path, capsys):
    for i, edit in enumerate((lambda r: r["legs"]["sc"]["press_1p3"].__setitem__("net_lamports", r["legs"]["sc"]["press_1p3"]["net_lamports"] + 1.0),
                              lambda r: r["calc"]["1p9"]["by_rule"]["total"].__setitem__("e1_extra", 1.0),
                              lambda r: r["calc"]["1p3"]["by_rule"]["sc"].__setitem__("p_press_provisional", 0.5),
                              lambda r: r["calc"]["1p9"]["by_rule"]["total"].__setitem__("strand", not r["calc"]["1p9"]["by_rule"]["total"]["strand"]))):
        rows = rows_fixture()
        edit(next(r for r in rows if r.get("position_id") == "p0" and r.get("stake_sol") == 0.5))
        (tmp_path / ("t%d" % i)).mkdir()
        rc, out, _ = run(tmp_path / ("t%d" % i), rows, capsys)
        assert rc == 1 and "RESULT FAIL" in out and "differ=0" not in line1(out)
        m = dict(re.findall(r"(md5_\w+)=(\w+)", out))
        assert m["md5_ledger"] != m["md5_repriced"]


def test_one_side_none_is_a_difference(tmp_path, capsys):
    rows = rows_fixture()
    for r in rows:
        if r.get("position_id") == "p0" and r.get("stake_sol") == 1.0:
            r["calc"] = None  # re-pricing from this row is unpriced while the other rungs of p0 have a ledger value
    rc, out, _ = run(tmp_path, rows, capsys)
    assert rc == 1 and "differ=0" not in line1(out)


def test_excluded_standing_in_for_a_priced_rung_differs(tmp_path, capsys):
    rows = [r for r in rows_fixture() if not (r.get("position_id") == "p0" and r.get("stake_sol") == 0.1)] + excluded_rows("p0", stakes=(0.1,))
    rc, out, _ = run(tmp_path, rows, capsys)
    assert rc == 1


def test_all_unpriced_is_not_a_pass(tmp_path, capsys):
    rc, out, err = run(tmp_path, excluded_rows("x1"), capsys)
    assert rc == 2 and "refused" in err  # no trade row, so no rule / latency to compare


def test_bad_line_fails(tmp_path, capsys):
    book, mp = write_book(tmp_path, rows_fixture())
    f = next((book / "ledger" / "bot1").glob("trades-*.jsonl"))
    f.write_text(f.read_text().replace('{"kind": "trade", "half": ', "not json\n"))
    rc = P.main(["--book", str(book), "--manifest", str(mp), "--snap-root", str(tmp_path)])
    out = capsys.readouterr().out
    assert rc == 1 and "bad_lines=1" in out and "RESULT FAIL" in out


def test_send_mismatch_fails(tmp_path, capsys):
    book, mp = write_book(tmp_path, rows_fixture())
    mp.write_text(json.dumps({"stakes_sol": list(RUNGS), "send_lamports": SEND + 1}))
    rc = P.main(["--book", str(book), "--manifest", str(mp), "--snap-root", str(tmp_path)])
    out = capsys.readouterr().out
    assert rc == 1 and "send_mismatch=%d" % (N_POS * 4) in out


@pytest.mark.parametrize("flag,val", [("--rule", "nope"), ("--lat", "9p9")])
def test_missing_rule_or_lat_refused_exit_2(tmp_path, capsys, flag, val):
    rc, out, err = run(tmp_path, rows_fixture(), capsys, flag, val)
    assert rc == 2 and out == "" and err.startswith("refused:") and "Traceback" not in err


def test_trade_row_missing_a_rule_is_refused_exit_2(tmp_path, capsys):
    rows = rows_fixture()
    for r in rows:
        if r.get("position_id") == "p0" and r.get("kind") == "trade":
            del r["legs"]["sc"]
    rc, out, err = run(tmp_path, rows, capsys)
    assert rc == 2 and out == "" and err.startswith("refused: KeyError")


def test_restricting_rule_and_lat(tmp_path, capsys):
    rc, out, _ = run(tmp_path, rows_fixture(), capsys, "--rule", "total", "--lat", "1p9")
    assert rc == 0 and "rules=['total'] lats=['1p9']" in out


def test_priced_means_calc_for_every_lat_read(tmp_path, capsys):
    rows = rows_fixture()
    for r in rows:
        if r.get("position_id") == "p0" and r.get("kind") == "trade":
            del r["calc"]["1p3"]
    rc, out, _ = run(tmp_path, rows, capsys)
    assert "priced=%d " % ((N_POS - 1) * 4) in out


def test_unlisted_ledger_key_is_reported(tmp_path, capsys):
    rows = rows_fixture()
    rows[1]["calc"]["1p9"]["by_rule"]["total"]["extra_field"] = 1
    rc, out, _ = run(tmp_path, rows, capsys)
    assert "not_compared=['by_rule.extra_field']" in out


def test_missing_ledger_is_a_usage_error(tmp_path, capsys):
    (tmp_path / "empty").mkdir()
    mp = tmp_path / "m.json"
    mp.write_text(json.dumps({"stakes_sol": [0.1]}))
    assert P.main(["--book", str(tmp_path / "empty"), "--manifest", str(mp), "--snap-root", str(tmp_path)]) == 2


def test_press_leg_state_tampered_fails(tmp_path, capsys):
    rows = rows_fixture()
    next(r for r in rows if r.get("position_id") == "p0" and r.get("stake_sol") == 0.5)["legs"]["total"]["press_1p9"]["state"] = "TAMPERED"
    rc, out, _ = run(tmp_path, rows, capsys)
    assert rc == 1 and "RESULT FAIL" in out and re.search(r"rule=total lat=1p9 field=state_press equal_priced=\d+ both_unpriced=\d+ differ=[1-9]", out)


def test_by_rule_state_tampered_fails(tmp_path, capsys):
    rows = rows_fixture()
    next(r for r in rows if r.get("position_id") == "p0" and r.get("stake_sol") == 0.5)["calc"]["1p3"]["by_rule"]["sc"]["state"] = "TAMPERED"
    rc, out, _ = run(tmp_path, rows, capsys)
    assert rc == 1 and re.search(r"rule=sc lat=1p3 field=state_by_rule equal_priced=\d+ both_unpriced=\d+ differ=[1-9]", out)


@pytest.mark.parametrize("key,val", [("exit_lag_s", 9.9), ("guard", 9.9)])
def test_stack_constants_mismatch_fails(tmp_path, capsys, key, val):
    rows = rows_fixture()
    next(r for r in rows if r.get("position_id") == "p0" and r.get("stake_sol") == 0.5)["stack"][key] = val
    rc, out, _ = run(tmp_path, rows, capsys)
    assert rc == 1 and "stack_mismatch=1" in out
