"""osb_reprice: re-price one ledger trade row at any stake (stake-impact design 2026-12-02 section 1.2 A1, PR-1). Paper; model only. Nothing here says any book makes money.

Pure: no file, network or clock access in the core. A ledger `trade` row (tools/arena_paper.py ArenaEngine.build_rows) carries, per latency tag, the pricing state the engine used:
calc[lat] = {Qe, Be, spot (= st["ref"]), ssb, nearby_lamports, Qx, Bx, by_rule{rule: {..., p_press_provisional}}}. reprice() rebuilds the engine's `st` from that, and calls
arena_paper.price_leg(prog, stake_lamports, st, lat, cfg, rule) with stake_lamports = float(round(stake_sol * 1e9)), the engine's own call, so a rung of the book's manifest
gives the ledger's net_lamports bit for bit.

Pressure is not scaled with size: price_leg takes p from the row's ssb / nearby and cfg.press_intercept (the provisional intercept), none of which depend on the stake; the result
carries `p` and `p_row` (the row's own calc[lat].by_rule[rule].p_press_provisional) so a reader can check they agree.
Send restatement (floor_nov_pnl.send_addback) is not applied: the board prices with --ledger-send = --send-lamports, delta 0, so ledger nets are already at the book's send.
Rows with calc None (kind "excluded") stay unpriced at every stake.

Not modelled (design 1.3): other traders reacting to a bigger buy, pressure-fail and sandwich scaling with size, the entry-drift guard refusing more at size, sell-side retries.
Exit instants do not depend on stake (the rule's TP mark uses a fixed stake), so only the return changes; the row's slot occupancy is the same at every stake.
"""
from __future__ import annotations

import math
import os
import sys
from typing import Any, Mapping, Sequence

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tools import arena_paper as AP  # noqa: E402

UNPRICED = "unpriced"
MAX_STAKE_SOL = 1.5  # QP-RULING-1202-stake-impact Q3: pricing is refused above 1.50 SOL


def cfg_from_row(row: Mapping[str, Any]) -> "AP.StackConfig":
    """the StackConfig the engine priced this row with, from the row's own `stack` block (ArenaEngine._base_row writes cfg.as_dict()). Raises KeyError if the block is missing."""
    s = row["stack"]
    return AP.StackConfig(send=int(s["send"]), rent=int(s["rent"]), h_in=s["h_in"], h_out=s["h_out"], k_rounding=s["k_rounding"], portal_ppm=int(s["portal_ppm"]),
                          press_intercept=s["press_intercept_provisional"], strand_rule=s["strand_rule"], e1_floor_per_005=int(s["e1_floor_per_005"]),
                          feed_delay_slots=s.get("feed_delay_slots"))


def state_of(calc_lat: Mapping[str, Any], lat: str) -> dict[str, Any]:
    """rebuild the engine's leg_inputs `st` for one latency tag (price_leg uses `lat` only as the dict key)"""
    return {"ref": calc_lat["spot"], "Qe": {lat: calc_lat["Qe"]}, "Be": {lat: calc_lat["Be"]}, "ssb": {lat: calc_lat["ssb"]}, "nearby": {lat: calc_lat["nearby_lamports"]},
            "Qx": calc_lat["Qx"], "Bx": calc_lat["Bx"]}


def reprice(trade_row: Mapping[str, Any], stake_sol: float, rule: str, lat: str, cfg: "AP.StackConfig | None" = None, rungs: "Sequence[float] | None" = None) -> dict[str, Any]:
    """-> {flat, press, state, ...} in lamports (the ledger's net_lamports units). Unpriced rows give flat None, press None, state "unpriced".
    cfg None = the row's own stack block. stake_sol must be a finite positive number, at most MAX_STAKE_SOL (ValueError above).
    stake_mode: "rung" when stake_sol is one of `rungs` (the book's manifest stakes_sol, which the caller must pass), else "repriced". With rungs None the mode is
    unknown and stake_mode is None: it is never guessed from a default ladder."""
    if not (isinstance(stake_sol, (int, float)) and not isinstance(stake_sol, bool) and math.isfinite(stake_sol) and stake_sol > 0):
        raise ValueError("stake_sol must be a finite positive number")
    if stake_sol > MAX_STAKE_SOL:
        raise ValueError("stake_sol above the %s SOL pricing cap" % MAX_STAKE_SOL)
    mode_rungs = tuple(rungs) if rungs is not None else None
    calc = trade_row.get("calc")
    if trade_row.get("kind") != "trade" or not isinstance(calc, Mapping) or not isinstance(calc.get(lat), Mapping):
        return {"flat": None, "press": None, "state": UNPRICED, "stake_lamports": float(round(stake_sol * 1e9)), "stake_mode": None}
    cl = calc[lat]
    cfg = cfg if cfg is not None else cfg_from_row(trade_row)
    stake_l = float(round(stake_sol * 1e9))
    mode = None if mode_rungs is None else "rung" if stake_sol in mode_rungs else "repriced"
    r = AP.price_leg(trade_row["prog"], stake_l, state_of(cl, lat), lat, cfg, rule)
    p_row = (cl.get("by_rule") or {}).get(rule, {}).get("p_press_provisional")
    return {"flat": r["flat"], "press": r["press"], "state": r["state"], "stake_lamports": stake_l, "pnl_nofail": r["pnl"], "filled": r["filled"], "strand": r["strand"], "e1_extra": r["e1_extra"], "stake_mode": mode,
            "p": r["p"], "p_row": p_row}
