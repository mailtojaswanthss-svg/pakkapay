// The review screen. It holds no rules: every approval goes through
// POST /decisions/{id}/approve with the hash and amount shown here, and the server
// refuses it if the decision changed since. Text is only ever set with textContent.

const $ = (id) => document.getElementById(id);
const RUPEES = new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR" });
const money = (paise) => RUPEES.format(paise / 100);
const day = (iso) => new Date(`${iso}T00:00:00`).toLocaleDateString("en-IN", { dateStyle: "medium" });

const STATUS = {
  MATCHED: "Matches GSTR-2B",
  NOT_IN_2B: "Not in GSTR-2B",
  SUPPLIER_3B_NOT_FILED: "Supplier has not filed GSTR-3B",
  TAX_MISMATCH: "GSTR-2B shows less tax",
  DUPLICATE: "Booked twice or already paid",
  WRONG_GSTIN: "Wrong GSTIN",
  CREDIT_NOTE: "Has a credit note",
  UNRESOLVED: "Could not be settled",
};
const FILTERS = [
  ["pending", "Waiting"],
  ["approved", "Approved"],
  ["rejected", "Rejected"],
  ["no_payout", "Not payable"],
];
const PAYOUT = {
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

const state = { batch: null, queue: null, payouts: new Map(), filter: "pending", id: null };
let loads = 0; // ignore answers to an older request

function el(tag, props = {}, ...children) {
  const node = Object.assign(document.createElement(tag), props);
  node.append(...children.filter((c) => c !== null && c !== undefined));
  return node;
}

async function api(path, body) {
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
  const detail = typeof data?.detail === "string" ? data.detail : `error ${response.status}`;
  throw new Error(detail);
}

// --- loading ---------------------------------------------------------------------------

async function load() {
  const mine = ++loads;
  const batch = state.batch;
  const [queue, payouts, chain] = await Promise.all([
    api(`/batches/${batch}/queue`),
    api(`/batches/${batch}/payouts`),
    api("/audit/verify"),
  ]);
  if (mine !== loads) return;
  state.queue = queue;
  state.payouts = new Map(payouts.map((p) => [p.invoice_id, p]));
  $("chain").textContent = chain.ok
    ? `Audit log checked: ${chain.checked} events, chain unbroken.`
    : `Audit log is broken at event ${chain.first_bad_id}. Stop and investigate before approving.`;
  const kill = queue.kill_switch;
  $("stopped").hidden = !kill;
  if (kill) $("stopped").textContent = `Batch ${batch} was stopped by ${kill.set_by}: ${kill.reason}. Nothing more can be approved or paid.`;
  $("stop").disabled = Boolean(kill);
  if (!queue.items.some((i) => i.id === state.id)) state.id = null;
  state.id ??= shown()[0]?.id ?? null;
  renderList();
  renderVoucher();
}

async function start() {
  $("approver").value = sessionStorage.getItem("approver") ?? "";
  try {
    const batches = await api("/batches");
    if (!batches.length) {
      $("voucher").replaceChildren(
        el("h2", { textContent: "No batch to review yet" }),
        el("p", {}, "Decide one first, then press Refresh: ", el("code", { textContent: "uv run invoiceguard run --batch 1 --arm rules_only" })),
      );
      return;
    }
    if (!batches.includes(state.batch)) state.batch = batches[0];
    $("batch").replaceChildren(...batches.map((b) => el("option", { value: b, textContent: b, selected: b === state.batch })));
    await load();
  } catch (error) {
    $("voucher").replaceChildren(el("p", { className: "message", textContent: error.message }));
  }
}

// --- the list ----------------------------------------------------------------------------

function shown() {
  const words = $("search").value.trim().toLowerCase();
  return state.queue.items.filter((i) => {
    const d = i.document;
    const text = `${d.invoice_id} ${d.invoice_number} ${d.vendor_id} ${d.supplier_gstin}`.toLowerCase();
    return i.state === state.filter && text.includes(words);
  });
}

function renderList() {
  $("filters").replaceChildren(
    ...FILTERS.map(([key, label]) => {
      const n = state.queue.items.filter((i) => i.state === key).length;
      const button = el("button", { type: "button", textContent: `${label} ${n}` });
      button.setAttribute("aria-pressed", String(key === state.filter));
      button.onclick = () => {
        state.filter = key;
        state.id = shown()[0]?.id ?? null;
        renderList();
        renderVoucher();
      };
      return button;
    }),
  );
  const items = shown();
  $("list").replaceChildren(
    ...items.map((i) => {
      const d = i.document;
      const button = el(
        "button",
        { type: "button" },
        el("span", { textContent: d.invoice_number }),
        el("span", { className: "amount", textContent: money(d.release_paise || d.total_paise) }),
        el("span", { className: "sub", textContent: STATUS[d.status] ?? d.status }),
        el("span", { className: "sub", textContent: d.hold_paise ? "GST held" : "" }),
      );
      if (i.id === state.id) button.setAttribute("aria-current", "true");
      button.onclick = () => select(i.id);
      return el("li", {}, button);
    }),
  );
  if (!items.length) $("list").append(el("li", {}, el("p", { className: "empty", textContent: "No invoices here." })));
}

function select(id) {
  state.id = id;
  renderList();
  renderVoucher();
  $("list").querySelector("[aria-current]")?.scrollIntoView({ block: "nearest" });
  $("voucher").focus({ preventScroll: true });
  if (matchMedia("(max-width: 800px)").matches) $("voucher").scrollIntoView();
}

// --- one voucher ---------------------------------------------------------------------------

function headline(d) {
  if (d.action === "RELEASE_FULL") return `Pay ${money(d.release_paise)}`;
  if (d.action === "RELEASE_WITH_GST_HOLD") return `Pay ${money(d.release_paise)}, hold ${money(d.hold_paise)} GST`;
  if (d.action === "BLOCK") return "Do not pay";
  return "A person must sort this out";
}

function splitBar(d) {
  const pays = d.release_paise + d.hold_paise > 0;
  const parts = pays
    ? [
        ["now", "Pay now", d.release_paise],
        ["held", "GST held", d.hold_paise],
        ["earlier", "Paid earlier", d.total_paise - d.release_paise - d.hold_paise],
      ]
    : [["unpaid", "Invoice total, none of it paid by this decision", d.total_paise]];
  const visible = parts.filter(([, , paise]) => paise > 0);
  const bar = el("div", { className: "split" });
  bar.setAttribute("aria-hidden", "true"); // the key below says the same in words
  for (const [name, , paise] of visible) {
    const span = el("span", { className: name });
    span.style.flexGrow = String(paise / d.total_paise);
    bar.append(span);
  }
  const key = el(
    "ul",
    { className: "key" },
    ...visible.map(([name, label, paise]) =>
      el("li", {}, el("i", { className: name }), `${label} `, el("b", { textContent: money(paise) })),
    ),
  );
  return [bar, key];
}

function facts(rows) {
  return el("dl", {}, ...rows.flatMap(([k, v]) => [el("dt", { textContent: k }), el("dd", { textContent: v })]));
}

// Everything in the review document is shown: the approval covers all of it.
function renderVoucher(message = "") {
  const item = state.queue.items.find((i) => i.id === state.id);
  if (!item) {
    $("voucher").replaceChildren(el("p", { className: "empty", textContent: "Pick an invoice from the list." }));
    return;
  }
  const d = item.document;
  const history = el("ol", { className: "steps" });
  $("voucher").replaceChildren(
    el("h2", { textContent: `Invoice ${d.invoice_number}` }),
    el("p", { className: "supplier", textContent: `Supplier ${d.vendor_id}, GSTIN ${d.supplier_gstin}, dated ${day(d.invoice_date)}` }),
    el("p", { className: "verdict", textContent: headline(d) }),
    el("p", { className: "because", textContent: `${STATUS[d.status] ?? d.status}. ${d.legal_basis[0].toUpperCase()}${d.legal_basis.slice(1)}.` }),
    ...splitBar(d),
    decide(item, message),
    el("h3", { textContent: item.state === "pending" ? "Details you are approving" : "Details" }),
    facts([
      ["Invoice total", money(d.total_paise)],
      ["Taxable value", money(d.taxable_paise)],
      ["GST", money(d.tax_paise)],
      ["Review the hold by", d.hold_review_by ? day(d.hold_review_by) : "No GST held"],
      ["Decided by", d.note || "No note"],
      ["Limits that changed it", d.bounds.length ? d.bounds.join(", ") : "None"],
      ["Record", `${d.invoice_id}, batch ${d.batch}, method ${d.arm}`],
      ["Fingerprint", item.decision_hash],
    ]),
    el("h3", { textContent: "How this was decided" }),
    history,
  );
  loadHistory(d, history);
}

function decide(item, message) {
  const d = item.document;
  const box = el("div", { className: "decide" });
  if (message) {
    const note = el("p", { className: "message", textContent: message });
    note.setAttribute("role", "alert");
    box.append(note);
  }
  if (item.state === "pending") {
    const approve = el("button", { type: "button", className: "primary", textContent: `Approve ${money(d.release_paise)}` });
    const reject = el("button", { type: "button", textContent: "Reject" });
    approve.disabled = Boolean(state.queue.kill_switch);
    approve.onclick = () =>
      act(item, [approve, reject], () =>
        api(`/decisions/${item.id}/approve`, {
          approver: $("approver").value,
          decision_hash: item.decision_hash,
          release_paise: d.release_paise,
        }),
      );
    reject.onclick = async () => {
      if (!named(item)) return;
      const reason = await ask("Reject this payment?", "Nothing will be paid for this invoice in this batch.", "Reject");
      if (reason) act(item, [approve, reject], () =>
        api(`/decisions/${item.id}/reject`, { approver: $("approver").value, decision_hash: item.decision_hash, reason }),
      );
    };
    box.append(el("div", { className: "buttons" }, approve, reject));
    return box;
  }
  if (item.state === "no_payout") {
    box.append(el("p", { className: "hint", textContent: "There is nothing to approve. Sort it out with the supplier, then decide the batch again." }));
    return box;
  }
  const payout = state.payouts.get(d.invoice_id);
  const word = item.state === "approved" ? "Approved" : "Rejected";
  box.append(el("p", { className: "done", textContent: `${word} by ${item.decided_by}` }));
  if (item.state === "approved") {
    box.append(el("p", { className: "hint", textContent: payout ? PAYOUT[payout.state] ?? payout.state : PAYOUT.APPROVED }));
    if (payout?.last_error) box.append(el("p", { className: "hint", textContent: `Reported: ${payout.last_error}` }));
  }
  // Never jump to the next invoice by itself: a double click would approve it unread.
  const next = state.queue.items.find((i) => i.state === "pending");
  if (next) {
    const button = el("button", { type: "button", textContent: "Review the next one waiting" });
    button.onclick = () => {
      state.filter = "pending";
      $("search").value = "";
      select(next.id);
    };
    box.append(el("div", { className: "buttons" }, button));
  }
  return box;
}

function named(item) {
  if ($("approver").value.trim()) return true;
  if (state.id === item.id) renderVoucher("Type your name at the top first. It is recorded with your decision.");
  $("approver").focus();
  return false;
}

async function act(item, buttons, send) {
  if (!named(item)) return;
  for (const b of buttons) b.disabled = true;
  let problem = "";
  try {
    await send();
  } catch (error) {
    problem = `Nothing was recorded. ${error.message}`;
  }
  try {
    await load(); // show what the server now holds, not what we hope it holds
  } catch (error) {
    problem ||= error.message;
  }
  if (problem && state.id === item.id) renderVoucher(problem);
}

// --- the audit trail, in words ----------------------------------------------------------------

function describe(e) {
  const o = e.outputs;
  switch (e.action) {
    case "matched": return `Rules compared it with GSTR-2B: ${STATUS[o.status] ?? o.status} (${o.reasons.join(", ") || "no reason code"})`;
    case "resolver_proposed": return o.rejected ? `The AI's reply was unusable: ${o.rejected}` : `The AI (${o.model}) proposed an answer`;
    case "verified": return o.passed ? `Code checked the AI's answer: all ${o.checks.length} checks passed` : "Code checked the AI's answer and refused it";
    case "decided": return `Policy set the payment: ${money(o.release_paise)} to pay, ${money(o.hold_paise)} held`;
    case "approved": return `${o.approver} approved ${money(o.release_paise)}`;
    case "rejected": return `${o.approver} rejected it: ${o.reason}`;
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

async function loadHistory(d, list) {
  let events;
  try {
    events = await api(`/batches/${d.batch}/invoices/${encodeURIComponent(d.invoice_id)}/history`);
  } catch (error) {
    list.replaceChildren(el("li", { textContent: `Could not load the history: ${error.message}` }));
    return;
  }
  list.replaceChildren(
    ...events.map((e) => {
      const li = el("li", {}, describe(e), el("time", { dateTime: e.timestamp, textContent: new Date(e.timestamp).toLocaleString("en-IN", { dateStyle: "medium", timeStyle: "short" }) }));
      if (e.action === "resolver_proposed" && e.outputs.raw_output) {
        li.append(el("details", {}, el("summary", { textContent: "What the AI said" }), el("code", { textContent: e.outputs.raw_output })));
      }
      const failed = e.action === "verified" ? e.outputs.checks.filter((c) => !c.passed) : [];
      if (failed.length) li.append(el("ul", {}, ...failed.map((c) => el("li", {}, el("span", { className: "failed", textContent: `${c.code}: ` }), c.detail))));
      return li;
    }),
  );
}

// --- asking for a reason ------------------------------------------------------------------------

function ask(title, text, action) {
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

$("stop").onclick = async () => {
  const batch = state.batch;
  if (batch === null) return;
  if (!$("approver").value.trim()) {
    if (state.id !== null) renderVoucher("Type your name at the top first. It is recorded with the stop.");
    $("approver").focus();
    return;
  }
  const reason = await ask(`Stop batch ${batch}?`, "No more approvals or payments in this batch. This cannot be undone here.", "Stop this batch");
  if (!reason) return;
  let problem = "";
  try {
    await api(`/batches/${batch}/kill`, { set_by: $("approver").value, reason });
  } catch (error) {
    problem = `The batch was not stopped. ${error.message}`;
  }
  await start();
  if (problem && state.queue) renderVoucher(problem);
};
$("approver").oninput = () => sessionStorage.setItem("approver", $("approver").value);
$("search").oninput = () => state.queue && renderList();
$("refresh").onclick = start;
$("batch").onchange = () => {
  state.batch = Number($("batch").value);
  state.id = null;
  start();
};
start();
