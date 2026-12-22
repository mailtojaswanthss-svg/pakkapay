// The app shell: loads a batch, switches pages, and holds the controls every page shares.
import { $, api, ask, batchName, el, labelBooks } from "./lib.js";
import { activity } from "./activity.js";
import { closeDoor, openDoor } from "./door.js";
import { overview, periodText } from "./overview.js";
import { payments, step } from "./payments.js";
import { suppliers } from "./suppliers.js";

const PAGES = { overview, payments, suppliers, activity };
const state = {
  me: null, // { name, role } of the signed-in person
  get canDecide() { return this.me?.role === "approver"; },
  batch: null,
  queue: null,
  payouts: new Map(),
  context: null, // supplier names and filings; null when the source files are missing
  chain: null,
  suppliers: new Map(),
  supplier(d) {
    return this.suppliers.get(d.vendor_id) ?? { name: `Supplier ${d.vendor_id}`, gstin: d.supplier_gstin };
  },
  reload: load,
};
let loads = 0; // ignore answers to an older request

async function load() {
  const mine = ++loads;
  const b = state.batch;
  const [queue, payouts, chain, context] = await Promise.all([
    api(`/batches/${b}/queue`), api(`/batches/${b}/payouts`), api("/audit/verify"),
    api(`/batches/${b}/context`).catch(() => null),
  ]);
  if (mine !== loads) return;
  Object.assign(state, { queue, chain, context });
  state.payouts = new Map(payouts.map((p) => [p.invoice_id, p]));
  state.suppliers = new Map((context?.suppliers ?? []).map((s) => [s.vendor_id, s]));
  labelBooks(context?.own_books);
  const kill = queue.kill_switch;
  $("buyer").textContent = context?.buyer ?? "PakkaPay";
  $("period").textContent = context ? periodText(context) : `Batch ${batchName(b)}`;
  $("nav-waiting").textContent = queue.pending || "";
  $("stopped").hidden = !kill && chain.ok;
  $("stopped").textContent = !chain.ok ? "The audit log has been changed. Do not approve anything until you know why."
    : kill ? `${kill.set_by} stopped this batch: ${kill.reason}. Nothing more can be approved or paid.` : "";
  $("stop").disabled = Boolean(kill);
  $("stop").hidden = !state.canDecide;
}

function render() {
  const [path, query = ""] = location.hash.replace(/^#\/?/, "").split("?");
  const [name, id] = path.split("/");
  const page = PAGES[name] ? name : "overview";
  for (const a of $("nav").children) {
    if (a.hash === `#/${page}`) a.setAttribute("aria-current", "page");
    else a.removeAttribute("aria-current");
  }
  document.title = `${page[0].toUpperCase()}${page.slice(1)}, PakkaPay`;
  if (!state.queue) return;
  $("main").className = page;
  const parts = PAGES[page](state, id && decodeURIComponent(id), new URLSearchParams(query));
  $("main").replaceChildren(...parts.filter(Boolean)); // a missing part would show as the word "false"
}

async function start() {
  try {
    if (!state.me) enterAs(await api("/auth/me"));
    const batches = await api("/batches");
    if (!batches.length) {
      $("main").replaceChildren(el("section", { className: "sheet" }, el("h1", { textContent: "No batch to review yet" }),
        el("p", {}, "Decide one first, then press Refresh: ", el("code", { textContent: "uv run invoiceguard run --batch 1 --arm strong_rules_llm_verified" }))));
      return;
    }
    if (!batches.includes(state.batch)) state.batch = batches[0];
    $("batch").replaceChildren(...batches.map((b) => el("option", { value: b, textContent: batchName(b), selected: b === state.batch })));
    await load();
    render();
  } catch (error) {
    if (error.status === 401) return; // the sign-in page is open
    $("main").replaceChildren(el("p", { className: "message", textContent: error.message, attrs: { role: "alert" } }));
  }
}

function enterAs(person) {
  state.me = person;
  $("who").textContent = person.role === "approver" ? person.name : `${person.name}, view only`;
  closeDoor();
}

addEventListener("signed-out", () => {
  if (document.body.className === "signed-out" && !$("door").hidden) return;
  state.me = state.queue = null;
  $("stop").hidden = true; // shown again once a batch is loaded, so a click always works
  $("main").replaceChildren();
  if ($("ask").open) $("ask").close();
  openDoor((person) => { enterAs(person); start(); });
});
$("leave").onclick = async () => {
  try {
    await api("/auth/sign-out", {});
    await api("/auth/me"); // answers 401, which opens the sign-in page
  } catch (error) {
    if (error.status !== 401) $("main").prepend(el("p", { className: "message", textContent: error.message, attrs: { role: "alert" } }));
  }
};
$("refresh").onclick = start;
$("batch").onchange = () => { state.batch = Number($("batch").value); start(); };
$("stop").onclick = async () => {
  if (!state.queue) return;
  const batch = state.batch;
  const reason = await ask(`Stop batch ${batch}?`, "No more approvals or payments in this batch. This cannot be undone here.", "Stop payments");
  if (!reason) return;
  try {
    await api(`/batches/${batch}/kill`, { reason });
    await start();
  } catch (error) {
    $("stopped").hidden = false;
    $("stopped").textContent = `The batch was not stopped. ${error.message}`;
  }
};
addEventListener("hashchange", () => { render(); scrollTo(0, 0); $("main").focus({ preventScroll: true }); });
addEventListener("keydown", (e) => {
  if (!$("voucher") || $("ask").open || e.ctrlKey || e.metaKey || e.altKey || e.target.closest("input, textarea, select")) return;
  if (e.key === "j") step(1);
  if (e.key === "k") step(-1);
  if (e.key === "/") { e.preventDefault(); $("search").focus(); }
});
start();
