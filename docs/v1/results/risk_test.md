# Risk model results (test split, true fields)

Commit `6830c8e` · data `data/synthetic/full` · PR-AUC with 95% bootstrap intervals (1000 resamples), proportions with 95% Wilson intervals.
**Development numbers: the GST config has 2 unverified part(s), so these results are not for publication** (`invoiceguard doctor` lists them).

Fitted on `train` (3347 invoices), calibrated on `val`, scored on `test`: 1967 invoices, 576 with an injected error or soft pattern (376 soft-only). No hyperparameters were tuned.

## Ablation: PR-AUC (higher is better; 1.0 is perfect ranking)

Each subset is those positives against the clean invoices. Soft patterns pass every exact rule by design, so that row shows what the model adds.

| Subset | rules | rules + matching | + logistic regression | + LightGBM |
|---|---|---|---|---|
| all errors | 0.460 [0.429-0.489] | 0.579 [0.548-0.611] | 0.769 [0.739-0.798] | 0.886 [0.866-0.904] |
| hard errors | 0.720 [0.661-0.776] | 0.986 [0.963-1.000] | 0.989 [0.967-1.000] | 0.999 [0.999-1.000] |
| soft patterns | 0.213 [0.194-0.231] | 0.288 [0.258-0.316] | 0.539 [0.493-0.583] | 0.748 [0.713-0.785] |

## Recall: share of bad invoices flagged (model flags at probability ≥ 0.5)

| Subset | rules | rules + matching | + logistic regression | + LightGBM |
|---|---|---|---|---|
| all errors | 23.6% [20.3-27.2] | 41.0% [37.0-45.0] | 52.8% [48.7-56.8] | 52.4% [48.3-56.5] |
| hard errors | 68.0% [61.2-74.1] | 99.5% [97.2-99.9] | 99.5% [97.2-99.9] | 99.5% [97.2-99.9] |
| soft patterns | 0.0% [0.0-1.0] | 9.8% [7.2-13.3] | 27.9% [23.6-32.7] | 27.4% [23.1-32.1] |
| clean invoices flagged (false alarms) | 0.0% [0.0-0.3] | 0.1% [0.0-0.4] | 0.1% [0.0-0.5] | 0.2% [0.1-0.6] |

## Hypotheses

- **H2** (soft patterns: LightGBM beats rules + matching in PR-AUC, interval excludes 0): difference +0.461 [+0.424 to +0.493] → **pass**
- **H3** (ECE ≤ 0.05 after calibration): ECE 0.133 → **fail**

## Calibration

| | ECE (10 equal-width bins) | Brier score |
|---|---|---|
| uncalibrated | 0.131 | 0.131 |
| calibrated | 0.133 | 0.133 |

## What the model looks at most (mean absolute SHAP value)

| Feature | Meaning | Mean push |
|---|---|---|
| `n_errors` | number of rule errors | 1.588 |
| `n_warnings` | number of warnings | 1.185 |
| `qty_ratio` | quantity vs this supplier's usual quantity | 0.491 |
| `po_qty_ratio` | quantity billed vs quantity ordered | 0.458 |
| `recent_total_gap` | difference in total from a recent similar invoice | 0.401 |
| `price_vs_first_ratio` | unit price vs this supplier's first prices | 0.361 |
| `log_total` | size of the invoice total | 0.357 |
| `prior_invoices` | earlier invoices from this supplier | 0.325 |

## Error types never seen in training (`heldout_type` split)

| Measure | Result |
|---|---|
| Invoices | 143 |
| Raised at least one finding | 100.0% [97.4-100.0] |
| Flagged by the model (≥ 0.5) | 100.0% [97.4-100.0] |
