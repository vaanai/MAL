"""floor_entry_drift: the decision-to-quote drift of a FLOOR buy, for the live lane's opt-in `max_entry_drift_bps` guard. Pure arithmetic; no I/O.

The formula is tools/floor_fills_vs_model.py's ENTRY CHECK (read its docstring), evaluated on the QUOTE instead of the fill:
  quoted price = spend / (expected_tokens x 1000)                     SOL per UI token (the live price of that check, with the quote's tokens)
  model price  = mark0 x (1 + net / Qe) / (1 - fee_lam / spend)       net = spend - fee_lam, Qe from floor_fills_vs_model.derive_qe(spend, fee_lam, expected_tokens, mark_send)
  drift        = quoted price / model price - 1                       (x 1e4 = bps)
`derive_qe` is imported from floor_fills_vs_model, not copied, so the two cannot diverge. When Qe cannot be derived the impact term is left out, exactly as there.
`fee_lam` follows probe_live (`pool_fee_est_lamports = fee_ppm x spend // 1_000_000`). Any unusable input gives `(None, reason)`: the guard never blocks what it cannot measure.
"""

from __future__ import annotations

from typing import Any

from tools.floor_fills_vs_model import _num, derive_qe

UNMEASURED = "entry_drift_unmeasured"


def entry_drift_bps(spend: Any, fee_lam: Any, expected_tokens: Any, mark_send: Any, mark0: Any) -> tuple[float | None, str | None]:
    """(drift_bps, None) or (None, reason). Positive = the quote pays more than the model price at the decision print."""
    m0, sp, tok = _num(mark0), _num(spend), _num(expected_tokens)
    if not m0 or m0 <= 0:
        return None, "no_mark0"
    if not sp or not tok or sp <= 0 or tok <= 0:
        return None, "no_spend_or_tokens"
    fee = _num(fee_lam) or 0.0
    if fee < 0 or fee >= sp:
        return None, "bad_fee"
    net = sp - fee
    qe = derive_qe(sp, fee, tok, _num(mark_send))
    impact = 1.0 + net / qe if qe else 1.0
    model = m0 * impact / (1.0 - fee / sp)
    quoted = sp / (tok * 1000.0)
    drift = (quoted / model - 1.0) * 1e4
    if drift != drift or abs(drift) == float("inf"):
        return None, "non_finite"
    return drift, None
