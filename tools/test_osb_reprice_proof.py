"""osb_reprice_proof: synthetic book dir only (rows from the engine's own price_leg on invented states; no real ledger, tape, recon or host path)."""
import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts" / "ops"))
sys.path.insert(0, str(ROOT / "tools"))
import osb_reprice_proof as P  # noqa: E402
from tools.test_osb_reprice import RUNGS, LAT, make_rows, synth_state  # noqa: E402


def excluded_rows(pid, stakes=RUNGS):
    return [{"kind": "excluded", "position_id": pid, "stake_sol": s, "exclusion_reason": "feed_gap", "legs": None, "calc": None} for s in stakes]


def write_book(tmp, rows, name="book"):
    d = tmp / name / "ledger" / "bot1"
    d.mkdir(parents=True)
    (d / "trades-2026-11-20.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows) + '{"kind": "trade", "half": ')  # last line has no newline: a half-written row
    mp = tmp / "manifest.json"
    mp.write_text(json.dumps({"stakes_sol": list(RUNGS), "send_lamports": 160000}))
    return tmp / name, mp


def rows_fixture():
    rows = []
    for i, kw in enumerate(({}, {"qe": 18e9, "be": 0.5e12}, {"qx_mult": 0.8, "bx_mult": 1.0}, {"qe": 10e9})):
        rows += [{"kind": "open", "position_id": f"p{i}"}] + make_rows(synth_state(**kw), pid=f"p{i}")
    return rows + excluded_rows("x1")


def run(tmp, rows, capsys):
    book, mp = write_book(tmp, rows)
    rc = P.main(["--book", str(book), "--manifest", str(mp), "--snap-root", str(tmp)])
    return rc, capsys.readouterr().out


def test_pass_on_engine_priced_fixture(tmp_path, capsys):
    rc, out = run(tmp_path, rows_fixture(), capsys)
    assert rc == 0 and "RESULT PASS" in out
    assert "rows=20 priced=16 excluded=4" in out and "differ=0" in out
    m = dict(re.findall(r"(md5_\w+)=(\w+)", out))
    assert m["md5_ledger"] == m["md5_repriced"] and len(m["md5_ledger"]) == 32
    for s in RUNGS:
        for leg in ("flat", "press"):
            assert f"stake={s} leg={leg} equal=20 differ=0" in out  # 5 positions x 4 source rows


def test_output_is_counts_and_md5_only(tmp_path, capsys):
    rc, out = run(tmp_path, rows_fixture(), capsys)
    for line in out.splitlines():
        assert re.fullmatch(r"(rows=.*|comparisons=.*|stake=\S+ leg=\w+ equal=\d+ differ=\d+|md5_(ledger|repriced)=[0-9a-f]{32}|RESULT (PASS|FAIL))", line), line
    assert "p0" not in out and "net" not in out and "pool" not in out


def test_tampered_ledger_net_fails(tmp_path, capsys):
    rows = rows_fixture()
    for r in rows:
        if r.get("position_id") == "p0" and r.get("stake_sol") == 0.5:
            r["legs"]["total"][f"flat_{LAT}"]["net_lamports"] += 1.0
    rc, out = run(tmp_path, rows, capsys)
    assert rc == 1 and "RESULT FAIL" in out and "differ=0" not in out.splitlines()[1]
    m = dict(re.findall(r"(md5_\w+)=(\w+)", out))
    assert m["md5_ledger"] != m["md5_repriced"]


def test_mixed_excluded_and_trade_at_one_position_differs(tmp_path, capsys):
    """an excluded row cannot stand in for a priced rung: the ledger has a net there, the re-price is unpriced"""
    rows = [r for r in rows_fixture() if not (r.get("position_id") == "p0" and r.get("stake_sol") == 0.1)] + excluded_rows("p0", stakes=(0.1,))
    rc, out = run(tmp_path, rows, capsys)
    assert rc == 1


def test_all_excluded_book_is_not_a_pass(tmp_path, capsys):
    rc, out = run(tmp_path, excluded_rows("x1") + excluded_rows("x2"), capsys)
    assert rc == 1 and "priced=0" in out


def test_missing_ledger_is_a_usage_error(tmp_path, capsys):
    (tmp_path / "empty").mkdir()
    mp = tmp_path / "m.json"
    mp.write_text(json.dumps({"stakes_sol": [0.1]}))
    assert P.main(["--book", str(tmp_path / "empty"), "--manifest", str(mp), "--snap-root", str(tmp_path)]) == 2
