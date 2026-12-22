// The audit log, newest first, and whether its chain of hashes is intact.
import { $, api, count, describe, el, moment } from "./lib.js";

const KINDS = {
  all: ["Everything", []],
  people: ["People", ["first_approved", "approved", "rejected", "kill_switch"]],
  ai: ["AI and its checks", ["resolver_proposed", "verified"]],
  bank: ["Payments", ["payout_intent", "payout_sent", "payout_confirmed", "payout_failed", "payout_refused", "payout_reversed", "payout_needs_review"]],
};
let kind = "all";

export function activity(state) {
  const c = state.chain;
  const page = [
    el("header", { className: "title" }, el("div", {}, el("h1", { textContent: "Activity" }), el("p", { className: "note", textContent: "Every decision, by whom or what, in the order it happened" }))),
    el("section", { className: `chain ${c.ok ? "good" : "bad"}`, attrs: { role: "status" } },
      el("strong", { textContent: c.ok ? `${count(c.checked, "event")} checked, none changed` : `The log is broken at event ${c.first_bad_id}` }),
      el("p", { textContent: c.ok ? "Each event carries the fingerprint of the one before it, so an edit or deletion inside the log would show here." : "Stop approving and find out what changed." })),
    el("div", { className: "tabs", id: "kinds", attrs: { role: "group", "aria-label": "Show" } }, Object.entries(KINDS).map(([k, [label]]) =>
      el("button", { type: "button", textContent: label, onclick: () => { kind = k; mark(); fill(state); }, attrs: { "data-kind": k } }))),
    el("ol", { className: "log", id: "log" }),
    el("div", { className: "buttons" }, el("button", { type: "button", id: "older", textContent: "Show older", hidden: true })),
  ];
  queueMicrotask(() => { mark(); fill(state); });
  return page;
}

function mark() {
  for (const b of $("kinds").children) b.setAttribute("aria-pressed", String(b.dataset.kind === kind));
}

const WHO = { human: "Person", agent: "AI", system: "Code" };

async function fill(state, before = null) {
  const asked = kind;
  const query = new URLSearchParams({ batch: state.batch });
  for (const a of KINDS[kind][1]) query.append("action", a);
  if (before) query.set("before", before);
  let page;
  try {
    page = await api(`/audit/events?${query}`);
  } catch (error) {
    $("log")?.replaceChildren(el("li", {}, el("p", { className: "message", textContent: error.message })));
    return;
  }
  if (!$("log") || asked !== kind) return;
  const docs = new Map(state.queue.items.map((i) => [i.document.invoice_id, i.document]));
  const rows = page.events.map((e) => {
    const d = docs.get(e.invoice_id);
    return el("li", {},
      el("span", { className: `who ${e.actor}`, textContent: WHO[e.actor] ?? e.actor }),
      el("span", {}, describe(e), d && el("a", { href: `#/payments/${d.invoice_id}`, textContent: `${state.supplier(d).name}, ${d.invoice_number}` })),
      el("time", { dateTime: e.timestamp, textContent: moment(e.timestamp) }));
  });
  if (!before) $("log").replaceChildren();
  $("log").append(...rows);
  if (!$("log").children.length) $("log").append(el("li", {}, el("p", { className: "empty", textContent: "Nothing of this kind yet." })));
  $("older").hidden = !page.next_before;
  $("older").onclick = () => fill(state, page.next_before);
}
