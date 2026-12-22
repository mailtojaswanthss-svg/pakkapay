// Shared helpers: talking to the API, formatting, and building the page.
// Data only ever becomes text (textContent), never markup.

export const $ = (id) => document.getElementById(id);

const RUPEES = new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR" });
export const money = (paise) => RUPEES.format(paise / 100);
const LAKH = 1e5, CRORE = 1e7;
export function shortMoney(paise) {
  const r = paise / 100;
  if (r >= CRORE) return `₹${(r / CRORE).toFixed(2)} crore`;
  if (r >= LAKH) return `₹${(r / LAKH).toFixed(2)} lakh`;
  return money(paise);
}
export const day = (iso) => new Date(`${iso}T00:00:00`).toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" });
export const month = (ym) => new Date(`${ym}-01T00:00:00`).toLocaleDateString("en-IN", { month: "long", year: "numeric" });
export const moment = (iso) => new Date(iso).toLocaleString("en-IN", { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" });
export const count = (n, one, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;
export const sum = (items, pick) => items.reduce((total, i) => total + pick(i), 0);

export function el(tag, props = {}, ...children) {
  const { attrs, ...rest } = props;
  const node = Object.assign(document.createElement(tag), rest);
  for (const [k, v] of Object.entries(attrs ?? {})) if (v !== null && v !== undefined) node.setAttribute(k, v);
  node.append(...children.flat().filter((c) => c !== null && c !== undefined && c !== false));
  return node;
}

export async function api(path, body) {
  let response;
  try {
    response = await fetch(path, body && {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
  } catch {
    throw new Error("The server did not answer. Check that it is running, then press Refresh.");
  }
  const data = await response.json().catch(() => null);
  if (response.ok) return data;
  const problem = new Error(typeof data?.detail === "string" ? data.detail : `The server answered with error ${response.status}`);
  problem.status = response.status;
  if (response.status === 401) dispatchEvent(new CustomEvent("signed-out"));
  throw problem;
}

// Batch 101 is batch 1's first follow-up: next month's look at the GST that was held.
const FOLLOW_UPS = 100;
export const isFollowUp = (batch) => batch > FOLLOW_UPS;
export const originOf = (batch) => (isFollowUp(batch) ? Math.floor(batch / FOLLOW_UPS) : batch);
export const batchName = (batch) => (isFollowUp(batch) ? `${originOf(batch)}, follow-up ${batch % FOLLOW_UPS}` : `${batch}`);

let toastTimer;
export function toast(text) {
  $("toast").textContent = text;
  $("toast").classList.add("on");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => $("toast").classList.remove("on"), 4000);
}

export function ask(title, text, action) {
  $("ask-title").textContent = title;
  $("ask-text").textContent = text;
  $("ask-ok").textContent = action;
  $("ask-reason").value = "";
  const dialog = $("ask");
  dialog.returnValue = "";
  dialog.showModal();
  return new Promise((resolve) => {
    dialog.addEventListener("close", () => resolve(dialog.returnValue === "ok" ? $("ask-reason").value.trim() : ""), { once: true });
  });
}

// A spreadsheet runs a cell that starts with one of these as a formula.
const FORMULA_START = /^[=+\-@\t\r]/;
export function downloadCsv(name, header, rows) {
  const cell = (v) => {
    const text = String(v ?? "");
    const safe = typeof v === "string" && FORMULA_START.test(text) ? `'${text}` : text;
    return `"${safe.replaceAll('"', '""')}"`;
  };
  const csv = [header, ...rows].map((r) => r.map(cell).join(",")).join("\r\n");
  const url = URL.createObjectURL(new Blob(["\ufeff", csv], { type: "text/csv" }));
  el("a", { href: url, download: name }).click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

// --- words used on every page ---------------------------------------------------------------

export const STATUS = {
  MATCHED: "Matches GSTR-2B",
  NOT_IN_2B: "Missing from GSTR-2B",
  SUPPLIER_3B_NOT_FILED: "Supplier has not filed GSTR-3B",
  TAX_MISMATCH: "GSTR-2B shows less tax",
  DUPLICATE: "Booked twice or already paid",
  WRONG_GSTIN: "Wrong GSTIN on the invoice",
  CREDIT_NOTE: "Supplier issued a credit note",
  UNRESOLVED: "No safe answer found",
};
// The page is written for the public demo; a business's own books must not be called made-up.
export function labelBooks(own) {
  if (!own) return;
  for (const p of document.querySelectorAll(".demo")) p.textContent = "Your own books, kept on this computer. Not tax advice. No bank is connected.";
}

export const statusText = (d) => STATUS[d.status] ?? d.status;

// Where an invoice's money goes. Fixed order and colour everywhere.
export const PARTS = [
  ["pay", "Pay now"],
  ["held", "GST held"],
  ["blocked", "Blocked"],
  ["person", "Needs a person"],
  ["earlier", "Paid earlier"],
];
export function split(d) {
  if (d.action === "BLOCK") return { blocked: d.total_paise };
  if (d.action === "ESCALATE") return { person: d.total_paise };
  return { pay: d.release_paise, held: d.hold_paise, earlier: d.total_paise - d.release_paise - d.hold_paise };
}

export function moneyBar(amounts, className = "") {
  const total = sum(Object.values(amounts), (v) => v);
  const bar = el("div", { className: `moneybar ${className}`, attrs: { "aria-hidden": "true" } });
  for (const [key, label] of PARTS) {
    if (!amounts[key]) continue;
    const part = el("span", { className: key, title: `${label}: ${money(amounts[key])}` });
    part.style.flexGrow = String(amounts[key] / total);
    bar.append(part);
  }
  return bar;
}

// Who settled it: the note starts with the step that made the decision.
export function decidedBy(d) {
  if (d.note.startsWith("model:")) return d.action === "ESCALATE" ? "unsure" : "ai";
  if (d.note.startsWith("verifier:")) return "refused";
  return "rules";
}

const CHECKS = {
  V_SCHEMA: "The reply is complete and well formed",
  V_UNKNOWN_ROW: "Every GSTR-2B row it names is real",
  V_ROW_USED: "No row is already used by another invoice",
  V_EVIDENCE: "Every value it quotes matches the records",
  V_GSTIN_CHECKSUM: "GSTINs pass the check character",
  V_GSTIN_VENDOR: "GSTINs belong to this supplier",
  V_TOTALS: "The amounts add up",
  V_RATE: "The tax rate is right for the goods and date",
  V_SPLIT: "IGST or CGST and SGST fit the states",
  V_NUMBER: "The invoice number is the same or a likely typo",
  V_FACTS: "The filing and booking facts are true",
  V_CONFIDENCE: "The AI is confident enough",
};
export const checkText = (code) => CHECKS[code] ?? code;

export const PAYOUT = {
  APPROVED: "Approved, not sent yet",
  PENDING: "Approved, not sent yet",
  SUBMITTING: "Sending. The outcome is not known yet",
  FAILED_RETRYABLE: "No answer from the bank. The next run checks before it retries",
  SENT: "Sent, waiting for the bank",
  CONFIRMED: "Paid and confirmed",
  REFUSED: "Not sent: a limit failed right before paying",
  FAILED: "Failed. No money left the account",
  REVERSED: "Returned by the bank after sending",
  NEEDS_REVIEW: "Check this one: the bank's answer does not match what was approved",
};
export const PAYOUT_PROBLEMS = new Set(["FAILED_RETRYABLE", "REFUSED", "FAILED", "REVERSED", "NEEDS_REVIEW"]);

export function describe(e) {
  const o = e.outputs;
  switch (e.action) {
    case "batch_started": return "Run started";
    case "batch_finished": return "Run finished";
    case "matched": return `Rules compared it with GSTR-2B: ${(STATUS[o.status] ?? o.status).toLowerCase().replaceAll("gst", "GST").replace("r-2b", "R-2B").replace("r-3b", "R-3B")}`;
    case "resolver_proposed": return o.rejected ? "The AI's reply could not be used" : "The AI proposed an answer";
    case "verified": return o.passed ? `Code checked the AI's answer: ${o.checks.length === 1 ? "it passed" : `all ${o.checks.length} checks passed`}` : "Code refused the AI's answer";
    case "decided": return o.release_paise ? `Policy: pay ${money(o.release_paise)}${o.hold_paise ? `, hold ${money(o.hold_paise)} GST` : ""}` : "Policy: pay nothing yet";
    case "first_approved": return `${o.approver} approved ${money(o.release_paise)}, first of two people`;
    case "approved": return `${o.approver} approved ${money(o.release_paise)}`;
    case "rejected": return `${o.approver} rejected it: ${o.reason}`;
    case "kill_switch": return `${o.set_by} stopped the batch: ${o.reason}`;
    case "payout_intent": return `About to send ${money(o.amount_paise)} (attempt ${o.attempt})`;
    case "payout_sent": return `Sent. Bank reference ${o.gateway_ref}${o.found_on_retry ? ", found on a later check, so it was not sent twice" : ""}`;
    case "payout_confirmed": return "The bank confirmed the payment";
    case "payout_failed": return `Payment not completed: ${o.error}`;
    case "payout_refused": return `Not sent: ${o.reasons.join("; ")}`;
    case "payout_reversed": return `The bank returned ${money(o.amount_paise)}`;
    case "payout_needs_review": return `Needs a person: ${o.reason}`;
    default: return e.action;
  }
}
