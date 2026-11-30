const app = document.querySelector("#app");
const account = document.querySelector("#account");
const dialog = document.querySelector("#dialog");
const notice = document.querySelector("#notice");
const state = { user: null, groups: [], group: null, tab: "expenses", undo: null };
let loadVersion = 0;
let noticeTimer;

const esc = value => String(value).replace(/[&<>"']/g, c => ({
  "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
})[c]);
const money = cents => new Intl.NumberFormat(undefined, {
  style: "currency", currency: state.group.currency
}).format(cents / 100);
const person = id => state.group.members.find(m => m.id === id);
const myMember = () => state.group.members.find(m => m.user_id === state.user.id);
const dateText = iso => new Date(iso + "T12:00:00").toLocaleDateString(undefined, {
  month: "short", day: "numeric", year: "numeric"
});
const today = () => {
  const now = new Date();
  return [now.getFullYear(), String(now.getMonth() + 1).padStart(2, "0"), String(now.getDate()).padStart(2, "0")].join("-");
};
function toCents(value) {
  if (!/^\d+(\.\d{1,2})?$/.test(value)) throw new Error("Enter a positive amount with up to two decimal places.");
  const [units, fraction = ""] = value.split(".");
  const cents = Number(units) * 100 + Number(fraction.padEnd(2, "0"));
  if (cents < 1 || cents > 999999999) throw new Error("Enter an amount between 0.01 and 9,999,999.99.");
  return cents;
}
const priceInput = (name, value = "", extra = "") =>
  `<input type="number" inputmode="decimal" min="0.01" max="9999999.99" step="0.01" name="${name}" value="${value}" ${extra}>`;
const field = (label, input) => `<label class="field">${label}${input}</label>`;
const button = (label, action, cls = "secondary") =>
  `<button type="button" class="${cls}" data-act="${action}">${label}</button>`;
const errorBox = '<p class="error" role="alert"></p>';
const groupUrl = () => "/groups/" + state.group.id;

function notify(message) {
  notice.textContent = message;
  clearTimeout(noticeTimer);
  noticeTimer = setTimeout(() => { notice.textContent = ""; }, 3500);
}

async function api(path, method = "GET", data, requestKey) {
  const headers = {};
  if (requestKey) headers["Idempotency-Key"] = requestKey;
  const token = sessionStorage.getItem("expense-token");
  if (token) headers.Authorization = "Bearer " + token;
  let body;
  if (data instanceof URLSearchParams) body = data;
  else if (data !== undefined) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(data);
  }
  const response = await fetch(path, { method, headers, body });
  if (!response.ok) {
    const payload = await response.json().catch(() => ({}));
    if (response.status === 401 && token && path !== "/auth/login") {
      signOut();
      notify("Your session expired. Sign in again.");
    }
    const detail = payload.detail;
    throw new Error(Array.isArray(detail) ? detail.map(e => e.loc.slice(1).join(" ") + " " + e.msg).join(". ")
      : detail || "Something went wrong. Please try again.");
  }
  return response.status === 204 ? null : response.json();
}

function bindForm(form, submit) {
  form.onsubmit = async event => {
    event.preventDefault();
    const save = form.querySelector('[type="submit"]');
    if (save.disabled) return;
    save.disabled = true;
    const error = form.querySelector(".error");
    error.textContent = "";
    try { await submit(new FormData(form)); }
    catch (err) { error.textContent = err.message; }
    finally { save.disabled = false; }
  };
}

function modal(title, fields, submitLabel, submit, actions = "") {
  dialog.innerHTML = `<div class="dialog-head"><h2 id="dialog-title">${title}</h2>
    ${button("×", "close", "close")}</div><form>${fields}${errorBox}
    <div class="actions end">${actions}<button class="btn" type="submit">${submitLabel}</button></div></form>`;
  dialog.querySelector(".close").setAttribute("aria-label", "Close dialog");
  if (!dialog.open) dialog.showModal();
  bindForm(dialog.querySelector("form"), submit);
}
function signOut() {
  loadVersion++;
  sessionStorage.removeItem("expense-token");
  state.user = state.group = null;
  state.groups = [];
  state.undo = null;
  state.tab = "expenses";
  if (dialog.open) dialog.close();
  authPage(false);
}
function authPage(register) {
  account.innerHTML = "";
  app.innerHTML = `<div class="account-page"><section class="pitch"><h1>Split the bill.<br>Keep track together.</h1>
    <p class="intro">Use Evenly to track what everyone paid and who owes whom, from one dinner to a whole trip.</p>
    <div class="receipt-wrap"><div class="receipt"><strong>DINNER FOR THREE</strong>
    <div class="between"><span>Shared bill</span><span>$72.30</span></div>
    <div class="between total"><span>Each person pays</span><b>$24.10</b></div></div></div></section>
    <section class="panel">${sessionStorage.getItem("expense-invite") ? "<p>Sign in or create an account to accept your guest invitation.</p>" : ""}<h2 class="form-head">${register ? "Create your account" : "Sign in to your groups"}</h2>
    <form>${register ? field("Display name", '<input name="name" autocomplete="nickname" maxlength="120" required>') : ""}
    ${field("Email", '<input name="email" type="email" autocomplete="email" required>')}
    ${field("Password", `<input name="password" type="password" autocomplete="${register ? "new-password" : "current-password"}" ${register ? 'minlength="8" maxlength="256" placeholder="At least 8 characters"' : ""} required>`)}
    ${errorBox}<button class="btn" type="submit">${register ? "Create account" : "Sign in"}</button></form>
    ${register ? "" : '<p class="form-foot">' + button("Forgot password?", "forgot", "link") + '</p>'}
    <p class="form-foot">${register ? "Already have an account?" : "New here?"}
    ${button(register ? "Sign in" : "Create an account", register ? "signin" : "register", "link")}</p></section></div>`;
  bindForm(app.querySelector("form"), async values => {
    const email = values.get("email").trim(), password = values.get("password");
    if (register) await api("/auth/register", "POST", { name: values.get("name"), email, password });
    const token = await api("/auth/login", "POST", new URLSearchParams({ username: email, password }));
    sessionStorage.setItem("expense-token", token.access_token);
    await boot();
  });
}

async function boot() {
  if (sessionStorage.getItem("expense-reset")) return resetPage();
  if (!sessionStorage.getItem("expense-token")) return authPage(false);
  try {
    state.user = await api("/me");
    if (sessionStorage.getItem("expense-invite")) return await invitePage();
    await loadGroups();
  } catch (err) { showLoadError(err); }
}
function showLoadError(err) {
  if (!sessionStorage.getItem("expense-token")) return;
  app.innerHTML = `<section class="panel stack"><h2>Couldn’t load your ledger</h2><p>${esc(err.message)}</p>
    <div>${button("Try again", "retry")}</div></section>`;
}
async function loadGroups(preferred = state.group?.id) {
  const version = ++loadVersion;
  const groups = await api("/groups?include_archived=true");
  if (version !== loadVersion) return;
  state.groups = groups;
  const selected = groups.find(g => g.id === preferred) || groups.find(g => !g.archived);
  if (selected) return selectGroup(selected.id);
  state.group = null;
  dashboard();
}
async function selectGroup(id) {
  const version = ++loadVersion;
  const group = await api("/groups/" + id);
  if (version !== loadVersion) return;
  state.group = group;
  if (state.tab === "deleted_expenses" && !group.deleted_expenses.length) state.tab = "expenses";
  dashboard();
}
function dashboard() {
  account.innerHTML = `<span>${esc(state.user.name)}</span>${button("Sign out", "signout", "link")}`;
  const g = state.group;
  const archived = state.groups.filter(group => group.archived);
  const archiveLink = archived.length ? button(`Archived trips (${archived.length})`, "archive-list", "link") : "";
  if (!g) {
    app.innerHTML = `<section class="panel empty-group"><h1>Your groups</h1><p>${archived.length ? "All your trips are archived." : "Create a group for a trip, a household, or a shared meal."}</p><div class="actions">${button("Create a group", "new-group", "btn")}${archiveLink}</div></section>`;
    return;
  }
  const activeMembers = g.members.filter(m => m.active);
  const formerWithBalances = g.members.filter(m => !m.active && m.balance_cents !== 0);
  const net = myMember().balance_cents;
  const options = state.groups.filter(x => !x.archived || x.id === g.id).map(x => `<option value="${x.id}" ${x.id === g.id ? "selected" : ""}>${esc(x.name)}</option>`).join("");
  app.innerHTML = `<div class="between"><label class="actions">Group <select id="groups" class="group-picker">${options}</select></label>
    <div class="actions">${archiveLink}${button("New group", "new-group", "link")}
      ${g.owner_id === state.user.id ? button(g.archived ? "Reopen trip" : "Archive trip", "archive-trip", "link") : ""}
      ${g.owner_id === state.user.id ? button("Delete trip", "remove-trip", "link") : ""}</div></div>
    ${g.archived ? '<p class="eyebrow">Archived trip</p>' : ""}
    <div class="titlebar"><h1>${esc(g.name)}</h1>${button("＋ Add expense", "new-expense", "btn")}</div>
    <section class="summary" aria-label="Group totals">
    ${stat("Group spending", money(g.expenses.reduce((sum,e) => sum + e.amount_cents, 0)))}
    <button class="stat balance-stat" type="button" data-act="balance" data-id="${myMember().id}">
      <small>${net > 0 ? "You’re owed" : net < 0 ? "You owe" : "Your balance"}</small><b>${money(Math.abs(net))}</b></button>
    ${stat("People", String(activeMembers.length))}</section>
    <div class="grid"><section class="panel"><h2>Group ledger</h2><div class="tabs">
    ${tab("expenses", "Expenses", g.expenses.length)}${tab("payments", "Payments", g.payments.length)}
    ${g.deleted_expenses.length ? tab("deleted_expenses", "Deleted", g.deleted_expenses.length) : ""}</div>
    ${undoBanner(g)}
    ${entries()}</section><aside class="stack"><section class="panel settle"><h2>Settle up</h2>${settlements()}</section>
    <section class="panel"><div class="between"><h2>Balances</h2>${g.owner_id === state.user.id ? button("Add person", "member", "link") : ""}</div>
    ${activeMembers.map(memberRow).join("")}
    ${formerWithBalances.map(memberRow).join("")}</section></aside></div>`;
  document.querySelector("#groups").onchange = e => {
    state.tab = "expenses";
    selectGroup(Number(e.target.value)).catch(showLoadError);
  };
}
const stat = (label, value) => `<div class="stat"><small>${label}</small><b>${value}</b></div>`;
const tab = (key, label, count) => `<button type="button" data-act="tab-${key}" aria-pressed="${state.tab === key}">${label} (${count})</button>`;
const empty = message => `<p class="empty">${message}</p>`;
function memberRow(m) {
  const invite = m.active && !m.user_id && state.group.owner_id === state.user.id
    ? `<button type="button" class="link" data-act="invite" data-id="${m.id}">Invite</button>` : "";
  const remove = m.active && state.group.owner_id === state.user.id && m.user_id !== state.user.id
    ? `<button type="button" class="link" data-act="remove-member" data-id="${m.id}" aria-label="Remove ${esc(m.name)}">Remove</button>` : "";
  const v = m.balance_cents;
  return `<div class="row"><span class="avatar" aria-hidden="true">${esc(m.name.charAt(0).toUpperCase())}</span>
    <div class="grow"><strong>${esc(m.name)}</strong><small>${!m.active ? "Former member" : m.user_id === state.user.id ? "You" : m.user_id ? "Member" : "Guest"}</small><div class="actions">${invite}${remove}</div></div>
    <button type="button" data-act="balance" data-id="${m.id}" aria-label="Balance breakdown for ${esc(m.name)}" class="link value ${v > 0 ? "positive" : v < 0 ? "negative" : ""}">${v > 0 ? "Gets " : v < 0 ? "Owes " : ""}${v ? money(Math.abs(v)) : "Settled"}</button></div>`;
}
function entries() {
  if (state.tab === "deleted_expenses") {
    return state.group.deleted_expenses.map(e => `<div class="row"><div class="grow"><strong>${esc(e.description)}</strong>
      <small>${dateText(e.date)} · ${money(e.amount_cents)}</small></div>
      <button type="button" class="secondary" data-act="restore-expense" data-id="${e.id}">Restore</button></div>`).join("");
  }
  const expenses = state.tab === "expenses";
  const rows = [...state.group[state.tab]].sort((a,b) => b.date.localeCompare(a.date) || b.id - a.id);
  if (!rows.length) return empty(expenses ? "Add the first expense to start your ledger." : "Recorded repayments will appear here.");
  return rows.map(e => {
    const label = expenses ? e.description : person(e.sender_id).name + " paid " + person(e.recipient_id).name;
    const info = expenses ? person(e.payer_id).name + " paid · " : "";
    return `<button class="row row-btn" type="button" data-act="${expenses ? "edit-expense" : "view-payment"}" data-id="${e.id}">
      <span class="grow"><strong>${esc(label)}</strong><small>${esc(info)}${dateText(e.date)}</small></span><b class="value">${money(e.amount_cents)}</b></button>`;
  }).join("");
}
function settlements() {
  if (!state.group.suggestions.length) return empty("Everyone is settled up.");
  return state.group.suggestions.map((s,i) => `<div class="row"><div class="grow"><strong>${esc(person(s.sender_id).name)} owes ${esc(person(s.recipient_id).name)}</strong>
    <small>${money(s.amount_cents)}</small></div><button type="button" class="secondary" data-act="pay" data-id="${i}">Record</button></div>`).join("");
}
async function saved(message, groupId = state.group?.id) {
  dialog.close();
  notify(message);
  try { await loadGroups(groupId); } catch (err) { showLoadError(err); }
}
function groupForm() {
  const currencies = ["USD","EUR","GBP","CAD","AUD"].map(c => `<option>${c}</option>`).join("");
  modal("Create a group", field("Group name", '<input name="name" placeholder="Weekend in Portland" maxlength="120" required>') +
    field("Group currency", `<select name="currency">${currencies}</select>`), "Create group", async data => {
      const g = await api("/groups", "POST", Object.fromEntries(data));
      state.tab = "expenses";
      await saved("Group created", g.id);
    });
}
function memberForm() {
  modal("Add a person", field("Add as", '<select name="kind"><option value="guest">Guest · tracked by this group</option><option value="account">Account · can open this group</option></select>') +
    '<div id="member-field"></div>', "Add person", async data => {
      const guest = data.get("kind") === "guest";
      await api(groupUrl() + "/members", "POST", { [guest ? "name" : "email"]: data.get("identity") });
      await saved("Person added");
    });
  const kind = dialog.querySelector('[name="kind"]');
  function renderField() {
    const guest = kind.value === "guest";
    dialog.querySelector("#member-field").innerHTML = field(guest ? "Guest name" : "Registered email",
      `<input name="identity" type="${guest ? "text" : "email"}" maxlength="${guest ? 120 : 255}" required>`);
  }
  kind.onchange = renderField;
  renderField();
}

function expenseForm(expense) {
  const requestKey = crypto.randomUUID();
  const members = state.group.members;
  const payer = expense?.payer_id ?? myMember().id;
  const options = members.filter(m => m.active || m.id === payer).map(m => `<option value="${m.id}" ${m.id === payer ? "selected" : ""}>${esc(m.name)}</option>`).join("");
  const splitRows = members.filter(m => m.active || expense?.shares.some(s => s.member_id === m.id)).map(m => {
    const share = expense?.shares.find(s => s.member_id === m.id);
    return `<div class="split-line"><label><input type="checkbox" name="participant" value="${m.id}" ${!expense || share ? "checked" : ""}> ${esc(m.name)}</label>
      ${priceInput("share-" + m.id, share ? (share.cents / 100).toFixed(2) : "", `class="amount" aria-label="Share for ${esc(m.name)}"`)}</div>`;
  }).join("");
  const fields = field("Description", `<input name="description" maxlength="120" value="${esc(expense?.description ?? "")}" placeholder="Dinner at the market" required>`) +
    `<div class="pair">${field("Amount (" + state.group.currency + ")", priceInput("amount", expense ? (expense.amount_cents/100).toFixed(2) : "", "required"))}
    ${field("Date", `<input type="date" name="date" value="${expense?.date ?? today()}" required>`)}</div>` +
    field("Paid by", `<select name="payer">${options}</select>`) +
    field("Split", `<select name="mode"><option value="equal">Equally</option><option value="exact" ${expense?.split_mode === "exact" ? "selected" : ""}>Exact amounts</option></select>`) +
    `<fieldset><legend>Split between</legend>${splitRows}</fieldset>`;
  modal(expense ? "Edit expense" : "Add expense", fields, expense ? "Save changes" : "Add expense", async data => {
    const exact = data.get("mode") === "exact";
    const shares = data.getAll("participant").map(id => ({
      member_id: Number(id), ...(exact ? { cents: toCents(data.get("share-" + id)) } : {})
    }));
    if (!shares.length) throw new Error("Choose at least one participant.");
    const amount = toCents(data.get("amount"));
    if (exact && shares.reduce((sum,s) => sum + s.cents, 0) !== amount) throw new Error("Custom shares must add up to the total.");
    await api(groupUrl() + "/expenses" + (expense ? "/" + expense.id : ""), expense ? "PUT" : "POST", {
      description: data.get("description"), date: data.get("date"), amount_cents: amount, payer_id: Number(data.get("payer")), shares
    }, expense ? undefined : requestKey);
    state.tab = "expenses";
    await saved(expense ? "Expense updated" : "Expense added");
  }, expense ? `<button class="danger" type="button" data-act="remove-expense" data-id="${expense.id}">Delete</button>` : "");
  function splitInputs() {
    const exact = dialog.querySelector('[name="mode"]').value === "exact";
    dialog.querySelectorAll(".split-line").forEach(row => {
      const amount = row.querySelector(".amount");
      amount.hidden = !exact;
      amount.disabled = !exact || !row.querySelector("[type=checkbox]").checked;
      amount.required = !amount.disabled;
    });
  }
  dialog.querySelector("form").onchange = splitInputs;
  splitInputs();
}
function paymentForm(index) {
  const requestKey = crypto.randomUUID();
  const s = state.group.suggestions[index];
  modal("Record a payment", `<p>Record how much ${esc(person(s.sender_id).name)} has paid ${esc(person(s.recipient_id).name)}.</p>` +
    field("Amount (" + state.group.currency + ")", priceInput("amount", (s.amount_cents / 100).toFixed(2), "required")), "Record payment", async data => {
      const cents = toCents(data.get("amount"));
      if (cents > s.amount_cents) throw new Error("Amount exceeds this suggested payment.");
      await api(groupUrl() + "/payments", "POST", { ...s, amount_cents: cents }, requestKey);
      state.tab = "payments";
      await saved("Payment recorded");
    });
}
function viewPayment(id) {
  const p = state.group.payments.find(p => p.id === id);
  modal("Payment details", `<p>${esc(person(p.sender_id).name)} paid ${esc(person(p.recipient_id).name)} <strong>${money(p.amount_cents)}</strong> on ${dateText(p.date)}.</p>`,
    "Done", () => dialog.close(), `<button class="danger" type="button" data-act="remove-payment" data-id="${id}">Delete</button>`);
}
function archivedTrips() {
  const rows = state.groups.filter(g => g.archived).map(g => `<button type="button" class="row row-btn" data-act="open-archived" data-id="${g.id}">${esc(g.name)}</button>`).join("");
  modal("Archived trips", rows, "Done", () => dialog.close());
}

function archiveTrip() {
  const group = state.group;
  const verb = group.archived ? "Reopen" : "Archive";
  const destination = group.archived ? "active trips" : "Archived trips";
  modal(verb + " trip?", `<p>Move <strong>${esc(group.name)}</strong> to ${destination} for everyone? Members can still view the ledger and settle balances.</p>`,
    verb + " trip", async () => {
      await api("/groups/" + group.id + "/archive", "PUT", {archived: !group.archived});
      state.tab = "expenses";
      await saved(group.archived ? "Trip reopened" : "Trip archived", group.archived ? group.id : null);
    }, button("Cancel", "close"));
}

function balanceDetails(id) {
  const member = person(id);
  const b = member.breakdown_cents;
  const lines = [
    ["Bills paid", b.bills_paid],
    ["Share of bills", -b.shares_owed],
    ["Repayments sent", b.payments_sent],
    ["Repayments received", -b.payments_received],
  ];
  const breakdown = lines.map(([label, amount]) => `<div class="between"><span>${label}</span>
    <strong>${amount < 0 ? "−" : amount > 0 ? "+" : ""}${money(Math.abs(amount))}</strong></div>`).join("");
  const net = member.balance_cents;
  modal(esc(member.name) + "’s balance", `<div class="stack">${breakdown}
    <div class="between balance-result"><strong>${net > 0 ? "Is owed" : net < 0 ? "Owes" : "Settled"}</strong>
    <strong>${money(Math.abs(net))}</strong></div></div>`, "Done", () => dialog.close());
}

function undoBanner(group) {
  if (state.undo?.groupId !== group.id) return "";
  const bill = group.deleted_expenses.find(e => e.id === state.undo.id);
  if (!bill) return "";
  return `<div class="between undo-banner"><span>${esc(bill.description)} deleted.</span>
    <button type="button" class="link" data-act="restore-expense" data-id="${bill.id}">Undo</button></div>`;
}

async function restoreExpense(id) {
  const groupId = state.group.id;
  try {
    await api("/groups/" + groupId + "/expenses/" + id + "/restore", "PUT");
    if (state.group?.id !== groupId) return;
    state.undo = null;
    state.tab = "expenses";
    await selectGroup(groupId);
    notify("Expense restored");
  } catch (err) { notify(err.message); }
}

function removeTrip() {
  const group = state.group;
  modal("Delete trip?", `<p>Permanently delete <strong>${esc(group.name)}</strong> for everyone? This removes its expenses, payments, balances, and invitations.</p>`,
    "Delete trip", async () => {
      await api("/groups/" + group.id, "DELETE");
      state.tab = "expenses";
      await saved("Trip deleted", null);
    }, button("Cancel", "close"));
}

function removeMember(id) {
  const member = person(id);
  modal("Remove from trip?", `<p>Remove <strong>${esc(member.name)}</strong> from ${esc(state.group.name)}?
    Their past expenses and outstanding balance stay in the ledger. Their trip access and invitations end immediately.</p>`,
    "Remove person", async () => {
      await api(groupUrl() + "/members/" + id, "DELETE");
      await saved("Person removed");
    }, button("Cancel", "close"));
}

function confirmRemoval(type, id) {
  const isExpense = type === "expense";
  const record = state.group[isExpense ? "expenses" : "payments"].find(e => e.id === id);
  const label = isExpense ? record.description : person(record.sender_id).name + " paid " + person(record.recipient_id).name;
  modal("Delete " + type + "?", `<p>Delete <strong>${esc(label)}</strong> (${money(record.amount_cents)}) from ${esc(state.group.name)}? Everyone’s balance will be recalculated.</p>`,
    "Delete " + type, async () => {
      await api(groupUrl() + "/" + type + "s/" + id, "DELETE");
      if (isExpense) state.undo = {groupId: state.group.id, id};
      await saved(isExpense ? "Expense deleted" : "Payment deleted");
    }, button("Cancel", "close"));
}
const actions = {
  "balance": balanceDetails, "restore-expense": restoreExpense,
  "tab-deleted_expenses": () => { state.tab = "deleted_expenses"; dashboard(); },
  "archive-list": archivedTrips, "archive-trip": archiveTrip,
  "open-archived": id => { dialog.close(); state.tab = "expenses"; selectGroup(id).catch(showLoadError); },
  "remove-trip": removeTrip, "remove-member": removeMember,
  "forgot": forgotForm, "invite": inviteForm, "cancel-link": cancelLink,
  "signin": () => authPage(false), "register": () => authPage(true), "retry": boot, "signout": signOut,
  "close": () => dialog.close(), "new-group": groupForm, "member": memberForm,
  "new-expense": () => expenseForm(null), "edit-expense": id => expenseForm(state.group.expenses.find(e => e.id === id)),
  "pay": paymentForm, "view-payment": viewPayment, "remove-payment": id => confirmRemoval("payment", id),
  "remove-expense": id => confirmRemoval("expense", id), "tab-expenses": () => { state.tab = "expenses"; dashboard(); },
  "tab-payments": () => { state.tab = "payments"; dashboard(); }
};
document.addEventListener("click", event => {
  const target = event.target.closest("button[data-act]");
  if (target) actions[target.dataset.act]?.(Number(target.dataset.id));
});
function forgotForm() {
  modal("Reset your password", field("Account email", '<input name="email" type="email" autocomplete="email" required>'),
    "Request reset link", async data => {
      const result = await api("/auth/password-reset/request", "POST", {email: data.get("email").trim()});
      const message = result.delivery === "local"
        ? "For a registered address, the local app saves the reset message in backend/.local/mail on this Mac."
        : "If your email is registered, a reset link will arrive in your inbox.";
      modal("Reset link requested", `<p>${message}</p>`, "Done", () => dialog.close());
    });
}

function resetPage() {
  account.innerHTML = "";
  app.innerHTML = `<section class="panel empty-group"><h2 class="form-head">Choose a new password</h2>
    <form>${field("New password", '<input type="password" name="password" minlength="8" maxlength="256" autocomplete="new-password" required>')}
    ${errorBox}<button type="submit" class="btn">Save password</button></form>
    <p class="form-foot">${button("Back to sign in", "cancel-link", "link")}</p></section>`;
  bindForm(app.querySelector("form"), async data => {
    await api("/auth/password-reset/confirm", "POST", {token: sessionStorage.getItem("expense-reset"), password: data.get("password")});
    sessionStorage.removeItem("expense-reset");
    signOut();
    notify("Password updated. Sign in with your new password.");
  });
}

function inviteForm(id) {
  const url = groupUrl() + "/members/" + id + "/invite";
  modal("Invite " + esc(person(id).name), "<p>Send this link privately to your guest. Whoever accepts it can access the group and take over this guest’s balance. Links expire after seven days. Creating a new link replaces the previous one.</p>",
    "Create link", async () => {
      const {token} = await api(url, "POST");
      const link = new URL("/", location.origin);
      link.hash = new URLSearchParams({invite: token});
      modal("Share guest invitation", field("Invitation link", `<input name="link" readonly value="${esc(link.href)}">`) +
        "<p>Select and copy the link to send it to your guest.</p>", "Done", () => dialog.close());
      dialog.querySelector('[name="link"]').select();
    }, button("Revoke existing link", "revoke-invite", "quiet"));
  dialog.querySelector('[data-act="revoke-invite"]').onclick = async event => {
    event.currentTarget.disabled = true;
    try {
      await api(url, "DELETE");
      dialog.close();
      notify("Invitation revoked");
    } catch (err) {
      dialog.querySelector(".error").textContent = err.message;
      dialog.querySelector('[data-act="revoke-invite"]').disabled = false;
    }
  };
}

async function invitePage() {
  const token = sessionStorage.getItem("expense-invite");
  account.innerHTML = `<span>${esc(state.user.email)}</span>${button("Switch account", "signout", "link")}`;
  let preview;
  try {
    preview = await api("/invitations/preview", "POST", {token});
  } catch (err) {
    if (!state.user) return;
    app.innerHTML = `<section class="panel empty-group"><h2>Guest invitation</h2><p>${esc(err.message)}</p>
      ${button("Back to groups", "cancel-link")}</section>`;
    return;
  }
  app.innerHTML = `<section class="panel empty-group"><h2>Join ${esc(preview.group)}</h2>
    <p>Accept as ${esc(state.user.email)} to take over ${esc(preview.guest)}’s existing expenses and balance.</p>
    <form>${errorBox}<div class="actions"><button type="submit" class="btn">Accept invitation</button>
    ${button("Decline", "cancel-link")}</div></form></section>`;
  bindForm(app.querySelector("form"), async () => {
    const result = await api("/invitations/accept", "POST", {token});
    sessionStorage.removeItem("expense-invite");
    try { await loadGroups(result.group_id); } catch (err) { showLoadError(err); }
  });
}

function cancelLink() {
  sessionStorage.removeItem("expense-invite");
  sessionStorage.removeItem("expense-reset");
  boot();
}

function openAccountLink() {
  const incoming = new URLSearchParams(location.hash.slice(1));
  for (const kind of ["invite", "reset"]) {
    if (incoming.has(kind)) {
      sessionStorage.removeItem("expense-" + (kind === "invite" ? "reset" : "invite"));
      sessionStorage.setItem("expense-" + kind, incoming.get(kind));
      history.replaceState(null, "", location.pathname + location.search);
      if (dialog.open) dialog.close();
      loadVersion++;
      break;
    }
  }
  boot();
}
window.addEventListener("hashchange", openAccountLink);
openAccountLink();
