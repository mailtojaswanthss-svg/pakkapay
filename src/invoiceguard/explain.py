"""Plain-language explanations, one per finding code.

Fixed sentences written by hand, not by an LLM, so they can't invent a number
or a rule: the finding's own message carries the numbers. Legal citations are
left out until the citation table is verified by the Owner (PLAN_v1.md, working
rules). A test checks that no explanation contains a digit.
"""

EXPLANATIONS = {
    "GSTIN_INVALID": (
        "A GSTIN has a fixed format and a check character, and this one fails them, so it "
        "can't belong to a registered business. Ask the supplier to confirm their GSTIN and "
        "send a corrected invoice."
    ),
    "TAX_SPLIT_WRONG": (
        "Within one state, GST is charged as CGST plus SGST in equal halves; across states, "
        "as IGST. This invoice uses the wrong kind of tax for where the supply goes. Ask for "
        "a corrected invoice before paying."
    ),
    "TAX_RATE_MISMATCH": (
        "The GST rate on a line isn't the rate our rate table gives for that HSN/SAC code on "
        "the invoice date. Check the code and the rate with the supplier."
    ),
    "TOTAL_MISMATCH": (
        "The amounts on the invoice don't add up: quantity times price, the line totals, the "
        "tax or the grand total. Paying the printed total could mean paying the wrong amount."
    ),
    "FIELD_MISSING": (
        "A detail every tax invoice between businesses must show is missing, such as a GSTIN, "
        "the invoice number, the date, the place of supply or an HSN/SAC code. Ask for a "
        "complete invoice."
    ),
    "PLACE_OF_SUPPLY_SUSPECT": (
        "The place of supply isn't the buyer's registered state. That can be legitimate, but "
        "it decides whether IGST or CGST plus SGST applies, so confirm it."
    ),
    "DATE_SUSPECT": (
        "The invoice date doesn't fit: it is in the future, outside the purchase order's "
        "validity, or later than the payment already made for it."
    ),
    "DUPLICATE": (
        "This looks like an invoice already received: the same file, the same invoice number "
        "from the same supplier this financial year, or the same items and total under a new "
        "number. Make sure it isn't paid twice."
    ),
    "PO_MISMATCH": (
        "The invoice doesn't match its purchase order: the PO number is unknown or belongs to "
        "another supplier, or a price, quantity or item goes beyond what the PO allows."
    ),
    "PAYMENT_MISMATCH": (
        "The bank payment doesn't match this invoice: the amount differs, or the payment "
        "reference names a different invoice."
    ),
    "PRICE_ANOMALY": (
        "A unit price is far above what this supplier usually charges for the same item. "
        "Check it against the agreed price before paying."
    ),
}

UNKNOWN = "No plain-language explanation for this check yet; read the message above."


def explain(code: str) -> str:
    return EXPLANATIONS.get(code, UNKNOWN)
