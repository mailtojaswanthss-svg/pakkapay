// The review page: a list, and one payment with everything needed to judge it.
// It holds no rules. An approval quotes the hash and amount shown, and the server
// refuses it if the decision changed since.
import { batchName, isFollowUp, originOf, $, PARTS, PAYOUT, PAYOUT_PROBLEMS, STATUS, api, ask, checkText, count, day, decidedBy, describe, downloadCsv, el, moment, money, moneyBar, split, statusText, sum, toast } from "./lib.js";

const VIEWS = {
  pending: ["Waiting", (i) => i.state === "pending"],
  held: ["GST held", (i) => i.document.hold_paise > 0],
  no_payout: ["Stopped", (i) => i.state === "no_payout"],
  approved: ["Approved", (i) => i.state === "approved"],
  rejected: ["Rejected", (i) => i.state === "rejected"],
};
const EXTRA = { // reached from links on other pages
  pay: ["Pay now", (i) => i.document.release_paise > 0],
  blocked: ["Blocked", (i) => i.document.action === "BLOCK"],
  person: ["Needs a person", (i) => i.document.action === "ESCALATE"],
  earlier: ["Paid earlier", (i) => split(i.document).earlier > 0],
  second: ["Needs a second person", (i) => i.state === "pending" && i.needs_second && Boolean(i.first_approver)],
  trouble: ["Payment problems", (i, s) => PAYOUT_PROBLEMS.has(s.payouts.get(i.document.invoice_id)?.state)],
  ai: ["Seen by the AI", (i) => decidedBy(i.document) !== "rules"],
};
const SORTS = {
  order: ["Invoice order", (a, b) => a.id - b.id],
  amount: ["Largest first", (a, b) => b.document.total_paise - a.document.total_paise],
  held: ["Most GST held", (a, b) => b.document.hold_paise - a.document.hold_paise],
};
const view = { show: "pending", reason: "", supplier: "", words: "", sort: "order", id: null };
let state;

export function payments(shared, id, query) {
  state = shared;
  if (query.size) Object.assign(view, { show: "pending", reason: "", supplier: "", words: "" }, Object.fromEntries(query));
  if (!VIEWS[view.show] && !EXTRA[view.show]) view.show = "pending";
  const linked = state.queue.items.find((i) => i.document.invoice_id === id);
  if (linked) {
    view.id = linked.id;
    if (!shown().includes(linked)) Object.assign(view, { show: Object.keys(VIEWS).find((k) => VIEWS[k][1](linked)), reason: "", supplier: "", words: "" });
  }
  if (!shown().some((i) => i.id === view.id)) view.id = shown()[0]?.id ?? null;
  const page = el("div", { className: "review" },
    el("section", { className: "queue", attrs: { "aria-label": "Payments" } }, el("div", { id: "tools" }), el("ul", { id: "list" })),
    el("article", { id: "voucher", className: "voucher", tabIndex: -1 }));
  queueMicrotask(() => { renderList(); renderVoucher(); });
  return [page];
}

function shown() {
  const words = view.words.trim().toLowerCase();
  const test = (VIEWS[view.show] ?? EXTRA[view.show])[1];
  return state.queue.items.filter((i) => {
    const d = i.document;
    return test(i, state) && (!view.reason || d.status === view.reason) && (!view.supplier || d.vendor_id === view.supplier)
      && `${d.invoice_id} ${d.invoice_number} ${state.supplier(d).name} ${d.supplier_gstin}`.toLowerCase().includes(words);
  }).sort((SORTS[view.sort] ?? SORTS.order)[1]);
}

function change(update) {
  Object.assign(view, update);
  if (!shown().some((i) => i.id === view.id)) view.id = shown()[0]?.id ?? null;
  renderList();
  renderVoucher();
}

function renderList() {
  const tabs = Object.entries(VIEWS).concat(EXTRA[view.show] ? [[view.show, EXTRA[view.show]]] : []);
  const search = el("input", { type: "search", id: "search", value: view.words, placeholder: "Invoice, supplier or GSTIN", attrs: { "aria-label": "Search payments" } });
  search.oninput = () => { view.words = search.value; fillList(); };
  const sort = el("select", { attrs: { "aria-label": "Sort" } }, Object.entries(SORTS).map(([k, [label]]) => el("option", { value: k, textContent: label, selected: k === view.sort })));
  sort.onchange = () => { view.sort = sort.value; fillList(); };
  const narrowed = view.reason ? STATUS[view.reason] ?? view.reason : view.supplier ? state.supplier({ vendor_id: view.supplier }).name : "";
  const clear = narrowed && el("button", { type: "button", className: "chip", textContent: `Only: ${narrowed}. Show all`, onclick: () => change({ reason: "", supplier: "" }) });
  $("tools").replaceChildren(
    el("div", { className: "tabs", attrs: { role: "group", "aria-label": "Show" } }, tabs.map(([k, [label, test]]) => {
      const n = state.queue.items.filter((i) => test(i, state)).length;
      return el("button", { type: "button", onclick: () => change({ show: k, reason: "" }), attrs: { "aria-pressed": String(k === view.show) } }, `${label} `, el("b", { textContent: n }));
    })),
    el("div", { className: "find" }, search, sort),
    ...(clear ? [clear] : []),
    el("div", { className: "summary" }, el("span", { id: "summary" }), el("button", { type: "button", className: "link", textContent: "Download list", onclick: exportList })),
  );
  fillList();
}

function fillList() {
  const items = shown();
  const pay = sum(items, (i) => i.document.release_paise);
  $("summary").textContent = `${count(items.length, "invoice")}${pay ? `, ${money(pay)} to pay` : ""}`;
  $("list").replaceChildren(...items.map((i) => {
    const d = i.document;
    return el("li", {}, el("button", { type: "button", onclick: () => select(i.id), attrs: { "aria-current": i.id === view.id ? "true" : null } },
      el("span", { className: "name", textContent: state.supplier(d).name }),
      el("span", { className: "num", textContent: money(d.release_paise || d.total_paise) }),
      el("small", { textContent: `${d.invoice_number}, ${statusText(d)}` }),
      moneyBar(split(d), "thin")));
  }));
  if (!items.length) $("list").append(el("li", {}, el("p", { className: "empty", textContent: view.words ? "No payment matches that search." : "Nothing here." })));
}

function exportList() {
  downloadCsv(`pakkapay-batch-${state.batch}-${view.show}.csv`,
    ["Invoice", "Supplier", "GSTIN", "Date", "Total", "Pay now", "GST held", "Review hold by", "Reason", "State"],
    shown().map(({ document: d, state: s }) => [d.invoice_number, state.supplier(d).name, d.supplier_gstin, d.invoice_date, d.total_paise / 100, d.release_paise / 100, d.hold_paise / 100, d.hold_review_by, statusText(d), s]));
}

function select(id) {
  view.id = id;
  fillList();
  renderVoucher();
  $("list").querySelector("[aria-current]")?.scrollIntoView({ block: "nearest" });
  $("voucher").focus({ preventScroll: true });
  if (matchMedia("(max-width: 900px)").matches) $("voucher").scrollIntoView();
  else scrollTo(0, 0);
}

export function step(by) { // J and K keys
  const items = shown();
  const next = items[items.findIndex((i) => i.id === view.id) + by];
  if (next) select(next.id);
}

// --- one payment -------------------------------------------------------------------------------

function headline(d) {
  if (d.action === "RELEASE_FULL") return `Pay ${money(d.release_paise)}`;
  if (d.action === "RELEASE_WITH_GST_HOLD") return `Pay ${money(d.release_paise)}, hold ${money(d.hold_paise)}`;
  return d.action === "BLOCK" ? "Do not pay" : "A person must sort this out";
}

const NEXT_STEP = {
  NOT_IN_2B: "Ask the supplier to report this invoice in GSTR-1. The GST can be paid once it appears in GSTR-2B.",
  SUPPLIER_3B_NOT_FILED: "Ask the supplier to file GSTR-3B. The GST can be paid once the tax is deposited.",
  TAX_MISMATCH: "Ask the supplier to correct the tax they reported. Only the missing part is held.",
  DUPLICATE: "Check it against the earlier entry. If it is a repeat, delete it from the books.",
  WRONG_GSTIN: "Ask for a corrected invoice before paying anything.",
  CREDIT_NOTE: "Agree the reduced amount with the supplier, then book the credit note.",
  UNRESOLVED: "Compare the possible rows below by hand.",
};

function facts(rows) {
  return el("dl", {}, rows.flatMap(([k, v]) => [el("dt", { textContent: k }), el("dd", { textContent: v })]));
}

// Everything in the review document is shown: the approval covers all of it.
function renderVoucher(message = "") {
  const item = state.queue.items.find((i) => i.id === view.id);
  if (!item) {
    $("voucher").replaceChildren(el("p", { className: "empty", textContent: "Pick a payment from the list." }));
    return;
  }
  const d = item.document;
  const amounts = split(d);
  const proof = el("section", {}, el("p", { className: "note", textContent: "Loading the records." }));
  const story = el("section", {});
  $("voucher").replaceChildren(
    el("header", {},
      el("h1", { textContent: state.supplier(d).name }),
      el("p", { className: "note", textContent: `Invoice ${d.invoice_number}, dated ${day(d.invoice_date)}` })),
    el("p", { className: "verdict", textContent: headline(d) }),
    el("p", { className: "because" }, el("strong", { textContent: `${statusText(d)}. ` }), NEXT_STEP[d.status] ?? "The number, date and amounts agree and the supplier has filed."),
    isFollowUp(d.batch) && el("p", { className: "note", textContent: `Follow-up: this GST was held in batch ${originOf(d.batch)}. ${d.release_paise ? "The credit is now safe, so the held GST can be paid." : "Nothing new can be paid yet."}` }) || "",
    moneyBar(amounts),
    el("ul", { className: "key plain" }, PARTS.filter(([k]) => amounts[k]).map(([k, label]) =>
      el("li", {}, el("i", { className: k }), el("span", { textContent: label }), el("b", { textContent: money(amounts[k]) })))),
    decide(item, message),
    proof,
    story,
    el("details", { className: "record", open: item.state === "pending" }, el("summary", { textContent: item.state === "pending" ? "Full record you are approving" : "Full record" }),
      facts([
        ["Supplier", `${d.vendor_id}, GSTIN ${d.supplier_gstin}`],
        ["Invoice total", money(d.total_paise)],
        ["Goods or services", money(d.taxable_paise)],
        ["GST", money(d.tax_paise)],
        ["Legal basis", d.legal_basis],
        ["Review the hold by", d.hold_review_by ? day(d.hold_review_by) : "No GST held"],
        ["Decided by", d.note || "No note"],
        ["Limits that changed it", d.bounds.length ? d.bounds.join(", ") : "None"],
        ["Reference", `${d.invoice_id}, batch ${batchName(d.batch)}, method ${d.arm}`],
        ["Fingerprint", item.decision_hash],
      ])),
  );
  loadProof(d, proof);
  loadStory(d, story);
}

function decide(item, message) {
  const d = item.document;
  const box = el("div", { className: "decide" });
  if (message) box.append(el("p", { className: "message", textContent: message, attrs: { role: "alert" } }));
  if (item.state === "pending") {
    if (!state.canDecide) {
      box.append(el("p", { className: "people", textContent: "Waiting for someone who can approve. You can only look." }));
      return box;
    }
    if (item.needs_second) box.append(el("p", { className: "people", textContent: item.first_approver
      ? `${item.first_approver} approved this. It needs one more person.` : "This is a large payment, so two different people must approve it." }));
    const approve = el("button", { type: "button", className: "primary", textContent: `Approve ${money(d.release_paise)}` });
    const reject = el("button", { type: "button", textContent: "Reject" });
    approve.disabled = Boolean(state.queue.kill_switch);
    approve.onclick = () => act(item, [approve, reject], item.needs_second && !item.first_approver ? "First approval recorded" : "Approved", () =>
      api(`/decisions/${item.id}/approve`, { decision_hash: item.decision_hash, release_paise: d.release_paise }));
    reject.onclick = async () => {
      const reason = await ask("Reject this payment?", "Nothing will be paid for this invoice in this batch.", "Reject");
      if (reason) act(item, [approve, reject], "Rejected", () =>
        api(`/decisions/${item.id}/reject`, { decision_hash: item.decision_hash, reason }));
    };
    box.append(el("div", { className: "buttons" }, approve, reject, item.first_approver && nextButton(item)));
    return box;
  }
  if (item.state === "no_payout") {
    box.append(el("p", { className: "note", textContent: d.hold_paise ? "The GST stays held. The next follow-up checks it again." : "There is nothing to approve. Fix the cause, then run the batch again." }));
    return box;
  }
  const payout = state.payouts.get(d.invoice_id);
  box.append(el("p", { className: "done", textContent: `${item.state === "approved" ? "Approved" : "Rejected"} by ${item.state === "approved" && item.first_approver ? `${item.first_approver} and ` : ""}${item.decided_by}` }));
  if (item.state === "approved") {
    box.append(el("p", { className: "note", textContent: payout ? PAYOUT[payout.state] ?? payout.state : PAYOUT.APPROVED }));
    if (payout?.last_error) box.append(el("p", { className: "note", textContent: `Reported: ${payout.last_error}` }));
  }
  box.append(el("div", { className: "buttons" }, nextButton(item)));
  return box;
}

// Never open the next payment by itself: a double click would approve it unread.
function nextButton(item) {
  const next = state.queue.items.find((i) => i.state === "pending" && i !== item && !i.first_approver);
  return next && el("button", { type: "button", id: "next", textContent: "Review the next one", onclick: () => {
    change({ show: "pending", reason: "", supplier: "", words: "", id: next.id });
    select(next.id);
  } });
}

async function act(item, buttons, word, send) {
  for (const b of buttons) b.disabled = true;
  let problem = "";
  try {
    await send();
  } catch (error) {
    problem = `Nothing was recorded. ${error.message}`;
  }
  try {
    await state.reload(); // show what the server now holds, not what we hope it holds
  } catch (error) {
    problem ||= error.message;
  }
  if (!$("voucher")) return; // the reviewer moved to another page
  renderList();
  if (view.id === item.id) renderVoucher(problem);
  if (!problem) {
    toast(`${word}: ${state.supplier(item.document).name}, ${item.document.invoice_number}`);
    $("next")?.focus();
  }
}

// --- the proof: books next to GSTR-2B ------------------------------------------------------------

const ROLE = { matched: "GSTR-2B", chosen_by_ai: "GSTR-2B, found by AI", considered: "GSTR-2B, possible" };
const COMPARED = [
  ["Invoice number", "invoice_number", String],
  ["Date", "invoice_date", day],
  ["Taxable value", "taxable_paise", money],
  ["CGST", "cgst_paise", money],
  ["SGST", "sgst_paise", money],
  ["IGST", "igst_paise", money],
];

async function loadProof(d, box) {
  let proof;
  try {
    proof = await api(`/batches/${d.batch}/invoices/${encodeURIComponent(d.invoice_id)}/evidence`);
  } catch (error) {
    box.replaceChildren(el("h2", { textContent: "Your books and GSTR-2B" }), el("p", { className: "note", textContent: `Records not available: ${error.message}.` }));
    return;
  }
  const { invoice, rows, filing } = proof;
  const single = rows.length === 1 && rows[0].row.doc_type === "INV";
  const fields = COMPARED.filter(([, key]) => !key.endsWith("gst_paise") || invoice[key] || rows.some((r) => r.row[key]));
  const body = fields.map(([label, key, show]) => el("tr", {},
    el("th", { textContent: label, scope: "row" }),
    el("td", { textContent: show(invoice[key]) }),
    rows.map(({ row }) => {
      const differs = single && row[key] !== invoice[key];
      const same = !single && row.doc_type === "INV" && row[key] === invoice[key];
      return el("td", { className: differs ? "differs" : "" }, show(row[key]), differs && el("small", { textContent: "differs" }), same && el("small", { textContent: "same" }));
    }),
    !rows.length && el("td", { className: "differs", textContent: "Not reported" })));
  const head = rows.length ? rows.map((r) => r.row.doc_type === "CRN" ? "Credit note in GSTR-2B" : ROLE[r.role]) : ["GSTR-2B"];
  const filed = filing?.gstr3b_filed_on;
  box.replaceChildren(
    el("h2", { textContent: "Your books and GSTR-2B" }),
    el("div", { className: "scroll" }, el("table", { className: "compare" },
      el("thead", {}, el("tr", {}, el("td", {}), ["Your books", ...head].map((h) => el("th", { textContent: h, scope: "col" })))),
      el("tbody", {}, body))),
    el("p", { className: filed ? "fact good" : "fact bad", textContent: filed ? `Supplier filed GSTR-3B on ${day(filed)}` : !filing ? "Nobody has said whether this supplier filed GSTR-3B" : "Supplier had not filed GSTR-3B by the check date" }),
    ...proof.prior_payouts.map((p) => el("p", { className: "fact", textContent: `Already paid ${money(p.amount_paise)} on ${day(p.paid_on)}` })),
  );
}

// --- the story: who decided, and what the code checked --------------------------------------------

async function loadStory(d, box) {
  let events;
  try {
    events = await api(`/batches/${d.batch}/invoices/${encodeURIComponent(d.invoice_id)}/history`);
  } catch (error) {
    box.replaceChildren(el("p", { className: "note", textContent: `Could not load the history: ${error.message}` }));
    return;
  }
  const last = (action) => events.findLast((e) => e.action === action)?.outputs;
  const said = last("resolver_proposed");
  const verified = last("verified");
  box.replaceChildren(
    ...(said ? [aiPanel(said, verified)] : []),
    el("h2", { textContent: "History" }),
    el("ol", { className: "steps" }, events.map((e) => el("li", {}, describe(e), el("time", { dateTime: e.timestamp, textContent: moment(e.timestamp) })))),
  );
}

function aiPanel(said, verified) {
  let reply = null;
  try { reply = JSON.parse(said.raw_output); } catch { /* shown as plain text below */ }
  const unsure = reply?.proposed_status === "CANNOT_DECIDE";
  const answer = STATUS[reply?.proposed_status] ?? (unsure ? "It could not decide" : null);
  const passed = verified?.passed && !unsure;
  return el("div", { className: `ai ${passed ? "passed" : "refused"}` },
    el("h2", { textContent: passed ? "AI answered, code agreed" : unsure ? "The AI was unsure, so a person decides" : "AI answered, code refused" }),
    el("p", {}, "The rules could not settle this one, so the AI was asked. ",
      answer && el("strong", { textContent: `Its answer: ${answer}` }),
      answer && typeof reply.confidence === "number" ? `, ${Math.round(reply.confidence * 100)}% confident.` : answer && "."),
    verified && el("ul", { className: "checks" }, verified.checks.map((c) =>
      el("li", { className: c.passed ? "ok" : "no" }, el("b", { textContent: c.passed ? "Passed" : "Failed" }), el("span", {}, checkText(c.code), !c.passed && c.detail && el("small", { textContent: c.detail }))))),
    el("details", {}, el("summary", { textContent: `Exact reply from ${said.model}` }), el("code", { textContent: said.raw_output || said.rejected })),
  );
}
