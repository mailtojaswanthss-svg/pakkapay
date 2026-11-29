"""Review screen for InvoiceGuard (Streamlit).

Start the API first (`uv run fastapi dev`), then:

    uv run streamlit run src/invoiceguard/ui.py

The screen only talks to the API over HTTP, so a decision made here goes
through the same single decision route as any other client (H5).
"""

import os
import re
from typing import Any, Literal

import httpx
import streamlit as st

API = os.environ.get("INVOICEGUARD_API", "http://127.0.0.1:8000")
DEMO_NOTE = os.environ.get("INVOICEGUARD_DEMO_NOTE", "")  # set by the hosted demo
UPLOAD_TIMEOUT_S = 600  # OCR plus a second reading by the local LLM can take a while
DISCLAIMER = (
    "Research prototype tested on synthetic data only. Not tax or legal advice. "
    "It never pays anything: you make every decision."
)
Colour = Literal["red", "orange", "blue", "green", "violet", "gray"]
STATUS_BADGE: dict[str, tuple[str, Colour]] = {
    "needs_review": ("Needs review", "orange"),
    "needs_human_extraction": ("Read it yourself", "violet"),
    "approved": ("Approved", "green"),
    "rejected": ("Rejected", "red"),
    "needs_fix": ("Sent back for a fix", "blue"),
}
SEVERITY_BADGE: dict[str, tuple[str, Colour]] = {
    "error": ("Error", "red"),
    "warn": ("Check", "orange"),
    "info": ("Note", "gray"),
}
VERDICT_BADGE: dict[str, tuple[str, Colour]] = {
    "misread": ("Probably an OCR misread", "blue"),
    "real_error": ("Read the same twice: real", "red"),
    "unsure": ("Unsure: check the paper", "gray"),
}
DECISIONS = {"approve": "Approve", "needs_fix": "Send back for a fix", "reject": "Reject"}
# Characters Streamlit would read as Markdown, links, colours or LaTeX.
MARKDOWN_SPECIALS = re.compile(r"([\\`*_{}\[\]()#+\-.!|<>~$:])")


def plain(text: str | None) -> str:
    """Show untrusted text (read from an invoice, or typed by a user) literally.

    Without this, an invoice number like "[pay here](http://...)" would become a link.
    """
    return MARKDOWN_SPECIALS.sub(r"\\\1", text or "")


def percent(p: float) -> str:
    """0.004 -> "0.4%", 0.37 -> "37%": small risks keep one decimal."""
    return f"{p:.1%}" if p < 0.1 else f"{p:.0%}"


def api() -> httpx.Client:
    return httpx.Client(base_url=API, timeout=30)


def show_error(response: httpx.Response) -> None:
    try:
        detail = response.json().get("detail", response.text)
    except ValueError:
        detail = response.text
    st.error(f"{response.status_code}: {detail}")


def sidebar(client: httpx.Client) -> None:
    with st.sidebar:
        st.header("Check an invoice")
        with st.form("upload", clear_on_submit=True):
            file = st.file_uploader("Invoice", type=["pdf", "png", "jpg", "jpeg"])
            sent = st.form_submit_button("Check it", type="primary")
        if sent and file is not None:
            with st.spinner("Reading and checking..."):
                r = client.post(
                    "/invoices",
                    files={"file": (file.name, file.getvalue(), file.type)},
                    timeout=UPLOAD_TIMEOUT_S,
                )
            if r.status_code == 201:
                st.session_state.selected = r.json()["id"]
            else:
                show_error(r)

        st.header("Queue")
        queue = client.get("/invoices").json()
        if not queue:
            st.caption("Nothing uploaded yet.")
        for row in queue:
            label, _ = STATUS_BADGE.get(row["status"], (row["status"], "gray"))
            risk = "" if row["risk"] is None else f" · risk {percent(row['risk'])}"
            title = f"{plain(row['number'] or row['file_name'])} · {label}{risk}"
            if st.button(title, key=row["id"], width="stretch"):
                st.session_state.selected = row["id"]


def show_findings(review: dict[str, Any]) -> None:
    findings = review["findings"]
    st.subheader(f"Findings ({len(findings)})")
    if review["needs_human_extraction"]:
        st.warning(
            "OCR wasn't sure about this invoice, so no checks ran. Read it yourself before "
            "deciding. Reasons: " + "; ".join(review["needs_human_extraction"])
        )
        return
    if not findings:
        st.success("Every check passed: rules, purchase order, bank payment and history.")
    for f in findings:
        with st.container(border=True):
            label, colour = SEVERITY_BADGE[f["severity"]]
            st.badge(f"{label} · {f['code']}", color=colour)
            st.write(plain(f["message"]))
            st.caption(f["explanation"])
            verdict = f["verdict"]
            if verdict:
                v_label, v_colour = VERDICT_BADGE[verdict["label"]]
                st.badge(v_label, color=v_colour)
                st.caption(verdict["reason"])
                if verdict["readings"]:
                    rows = [
                        {"field": name, "OCR read": first, "second reading": second}
                        for name, (first, second) in verdict["readings"].items()
                    ]
                    st.dataframe(rows, hide_index=True, width="stretch")


def show_risk(review: dict[str, Any]) -> None:
    risk = review["risk"]
    st.subheader("Risk")
    if risk is None:
        st.caption("No risk score: no checks ran, or no trained model (run `eval-risk`).")
        return
    st.metric("Risk score", percent(risk["probability"]), help=risk["note"])
    st.caption("Flagged for a closer look." if risk["flagged"] else "Not flagged.")
    rows = [
        {
            "why": r["label"],
            "value": round(r["value"], 3),
            "effect": "raises risk" if r["push"] > 0 else "lowers risk",
        }
        for r in risk["reasons"]
    ]
    st.dataframe(rows, hide_index=True, width="stretch")
    st.caption(risk["note"])


def show_extraction(review: dict[str, Any]) -> None:
    matching = review["matching"]
    if matching:
        st.subheader("Purchase order and payment")
        st.write(
            f"PO **{plain(matching['po_number'] or 'none')}** ({matching['po_match']} match) · "
            f"payment: **{matching['payment']}** {', '.join(matching['payment_txns'])}"
        )
    with st.expander(f"What was read ({review['engine']})"):
        # "printed" next to "value": a repaired GSTIN shows what the invoice really says.
        fields = [
            {
                "field": name,
                "value": f["value"],
                "printed": f["printed"],
                "confidence": round(f["confidence"], 2),
                "note": f["note"],
            }
            for name, f in review["fields"].items()
        ]
        st.dataframe(fields, hide_index=True, width="stretch")
        if review["lines"]:
            st.dataframe(review["lines"], hide_index=True, width="stretch")


def decision_form(client: httpx.Client, detail: dict[str, Any]) -> None:
    review = detail["review"]
    st.subheader("Your decision")
    if review["status"] in ("approved", "rejected"):
        d = detail["decision"]
        st.info(f"{review['status'].capitalize()} by {plain(d['reviewer'])}. Decisions are final.")
        return
    with st.form("decide"):
        choice = st.radio(
            "Decision",
            list(DECISIONS),
            format_func=DECISIONS.__getitem__,
            horizontal=True,
            index=None,  # no default: the reviewer has to choose
        )
        reviewer = st.text_input("Your name")
        note = st.text_area("Note (needed to approve an invoice with errors)")
        sent = st.form_submit_button("Record decision", type="primary")
    if sent and choice is None:
        st.error("Pick a decision first.")
    elif sent:
        body = {"decision": choice, "reviewer": reviewer, "note": note or None}
        r = client.post(f"/invoices/{review['id']}/decision", json=body)
        if r.status_code == 200:
            st.rerun()
        show_error(r)


def show_audit(client: httpx.Client, detail: dict[str, Any]) -> None:
    with st.expander("Audit trail"):
        rows = [
            {
                "time (UTC)": e["timestamp"][:19],
                "who": e["actor"],
                "what": e["action"],
                "details": e["outputs"],
                "hash": e["hash"][:12],
            }
            for e in detail["audit"]
        ]
        st.dataframe(rows, hide_index=True, width="stretch")
        chain = client.get("/audit/verify").json()
        if chain["ok"]:
            st.caption(f"Hash chain intact ({chain['checked']} events checked).")
        else:
            st.error(f"Audit log tampered with at event {chain['first_bad_id']}.")


def main() -> None:
    st.set_page_config(page_title="InvoiceGuard review", layout="wide")
    st.title("InvoiceGuard")
    st.caption(DISCLAIMER)
    if DEMO_NOTE:
        st.warning(DEMO_NOTE)
    client = api()
    try:
        client.get("/health").raise_for_status()
    except httpx.HTTPError:
        st.error(f"Can't reach the API at {API}. Start it with `uv run fastapi dev`.")
        st.stop()
    sidebar(client)
    selected = st.session_state.get("selected")
    if not selected:
        st.info("Upload an invoice, or pick one from the queue.")
        return
    r = client.get(f"/invoices/{selected}")
    if r.status_code != 200:
        show_error(r)
        return
    detail = r.json()
    review = detail["review"]
    label, colour = STATUS_BADGE.get(review["status"], (review["status"], "gray"))
    st.header(plain(review["fields"]["invoice_number"]["value"] or review["file_name"]))
    st.badge(label, color=colour)
    st.caption(f"{review['id']} · {plain(review['file_name'])}")
    left, right = st.columns([3, 2])
    with left:
        show_findings(review)
    with right:
        show_risk(review)
        show_extraction(review)
    decision_form(client, detail)
    show_audit(client, detail)


if __name__ == "__main__":  # `streamlit run` runs this file as __main__; tests import it
    main()
