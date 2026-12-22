// Who is putting the input tax credit at risk, and a message to send them.
import { $, count, day, downloadCsv, el, money, statusText, sum, toast } from "./lib.js";

let chosen = null;

export function suppliers(state, id) {
  const rows = [...Map.groupBy(state.queue.items, (i) => i.document.vendor_id)].map(([vendor, items]) => {
    const docs = items.map((i) => i.document);
    return { s: state.supplier(docs[0]), docs, held: sum(docs, (d) => d.hold_paise), pay: sum(docs, (d) => d.release_paise), stopped: docs.filter((d) => !d.release_paise).length, vendor };
  }).sort((a, b) => b.held - a.held || b.stopped - a.stopped || a.s.name.localeCompare(b.s.name));
  chosen = rows.find((r) => r.vendor === id) ?? rows[0];
  const atRisk = rows.filter((r) => r.held);
  return [
    el("header", { className: "title" }, el("div", {}, el("h1", { textContent: "Suppliers" }),
      el("p", { className: "note", textContent: `${atRisk.length} of ${rows.length} suppliers have GST held` })),
      el("button", { type: "button", textContent: "Download list", onclick: () => save(state, rows) })),
    el("div", { className: "review wide" },
      el("section", { className: "sheet scroll" }, el("table", { className: "rows" },
        el("thead", {}, el("tr", {}, ["Supplier", "GSTR-3B", "Invoices", "To pay", "GST held"].map((h, n) => el("th", { textContent: h, className: n > 1 ? "num" : "", scope: "col" })))),
        el("tbody", {}, rows.map((r) => el("tr", { className: r === chosen ? "on" : "" },
          el("td", {}, el("a", { href: `#/suppliers/${r.vendor}`, textContent: r.s.name, attrs: { "aria-current": r === chosen ? "true" : null } }), el("small", { textContent: r.s.gstin })),
          el("td", {}, filed(r.s)),
          el("td", { className: "num", textContent: r.docs.length }),
          el("td", { className: "num", textContent: money(r.pay) }),
          el("td", { className: "num strong", textContent: r.held ? money(r.held) : "None" })))))),
      panel(state, chosen)),
  ];
}

function filed(s) {
  if (s.gstr3b_filed_on === undefined || !s.filing_known) return el("span", { className: "fact", textContent: "Unknown" });
  return s.gstr3b_filed_on
    ? el("span", { className: "fact good", textContent: `Filed ${day(s.gstr3b_filed_on)}` })
    : el("span", { className: "fact bad", textContent: "Not filed" });
}

function panel(state, r) {
  const problems = r.docs.filter((d) => d.status !== "MATCHED");
  const text = letter(state, r);
  const draft = el("textarea", { id: "draft", rows: 12, value: text, attrs: { "aria-label": "Message to the supplier" } });
  return el("aside", { className: "voucher", attrs: { "aria-label": r.s.name } },
    el("h1", { textContent: r.s.name }),
    el("p", { className: "note", textContent: `${count(r.docs.length, "invoice")}, ${problems.length ? `${problems.length} with a problem` : "no problems"}` }),
    problems.length ? el("ul", { className: "issues" }, problems.map((d) => el("li", {},
      el("a", { href: `#/payments/${d.invoice_id}`, textContent: d.invoice_number }), el("span", { textContent: statusText(d) }),
      el("b", { textContent: d.hold_paise ? `${money(d.hold_paise)} held` : money(d.total_paise) })))) : null,
    text ? el("h2", { textContent: "Message to send" }) : el("p", { textContent: "Nothing to ask this supplier for." }),
    text ? el("p", { className: "note", textContent: "Edit it, then paste it into your own email. PakkaPay sends nothing." }) : null,
    text ? draft : null,
    text ? el("div", { className: "buttons" }, el("button", { type: "button", className: "primary", textContent: "Copy message", onclick: copy })) : null,
    el("a", { className: "more", href: `#/payments?show=pay&supplier=${r.vendor}`, textContent: "See this supplier's payments" }),
  );
}

async function copy() {
  try {
    await navigator.clipboard.writeText($("draft").value);
    toast("Message copied");
  } catch {
    $("draft").select();
    toast("Press Ctrl+C to copy the selected message");
  }
}

const REQUEST = {
  NOT_IN_2B: "is not in our GSTR-2B. Please report it in your GSTR-1.",
  TAX_MISMATCH: "shows less tax in our GSTR-2B than on your invoice. Please correct it.",
  SUPPLIER_3B_NOT_FILED: "cannot be claimed because your GSTR-3B is not filed. Please file it.",
  WRONG_GSTIN: "has a GSTIN that does not match your registration. Please send a corrected invoice.",
};

function letter(state, r) {
  const asks = r.docs.filter((d) => REQUEST[d.status]);
  if (!asks.length) return "";
  const lines = asks.map((d) => `- Invoice ${d.invoice_number} dated ${day(d.invoice_date)}, GST ${money(d.tax_paise)}: ${REQUEST[d.status]}`);
  const held = r.held ? `\n\nWe are holding ${money(r.held)} of GST until this is fixed. The rest of these invoices is not affected by the hold.` : "";
  return `Dear ${r.s.name},\n\nWe need your help with ${count(asks.length, "invoice")}:\n\n${lines.join("\n")}${held}\n\nThank you,\n${state.context?.buyer ?? ""}`.trimEnd();
}

function save(state, rows) {
  downloadCsv(`pakkapay-batch-${state.batch}-suppliers.csv`, ["Supplier", "GSTIN", "GSTR-1 filed", "GSTR-3B filed", "Invoices", "To pay", "GST held"],
    rows.map((r) => [r.s.name, r.s.gstin, r.s.gstr1_filed_on, r.s.gstr3b_filed_on, r.docs.length, r.pay / 100, r.held / 100]));
}
