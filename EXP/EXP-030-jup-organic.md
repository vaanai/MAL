# EXP-030: JUP-ORGANIC (idea 5), registration stub

- **Status:** design; nothing priced.
- **Owner seat:** manager (QP ruling below).
- **Started:** 2026-12-02
- **Hypothesis:** Jupiter token-signal events (E1d trending entry, E2d organic-score cross at 50) on aged graduated PumpSwap pools precede a net-positive price move after fees and the two fail models. Unmeasured. No book has cleared the promotion gate.

This file is a stub. It cites the ruling and does not restate it. The ruling controls on any conflict. No result exists, and nothing in this file says or implies that the rule makes money.

## Cited records

| Record | Path | sha256 |
| --- | --- | --- |
| QP ruling, step 2 design (OK WITH CONDITIONS, design) | `/data/mal/hunt-1008/ops/QP-RULING-1202-jup-organic-step2.md` | `490bdf206aa336a44da875a435544f7770de6cea2d4da9b5c0813ccb29f1417f` |
| Step-1 counts-only result (proxy filters, not de-duplicated; does not license pricing, ruling section 1.3) | `/data/mal/hunt-1008/ops/reports/2026-12-02/jup-organic-step1.md` | not pinned here |

The step-1 report says the bar of 3 events/day was met on 10 of 10 complete UTC days with proxy filters. The ruling says that count does not license pricing; a de-duplicated re-count (step 2a) comes first.

## Windows (ruling sections 2.3 and 2.4)

- **In-sample design window** (exploration, never gate evidence): events with known_at in [D0, 2026-12-01T00:00:00Z), D0 = max(2026-11-21T00:00Z, first hour linked into the tapecopy + 6 h). The pricer reads no tape hour at or after 2026-12-02T00:00Z in design mode.
- **Buffer, never priced:** known_at in [2026-12-01T00Z, 2026-12-03T00Z).
- **Holdout:** known_at in [2026-12-03T00:00:00Z, 2026-12-13T00:00:00Z), with the outcome-blind extension by whole UTC days up to 2026-12-20T00:00:00Z if the picked cell has fewer than 100 events (NOT_DECIDABLE if still under 100 at the cap). Read once, picked cell only, at or after end + 25 h. The start-shift rule of ruling section 2.4 applies, as fixed in the ledger row: any recorder at tool_sha256 1ab8bfa4 running at 2026-12-03T00Z counts (job #3463 does), its successor (same arguments except --max-hours <= 335.9) is chained after #3463 or hand-submitted before 2026-12-10T14:38Z with its start and any gap length logged by ledger edit, and a recorder gap inside the holdout is excluded and disclosed without moving the start, length or cap. Ledger row: [docs/HOLDOUT_LEDGER.md](../docs/HOLDOUT_LEDGER.md) "JUP-ORGANIC holdout".

## Kill lines (ruling section 5, as written there)

- **K0** (step 2a): median E1d+E2d < 3/day over the complete in-sample days. Kill. Nothing is priced.
- **K2** (in-sample, after pricing):
  - Kill if every cell has in-sample mean <= 0 under the pressure leg at 0.25.
  - Kill if no cell is eligible.
  - Kill if the picked cell fails any of the following, under **both** legs at 0.25: mean > 0; ex-top-3 > 0; a majority of complete in-sample days positive; mean > 0 on the +60 s leg; O3 > 0.
  - On a kill, the idea row becomes "dead (in-sample, m = 10)" with the numbers, the holdout is never read, and the ledger row is released by ledger edit.
- **K3** (holdout, single read, picked cell): the full gate under **both** legs at 0.25: n >= 100; >= 5 UTC days with a majority positive; 90% CI lower bound of mean SOL/trade > 0 (1,000 draws, seed 1, 5th percentile); total still > 0 after dropping the top 3. Any failure is FAIL and the rule is dead. No second cell may be read on the same holdout.

K1 (unresolved mints > 10%) is BLOCKED, not a kill; see the ruling.

## Conditions before any event is priced (ruling section 6)

C1 SEALS-BRIEF reader line and the running hard-link tapecopy job; C2 the ledger row (this PR); C3 the recorder successor at tool_sha256 `1ab8bfa428729b66d355577d77c3f4c85789af92f6a2912e0d1a4e745c1c3ccb`; C4 resolver and step-2a re-count under a PIN, K0/K1 passed; C5 the pricer at a pinned commit with QP OK and REVIEWER APPROVE at its exact head; C6 cells and pick rule unchanged. None of C1, C3-C6 is claimed done by this file.

## Result

None. Nothing is priced and no outcome has been read.
