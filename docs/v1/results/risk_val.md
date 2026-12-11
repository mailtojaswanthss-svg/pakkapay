# Risk model results (val split, true fields)

Commit `6830c8e` · data `data/synthetic/full` · PR-AUC with 95% bootstrap intervals (1000 resamples), proportions with 95% Wilson intervals.
**Development numbers: the GST config has 2 unverified part(s), so these results are not for publication** (`invoiceguard doctor` lists them).

Fitted on `train` (3347 invoices), calibrated on `val`, scored on `val`: 784 invoices, 156 with an injected error or soft pattern (62 soft-only). No hyperparameters were tuned.

## Ablation: PR-AUC (higher is better; 1.0 is perfect ranking)

Each subset is those positives against the clean invoices. Soft patterns pass every exact rule by design, so that row shows what the model adds.

| Subset | rules | rules + matching | + logistic regression | + LightGBM |
|---|---|---|---|---|
| all errors | 0.502 [0.439-0.569] | 0.789 [0.731-0.844] | 0.997 [0.993-1.000] | 0.996 [0.990-1.000] |
| hard errors | 0.676 [0.586-0.759] | 1.000 [1.000-1.000] | 1.000 [1.000-1.000] | 1.000 [0.999-1.000] |
| soft patterns | 0.090 [0.070-0.113] | 0.398 [0.291-0.507] | 0.985 [0.964-0.998] | 0.981 [0.953-0.998] |

## Recall: share of bad invoices flagged (model flags at probability ≥ 0.5)

| Subset | rules | rules + matching | + logistic regression | + LightGBM |
|---|---|---|---|---|
| all errors | 37.8% [30.6-45.6] | 73.7% [66.3-80.0] | 97.4% [93.6-99.0] | 96.8% [92.7-98.6] |
| hard errors | 62.8% [52.7-71.9] | 100.0% [96.1-100.0] | 100.0% [96.1-100.0] | 98.9% [94.2-99.8] |
| soft patterns | 0.0% [0.0-5.8] | 33.9% [23.3-46.3] | 93.5% [84.6-97.5] | 93.5% [84.6-97.5] |
| clean invoices flagged (false alarms) | 0.0% [0.0-0.6] | 0.0% [0.0-0.6] | 0.2% [0.0-0.9] | 0.3% [0.1-1.2] |

## Hypotheses

- **H2** (soft patterns: LightGBM beats rules + matching in PR-AUC, interval excludes 0): difference +0.583 [+0.468 to +0.693] → **pass**
- **H3** (ECE ≤ 0.05 after calibration): ECE 0.005 → **pass**

## Calibration

| | ECE (10 equal-width bins) | Brier score |
|---|---|---|
| uncalibrated | 0.005 | 0.007 |
| calibrated | 0.005 | 0.007 |

## What the model looks at most (mean absolute SHAP value)

| Feature | Meaning | Mean push |
|---|---|---|
| `n_errors` | number of rule errors | 1.624 |
| `n_warnings` | number of warnings | 1.372 |
| `po_qty_ratio` | quantity billed vs quantity ordered | 0.669 |
| `qty_ratio` | quantity vs this supplier's usual quantity | 0.553 |
| `prior_invoices` | earlier invoices from this supplier | 0.329 |
| `recent_total_gap` | difference in total from a recent similar invoice | 0.319 |
| `price_vs_first_ratio` | unit price vs this supplier's first prices | 0.244 |
| `price_ratio` | unit price vs this supplier's usual price | 0.240 |

## Error types never seen in training (`heldout_type` split)

Scored only in the `test` milestone run (G4).
