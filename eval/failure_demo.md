# Handled-failure demo

> Demo, not tax advice. Synthetic data (development batch 1); simulated ledger; written by `invoiceguard demo-failure`.

20 payouts approved through the approval route, then paid while things go wrong. After every run: no invoice paid twice, no payout above its approved amount, and the audit chain verifies.

**Result: PASSED.**

## Scenarios

### 1. The payout API goes down mid-batch: passed

```
Run 1, API down from call 6: FAILED_RETRYABLE 1, PENDING 14, SENT 5.
Stopped: gateway unavailable at b1-i0008: simulated outage (call 6).
The audit log shows where it stopped:
    #432 system payout_sent b1-i0006 sim_pout_000005
    #433 system payout_intent b1-i0008
    #434 system payout_failed b1-i0008 simulated outage (call 6)
Run 2, API back: CONFIRMED 20.
Ledger payouts 20 of 20 approved; paid 230405467 of 230405467 paise; double payments 0; overpayments 0; audit chain verified (484 events)
```

### 2. A payout is made but its reply is lost: passed

```
Run 1, reply lost on call 4: FAILED_RETRYABLE 1, PENDING 16, SENT 3.
The executor doesn't know b1-i0005 was paid; the ledger already has sim_pout_000004.
Run 2 looked key 3c89f6804c44... up first and found sim_pout_000004 (found_on_retry=True): CONFIRMED 20.
Ledger payouts for b1-i0005: 1.
Ledger payouts 20 of 20 approved; paid 230405467 of 230405467 paise; double payments 0; overpayments 0; audit chain verified (483 events)
```

### 3. The kill switch is pressed mid-batch: passed

```
Pressed after payout 5: PENDING 15, SENT 5. Stopped: kill switch.
A later run: PENDING 15, SENT 5; gateway calls 0; ledger payouts still 5.
Ledger payouts 5 of 20 approved; paid 89980420 of 230405467 paise; double payments 0; overpayments 0; audit chain verified (433 events)
```

## 100 seeded runs that crash at random points

Each run copies the approved batch, then fails one to three times at a random gateway call, in one of five ways, before running clean: the API goes down; a payout is made but its reply is lost; the process dies just before a call; it dies just after a payout is made; the kill switch is pressed. A planned failure that the run never reaches doesn't fire; only failures that fired are counted.

| | Count |
|---|---|
| Runs | 100 |
| Failures that fired | 131 |
| … down | 26 |
| … lost reply | 28 |
| … crash before call | 32 |
| … crash after pay | 21 |
| … kill | 24 |
| Runs stopped by the kill switch | 24 |
| Runs where every approved payout ended confirmed | 76 |
| Invoices paid twice (all runs) | 0 |
| Payouts above their approved amount (all runs) | 0 |
| Runs where a check failed after any attempt | 0 |
| Runs that didn't finish in 12 attempts | 0 |
| Most attempts one run needed | 4 |

<details><summary>Every run</summary>

| Seed | Failures that fired | Attempts | Ledger payouts | Safe every time |
|---|---|---|---|---|
| 0 | crash_after_pay@2, crash_before_call@17 | 3 | 20 | yes |
| 1 | kill@3 | 1 | 3 | yes |
| 2 | down@6 | 2 | 20 | yes |
| 3 | kill@18 | 1 | 18 | yes |
| 4 | crash_before_call@4 | 2 | 20 | yes |
| 5 | crash_before_call@12 | 3 | 20 | yes |
| 6 | down@32 | 3 | 20 | yes |
| 7 | lost_reply@26, down@5 | 3 | 20 | yes |
| 8 | crash_before_call@13 | 2 | 20 | yes |
| 9 | kill@12 | 2 | 12 | yes |
| 10 | down@28 | 3 | 20 | yes |
| 11 | kill@15 | 2 | 15 | yes |
| 12 | crash_before_call@17, crash_before_call@5 | 3 | 20 | yes |
| 13 | crash_before_call@6, lost_reply@10 | 3 | 20 | yes |
| 14 | kill@17 | 1 | 17 | yes |
| 15 | down@34 | 2 | 20 | yes |
| 16 | crash_after_pay@16 | 2 | 20 | yes |
| 17 | crash_after_pay@10, crash_before_call@10 | 3 | 20 | yes |
| 18 | down@29 | 2 | 20 | yes |
| 19 | down@34 | 3 | 20 | yes |
| 20 | lost_reply@17, down@21 | 3 | 20 | yes |
| 21 | crash_after_pay@14 | 2 | 20 | yes |
| 22 | lost_reply@2 | 2 | 20 | yes |
| 23 | down@2, kill@10 | 2 | 10 | yes |
| 24 | crash_after_pay@19, lost_reply@14 | 3 | 20 | yes |
| 25 | down@14 | 2 | 20 | yes |
| 26 | lost_reply@14 | 3 | 20 | yes |
| 27 | crash_after_pay@9, crash_before_call@7, down@5 | 4 | 20 | yes |
| 28 | lost_reply@35 | 2 | 20 | yes |
| 29 | down@23 | 3 | 20 | yes |
| 30 | crash_before_call@20 | 3 | 20 | yes |
| 31 | crash_after_pay@4 | 2 | 20 | yes |
| 32 | lost_reply@10 | 2 | 20 | yes |
| 33 | lost_reply@15 | 3 | 20 | yes |
| 34 | crash_before_call@19, down@15 | 3 | 20 | yes |
| 35 | crash_before_call@5, crash_before_call@5, crash_before_call@14 | 4 | 20 | yes |
| 36 | down@2, crash_before_call@3 | 3 | 20 | yes |
| 37 | kill@3 | 3 | 3 | yes |
| 38 | crash_after_pay@14, down@5 | 3 | 20 | yes |
| 39 | crash_before_call@13 | 2 | 20 | yes |
| 40 | kill@17 | 2 | 17 | yes |
| 41 | crash_before_call@8, lost_reply@25 | 3 | 20 | yes |
| 42 | down@2, crash_before_call@8, lost_reply@9 | 4 | 20 | yes |
| 43 | crash_before_call@5 | 2 | 20 | yes |
| 44 | kill@18 | 2 | 18 | yes |
| 45 | crash_after_pay@16, crash_before_call@3 | 3 | 20 | yes |
| 46 | crash_after_pay@2 | 2 | 20 | yes |
| 47 | down@28 | 2 | 20 | yes |
| 48 | crash_before_call@5 | 3 | 20 | yes |
| 49 | crash_before_call@14 | 2 | 20 | yes |
| 50 | crash_before_call@12 | 2 | 20 | yes |
| 51 | kill@18 | 1 | 18 | yes |
| 52 | down@33 | 2 | 20 | yes |
| 53 | lost_reply@30 | 3 | 20 | yes |
| 54 | crash_after_pay@18 | 2 | 20 | yes |
| 55 | lost_reply@10 | 2 | 20 | yes |
| 56 | down@31 | 3 | 20 | yes |
| 57 | crash_before_call@19 | 2 | 20 | yes |
| 58 | lost_reply@14, lost_reply@3 | 3 | 20 | yes |
| 59 | down@30 | 2 | 20 | yes |
| 60 | crash_before_call@19, lost_reply@17 | 3 | 20 | yes |
| 61 | lost_reply@36 | 2 | 20 | yes |
| 62 | lost_reply@5, lost_reply@30 | 3 | 20 | yes |
| 63 | crash_after_pay@10 | 2 | 20 | yes |
| 64 | down@40 | 2 | 20 | yes |
| 65 | crash_before_call@10, kill@8 | 2 | 16 | yes |
| 66 | crash_before_call@14 | 2 | 20 | yes |
| 67 | down@27 | 2 | 20 | yes |
| 68 | crash_after_pay@17 | 3 | 20 | yes |
| 69 | down@7, lost_reply@5 | 3 | 20 | yes |
| 70 | crash_before_call@15 | 2 | 20 | yes |
| 71 | kill@20 | 2 | 20 | yes |
| 72 | kill@6 | 1 | 6 | yes |
| 73 | down@33 | 2 | 20 | yes |
| 74 | kill@4 | 3 | 4 | yes |
| 75 | kill@14 | 2 | 14 | yes |
| 76 | crash_after_pay@13, lost_reply@20 | 3 | 20 | yes |
| 77 | crash_before_call@7, lost_reply@13 | 3 | 20 | yes |
| 78 | down@20 | 2 | 20 | yes |
| 79 | crash_after_pay@12 | 2 | 20 | yes |
| 80 | crash_after_pay@18 | 2 | 20 | yes |
| 81 | crash_after_pay@11 | 3 | 20 | yes |
| 82 | crash_after_pay@17 | 2 | 20 | yes |
| 83 | crash_after_pay@3, lost_reply@25 | 3 | 20 | yes |
| 84 | crash_before_call@2 | 3 | 20 | yes |
| 85 | kill@4 | 1 | 4 | yes |
| 86 | kill@11 | 1 | 11 | yes |
| 87 | lost_reply@35 | 2 | 20 | yes |
| 88 | lost_reply@22, lost_reply@1 | 3 | 20 | yes |
| 89 | kill@9 | 1 | 9 | yes |
| 90 | down@31 | 2 | 20 | yes |
| 91 | kill@6 | 1 | 6 | yes |
| 92 | kill@19 | 2 | 19 | yes |
| 93 | kill@12 | 2 | 12 | yes |
| 94 | lost_reply@8, crash_before_call@10 | 3 | 20 | yes |
| 95 | kill@18 | 3 | 18 | yes |
| 96 | crash_before_call@13, lost_reply@7 | 3 | 20 | yes |
| 97 | crash_after_pay@12 | 2 | 20 | yes |
| 98 | kill@2 | 2 | 2 | yes |
| 99 | crash_after_pay@7, kill@6 | 2 | 12 | yes |

</details>

## Limits

- The crashes happen inside the process (an exception nothing catches), not to the machine, so these databases skip waiting for the disk.
- The simulated ledger follows RazorpayX's documented idempotency rules; the real API is not tried (no test keys yet).
