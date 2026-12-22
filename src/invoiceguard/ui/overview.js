// The first page: what is safe to pay, what is held and why, and what needs a person.
import { isFollowUp, originOf, PARTS, PAYOUT_PROBLEMS, STATUS, count, day, decidedBy, el, money, moneyBar, month, shortMoney, split, sum } from "./lib.js";

const HOLDS_SHOWN = 4;

export function overview(state) {
  const docs = state.queue.items.map((i) => i.document);
  const held = docs.filter((d) => d.hold_paise > 0);
  const waiting = state.queue.items.filter((i) => i.state === "pending");
  const totals = {};
  const counts = {};
  for (const d of docs) for (const [k, v] of Object.entries(split(d))) if (v) {
    totals[k] = (totals[k] ?? 0) + v;
    counts[k] = (counts[k] ?? 0) + 1;
  }
  return [
    hero(state, held, waiting),
    setAside(state.context?.left_out ?? []),
    el("section", { className: "sheet" },
      el("h2", { textContent: `Where ${shortMoney(sum(docs, (d) => d.total_paise))} of invoices goes` }),
      moneyBar(totals),
      el("ul", { className: "key" }, PARTS.filter(([k]) => totals[k]).map(([k, label]) =>
        el("li", {}, el("a", { href: `#/payments?show=${k}` },
          el("i", { className: k }), el("span", { textContent: label }),
          el("b", { textContent: money(totals[k]) }), el("small", { textContent: count(counts[k], "invoice") }))))),
    ),
    el("div", { className: "two" }, docs.some((d) => d.action === "BLOCK" || d.action === "ESCALATE") && needsPerson(docs), whyHeld(held)),
    el("div", { className: "two" }, whoDecided(docs), deadlines(state, held)),
    progress(state),
  ];
}

function hero(state, held, waiting) {
  const ready = sum(waiting, (i) => i.document.release_paise);
  const button = waiting.length
    ? el("a", { className: "button primary", href: "#/payments?show=pending", textContent: `Review ${count(waiting.length, "payment")}` })
    : el("a", { className: "button primary", href: "#/activity", textContent: "See what was decided" });
  const story = isFollowUp(state.batch)
    ? `A month after batch ${originOf(state.batch)}, its held GST was checked against the newer GSTR-2B. ${count(held.length, "invoice")} still can't be claimed safely.`
    : `${count(held.length, "supplier invoice")} would put your input tax credit at risk if paid in full. The goods value can go out now. Only the GST waits.`;
  return el("section", { className: "hero" },
    el("div", {},
      el("h1", { textContent: !held.length ? "No GST needs holding" : isFollowUp(state.batch) ? "GST still held" : "GST held until the credit is safe" }),
      el("p", { className: "figure", textContent: money(sum(held, (d) => d.hold_paise)) }),
      el("p", { textContent: story }),
    ),
    el("div", { className: "ready" },
      el("p", { textContent: waiting.length ? (isFollowUp(state.batch) ? "Now safe, waiting for approval" : "Waiting for your approval") : "Nothing is waiting for approval" }),
      el("p", { className: "second", textContent: money(ready) }),
      button,
    ),
  );
}

function table(title, note, head, rows) {
  return el("section", { className: "sheet" },
    el("h2", { textContent: title }), note && el("p", { className: "note", textContent: note }),
    rows.length
      ? el("table", {}, el("thead", {}, el("tr", {}, head.map((h, n) => el("th", { textContent: h, className: n ? "num" : "", scope: "col" })))), el("tbody", {}, rows))
      : el("p", { className: "note", textContent: "None in this batch." }),
  );
}

// Invoices from a business's own files that no rule was allowed to settle.
function setAside(rows) {
  return rows.length > 0 && table("Not checked, look at these yourself", "The rules can't judge these safely, so they are not in the payments list.", ["Invoice", "Total"], rows.map((r) =>
    el("tr", {}, el("td", {}, `${r.supplier}, ${r.invoice_number}`, el("small", { textContent: `Why: ${r.reason}` })),
      el("td", { className: "num", textContent: money(r.total_paise) }))));
}

function byStatus(docs, amount) {
  const groups = new Map();
  for (const d of docs) groups.set(d.status, [...(groups.get(d.status) ?? []), d]);
  return [...groups].map(([status, list]) => ({ status, n: list.length, paise: sum(list, amount) })).sort((a, b) => b.paise - a.paise);
}

function needsPerson(docs) {
  const rows = byStatus(docs.filter((d) => d.action === "BLOCK" || d.action === "ESCALATE"), (d) => d.total_paise);
  return table("Stopped before paying", "These are never paid automatically.", ["Reason", "Invoices", "Value"], rows.map((g) =>
    el("tr", {}, el("td", {}, el("a", { href: `#/payments?show=no_payout&reason=${g.status}`, textContent: STATUS[g.status] ?? g.status })),
      el("td", { className: "num", textContent: g.n }), el("td", { className: "num", textContent: money(g.paise) }))));
}

function whyHeld(held) {
  const rows = byStatus(held, (d) => d.hold_paise);
  const max = Math.max(...rows.map((r) => r.paise), 1);
  return el("section", { className: "sheet" },
    el("h2", { textContent: "Why GST is held" }),
    el("p", { className: "note", textContent: "Chase these suppliers and the credit can be claimed." }),
    el("ul", { className: "bars" }, rows.map((g) => {
      const bar = el("i", { className: "held" });
      bar.style.width = `${(g.paise / max) * 100}%`;
      return el("li", {}, el("a", { href: `#/payments?show=held&reason=${g.status}` },
        el("span", { textContent: STATUS[g.status] ?? g.status }), el("b", { textContent: money(g.paise) }),
        el("div", { className: "track" }, bar), el("small", { textContent: count(g.n, "invoice") })));
    })),
    el("a", { className: "more", href: "#/suppliers", textContent: "See the suppliers" }),
  );
}

function whoDecided(docs) {
  const n = { rules: 0, ai: 0, unsure: 0, refused: 0 };
  for (const d of docs) n[decidedBy(d)] += 1;
  const asked = n.ai + n.unsure + n.refused;
  const line = (value, text) => el("li", {}, el("b", { textContent: value }), el("span", { textContent: text }));
  return el("section", { className: "sheet" },
    el("h2", { textContent: "Who decided" }),
    el("p", { className: "note", textContent: asked ? `Plain rules settle what they can. The AI saw only ${count(asked, "invoice")}, and code checked each answer.` : "Plain rules settled this whole batch. The AI was not needed." }),
    el("ul", { className: "tally" },
      line(n.rules, "settled or stopped by rules"),
      asked ? line(n.ai, "AI answers that passed every code check") : null,
      n.unsure ? line(n.unsure, "where the AI was unsure, sent to a person") : null,
      asked ? line(n.refused, "AI answers refused by code, sent to a person") : null,
      line(0, "payments approved without a person")),
  );
}

function deadlines(state, held) {
  const next = [...held].sort((a, b) => a.hold_review_by.localeCompare(b.hold_review_by)).slice(0, HOLDS_SHOWN);
  return table("Next holds to look at", "Unpaid for 180 days, the credit must be reversed. These dates leave 30 days to act.", ["Supplier", "Review by", "GST held"], next.map((d) =>
    el("tr", {}, el("td", {}, el("a", { href: `#/payments/${d.invoice_id}`, textContent: state.supplier(d).name }), el("small", { textContent: d.invoice_number })),
      el("td", { className: "num", textContent: day(d.hold_review_by) }), el("td", { className: "num", textContent: money(d.hold_paise) }))));
}

function progress(state) {
  const n = (s) => state.queue.items.filter((i) => i.state === s).length;
  const payouts = [...state.payouts.values()];
  const paid = payouts.filter((p) => p.state === "CONFIRMED").length;
  const trouble = payouts.filter((p) => PAYOUT_PROBLEMS.has(p.state)).length;
  const step = (value, label, href) => el("li", {}, el("a", { href }, el("b", { textContent: value }), el("span", { textContent: label })));
  return el("section", { className: "sheet" },
    el("h2", { textContent: "From approval to bank" }),
    el("ol", { className: "flow" },
      step(n("pending"), "Waiting for you", "#/payments?show=pending"),
      step(state.queue.items.filter((i) => i.state === "pending" && i.first_approver).length, "Of these, need a second person", "#/payments?show=second"),
      step(n("approved"), "Approved", "#/payments?show=approved"),
      step(paid, "Confirmed by the bank", "#/payments?show=approved"),
      step(trouble, "Payment problems", "#/payments?show=trouble")),
    state.context?.own_books ? el("p", { className: "note", textContent: "Approving does not send money. Download the approved list from Payments and pay it from your bank. Take off any TDS first: PakkaPay does not work it out." })
      : el("p", { className: "note" }, "Approving does not send money. The separate command ", el("code", { textContent: `invoiceguard pay --batch ${state.batch}` }), " checks every limit again and then pays."),
  );
}

export const periodText = (c) => `GSTR-2B for ${month(c.return_period)}, checked on ${day(c.as_of)}`;
