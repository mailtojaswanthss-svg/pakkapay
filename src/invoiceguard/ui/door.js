// The sign-in page. In the public demo a visitor picks a made-up person; there is no password.
import { $, api, el, labelBooks } from "./lib.js";

const ABOUT = {
  approver: "Can approve, reject and stop payments",
  viewer: "Can look at everything but decide nothing",
};

export async function openDoor(enter) {
  document.body.className = "signed-out";
  $("door").hidden = false;
  const { demo_people: people, own_books: own } = await api("/auth/people");
  labelBooks(own);
  $("entry").replaceChildren(...(people.length ? demo(people, enter) : passwordForm(enter)));
  $("entry").querySelector("button, input").focus();
}

export function closeDoor() {
  $("door").hidden = true;
  document.body.className = "";
}

const problem = () => el("p", { className: "message", hidden: true, attrs: { role: "alert" } });

async function tryTo(send, box, enter) {
  box.hidden = true;
  try {
    enter(await send());
  } catch (error) {
    box.textContent = error.message;
    box.hidden = false;
  }
}

function demo(people, enter) {
  const box = problem();
  return [
    el("h2", { textContent: "Try it as" }),
    el("ul", { className: "people-list" }, people.map((p) => el("li", {},
      el("button", { type: "button", onclick: () => tryTo(() => api("/auth/demo", { name: p.name }), box, enter) },
        el("b", { textContent: p.name }), el("span", { textContent: ABOUT[p.role] ?? p.role }))))),
    box,
    el("p", { className: "note", textContent: "You get your own copy, so click anything. Payments above ₹5 lakh need two people: approve as one, sign out, then approve as the other." }),
  ];
}

function passwordForm(enter) {
  const box = problem();
  const name = el("input", { id: "name", required: true, maxLength: 80, autocomplete: "username" });
  const password = el("input", { id: "password", type: "password", required: true, maxLength: 200, autocomplete: "current-password" });
  const form = el("form", {},
    el("label", {}, "Name", name), el("label", {}, "Password", password), box,
    el("button", { className: "primary", textContent: "Sign in" }),
    el("p", { className: "note" }, "No account? Make one with ", el("code", { textContent: 'uv run invoiceguard add-user --name "Your name"' })));
  form.onsubmit = async (event) => {
    event.preventDefault();
    await tryTo(() => api("/auth/sign-in", { name: name.value, password: password.value }), box, enter);
    password.value = "";
  };
  return [el("h2", { textContent: "Sign in" }), form];
}
