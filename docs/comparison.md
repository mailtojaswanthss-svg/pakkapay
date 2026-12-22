# How PakkaPay compares

Read on 22 Dec 2026 from public pages only. "Not found" means the pages I read don't mention it, **not** that the product lacks it. I used none of these products.

| | RazorpayX | ClearTax (Max ITC) | Ramp, BILL | PakkaPay |
|---|---|---|---|---|
| Reads invoices from PDF or email | Yes | Not found | Yes | **No** |
| Pays suppliers for real | Yes | Marks invoices for the ERP | Yes | **No**: simulated, RazorpayX test mode untried |
| Checks supplier GST filing | Yes, [from GSTR-2A](https://razorpay.com/docs/x/vendor-payments/gst-credit-checker) | [Yes](https://docs.cleartax.in/product-help-and-support/for-large-businesses/clearmax-itc/vendor-payments) | Not found | Yes, from GSTR-2B and GSTR-3B, on synthetic data |
| Releases held GST once it is safe | Not found | **Yes** | Not found | Yes, after a person approves |
| Holds only the GST part | Not found (says it helps "control" payouts) | **Yes** | Not found | Yes |
| Approvals by amount | [Yes, many levels](https://razorpay.com/x/vendor-payments/) | Not found | Yes, routing | Two people above ₹5 lakh |
| Message to suppliers | Vendor portal | Sends email | Payment notices | Drafts it; you send it |
| Books and GSTR-2B side by side for each payment | Not found | Not found | Not applicable | Yes |
| Shows what the AI said and which code checks accepted or refused it | Not found | Not found | Not found | Yes |
| Audit log that shows tampering | Not found | Not found | Audit trail, tamper check not found | Yes, for edits inside the log |

Sources: the links above, [Ramp](https://ramp.com/accounts-payable), [BILL](https://www.bill.com/product/accounts-payable). The ClearTax page says it was last updated 4 years ago. The BILL page was only partly readable. Zoho Books, Tally and Open are left out: I could not read enough of their pages.

## What this means

- **Holding GST is not a new idea.** ClearTax does it. Don't claim it as an invention.
- **What is different here is proof.** For each payment a reviewer sees the two records, the AI's exact answer, the checks it had to pass, and a log that shows edits.
- **What the others do better:** reading invoices, real payments, company-wide sign-in, ERP sync, many approval levels.

## What was added because of this

| Idea | From | In PakkaPay |
|---|---|---|
| Approval by amount | RazorpayX | Above ₹5 lakh, two different people (bound B11) |
| Which suppliers put credit at risk | ClearTax | Suppliers page, sorted by GST held |
| Writing to suppliers | ClearTax | A drafted message to copy |
| Report download | RazorpayX | CSV of any list |

**Left out on purpose:** bulk approval (a person should read each payment), and a supplier risk score (one month of data can't support one; the page shows filing dates instead).

**Added later the same day:** sign-in with roles, and releasing held GST once the invoice turns up in a later GSTR-2B (ClearTax does this too).
