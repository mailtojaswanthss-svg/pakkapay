# GST config verification checklist

Everything in the GST config that is still **UNVERIFIED**, with the official page to check it against. Until every box is ticked, `invoiceguard doctor` warns and all results are labelled "development numbers".

**How to finish a row:** open the source, find the entry, compare it with our value, then update the config file (set `status` to `VERIFIED`, fill `source_url` and `verified_on`). If our value is wrong, fix the value too and regenerate the dataset.

**Only one period matters for the rates.** The dataset covers 1 Apr 2025 to 30 Sep 2026. So for each pre-change row you only need the rate that applied from **1 Apr 2025 to 21 Sep 2025**. Our rows say "from 2017-07-01", which is probably too early for some codes (several rates changed between 2017 and 2019). Once you know the rate for April-September 2025, you can change `effective_from` to `2025-04-01` so the row only claims what you checked.

## Sources

| # | Source | Use it for |
|---|---|---|
| S1 | [Updated schedule of CGST rates on goods, as on 01.05.2022](https://www.gstcouncil.gov.in/sites/default/files/2024-02/gst-ready-reckoner-cgst-01052022.pdf) (GST Council) | Goods rates. Search the PDF for the 4-digit heading. |
| S2 | [CGST Rate Notification list](https://www.gstcouncil.gov.in/cgst-rate-notification) (GST Council) | Any notification after May 2022 that amends 1/2017 and touches the heading. |
| S3 | [Notification 1/2017-Central Tax (Rate)](https://gstcouncil.gov.in/node/4422) | The original goods schedule, if you need it. |
| S4 | [Consolidated Notification 11/2017-CT(R), as amended up to 01.04.2019](https://gstcouncil.gov.in/en/node/963) | Services rates by heading. |
| S5 | [Annexure to 11/2017: Scheme of Classification of Services](https://cbic-gst.gov.in/hindi/pdf/central-tax-rate/Notification11-CGST-Annexure.pdf) (CBIC) | Confirms each 6-digit SAC code and its description. |
| S6 | [e-Invoice portal master codes](https://einvoice1.gst.gov.in/Others/MasterCodes) | State codes. |
| S7 | [e-Way Bill state codes](https://docs.ewaybillgst.gov.in/apidocs/state-code.html) | State codes, second opinion. |

S1 and S4 are the newest official consolidated versions found, and neither reaches 2025. So each rate row is a two-step check: read the rate in S1 or S4, then scan S2 for a later change to that heading before 22 Sep 2025. S1 itself says it is "only for ease of reference"; the notifications are what count.

CGST rates in these documents are **half** the GST rate (CGST 9% means GST 18%).

## A. Goods rates before 22 Sep 2025 (9 rows in `config/hsn_rates.csv`)

| Done | HSN | Description | Our rate | Check in |
|---|---|---|---|---|
| [ ] | 8471 | Computers and laptops | 18% | S1, then S2 |
| [ ] | 8443 | Printers | 18% | S1, then S2 |
| [ ] | 8504 | UPS and power supplies | 18% | S1, then S2 |
| [ ] | 8415 | Air conditioners | 28% | S1, then S2 |
| [ ] | 9403 | Office furniture | 18% | S1, then S2 |
| [ ] | 3923 | Plastic containers | 18% | S1, then S2 |
| [ ] | 7318 | Screws and bolts | 18% | S1, then S2 |
| [ ] | 2523 | Cement | 28% | S1, then S2 |
| [ ] | 0902 | Tea | 5% | S1, then S2 |

Watch for headings where the rate depends on the exact product (for example some printers and some power supplies had their own entries). If a heading has more than one rate, note which product our description means.

## B. Services rates (4 rows in `config/hsn_rates.csv`)

These rows have no end date, so they claim the rate for the whole dataset period, before and after 22 Sep 2025. Check both.

| Done | SAC | Description | Our rate | Check in |
|---|---|---|---|---|
| [ ] | 998314 | IT design and development services | 18% | S5 for the code, S4 heading 9983, then S2 |
| [ ] | 998311 | Management consulting services | 18% | S5 for the code, S4 heading 9983, then S2 |
| [ ] | 997212 | Renting of commercial property | 18% | S5 for the code, S4 heading 9972, then S2 |
| [ ] | 998713 | Maintenance and repair of computers | 18% | S5 for the code, S4 heading 9987, then S2 |

For the period after 22 Sep 2025, look in S2 for the September 2025 notification that amends 11/2017 and confirm these headings were not changed.

## C. State codes (`config/state_codes.yaml`, 37 rows)

| Done | Check | Why |
|---|---|---|
| [ ] | Every code 01-38 and its name matches S6 | The file was written from memory. |
| [ ] | Code **25** (Daman and Diu) | S6 lists 25 and 26 as separate territories; S7 has only 26, merged. Our file has only 26, merged. Old GSTINs starting with 25 may still exist, and we would call them invalid. **Decide:** keep 25 as a valid code or not. |
| [ ] | Code **28** | Not in our file. It was the old Andhra Pradesh code (37 is the current one). Confirm it should stay out. |
| [ ] | Code **97** (Other Territory) | In our file. Confirm against S6. |
| [ ] | Codes **96 / 99** (Other Country) | S6 uses 96, S7 uses 99. Not in our file. A supplier GSTIN should not start with either, so leaving them out is probably right. Confirm. |
| [ ] | Fill `verified_on` and `source_url` at the top of the file | This is what clears the `doctor` warning. |

The two official pages disagree with each other on 25/26 and 96/99. If you cannot settle it from them, ask the CA you interview.

## L. Legal citations in the payout policy ([policy.md](policy.md))

| Done | Provision | What to confirm | Where |
|---|---|---|---|
| [ ] | CGST Act s.16(2)(aa) | The current text (in force from 1 Jan 2022): invoice furnished by the supplier and communicated to the buyer under s.37. Only secondary sources were seen | CBIC's current CGST Act (taxinformation.cbic.gov.in) |
| [ ] | CGST Act s.16(2), second proviso | Whether the Finance Act 2022 rewording changed the 180-day rule as the policy uses it | Same |
| [x] | CGST Act s.16(2)(c) | Read in CBIC's consolidated Act as on 31.08.2021 | [PDF](https://cbic-gst.gov.in/pdf/CGST-Act-Updated-31082021.pdf) |
| [x] | CGST Rules r.37A | Read in Notification 26/2022-Central Tax, para 6 | [PDF](https://gstcouncil.gov.in/sites/default/files/2024-05/ct26-2022.pdf) |
| [ ] | 2025 High Court reading of s.16(2)(aa) | Whether it was appealed or followed by a CBIC circular | Court records, CBIC circulars |

## When every box is ticked

```bash
uv run invoiceguard doctor
```

The "GST config verified" line should say OK. Then results can be produced with `--publish`.
