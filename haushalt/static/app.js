// The page draws what the server sends; it computes no date, colour or label.

const byId = (id) => document.getElementById(id);
const form = byId("form");
const field = (name) => form.elements.namedItem(name);

const UNITS = { days: "Tage", weeks: "Wochen", months: "Monate", years: "Jahre" };
const LEAD_DEFAULTS = { maintenance: 7, inspection: 28, cancellation: 42 };
const FIELD_OF = { every: "every", notice: "notice", renewal: "renewal" };

let wall = null;
let open = null; // {id, ref, snapshot, dirty} of the entry in the panel; id is null for a new one
let requested = 0;
let drawn = 0;
let previewed = 0;
let busy = false;

class Failed extends Error {
  constructor(status, answer) {
    super(answer.message);
    this.status = status;
    this.field = answer.field;
  }
}

async function call(method, path, body) {
  const options = { method, headers: {} };
  if (method !== "GET") {
    options.headers = { "Content-Type": "application/json", "X-Haushalt": "1" };
    options.body = body === undefined ? undefined : JSON.stringify(body);
  }
  let response;
  let answer;
  try {
    response = await fetch(path, options);
    answer = await response.json();
  } catch {
    throw new Failed(0, { message: "Keine Verbindung zum Programm. Läuft es noch?" });
  }
  if (!response.ok) {
    throw new Failed(response.status, answer);
  }
  return answer;
}

function element(tag, className, text) {
  const made = document.createElement(tag);
  if (className) {
    made.className = className;
  }
  if (text !== undefined) {
    made.textContent = text;
  }
  return made;
}

function showProblems(texts) {
  byId("problems").replaceChildren(...texts.map((text) => element("p", "", text)));
  byId("problems").hidden = texts.length === 0;
}

// ---- the wall ----

function chip(item) {
  const made = element("button", `chip kind-${item.kind} tone-${item.tone}`);
  made.type = "button";
  made.dataset.day = item.day;
  made.title = `${item.title}: ${item.kind_label}, ${item.due_text} ${item.label}`;
  made.append(element("span", "mark", item.day), element("span", "name", item.text));
  made.addEventListener("click", () => openEntry(item));
  return made;
}

function tile(item) {
  const made = element("button", `tile kind-${item.kind} tone-${item.tone}`);
  made.type = "button";
  made.append(element("strong", "", item.label), element("span", "", item.title));
  made.addEventListener("click", () => openEntry(item));
  return made;
}

function monthRow(month) {
  const row = element("div", "row");
  const track = element("div", "track");
  const count = month.items.length;
  row.append(
    element("span", "month", month.label),
    track,
    element("span", count >= 3 ? "count many" : "count", count || ""),
  );
  if (month.days < 31) {
    const rest = element("div", "void");
    rest.style.width = `${((31 - month.days) / 31) * 100}%`;
    track.append(rest);
  }
  if (month.today) {
    const line = element("div", "today");
    line.style.left = `${((month.today - 1) / 31) * 100}%`;
    track.append(line);
  }
  for (const item of month.items) {
    const made = chip(item);
    if (month.today && item.day === 1 && item.text !== item.title) {
      made.querySelector(".mark").textContent = "‹";
    }
    track.append(made);
  }
  return row;
}

// Each entry starts at its day; the name goes to the side with room for it, and entries that
// would overlap move to a further line.
function arrange() {
  for (const track of document.querySelectorAll(".track")) {
    const width = track.clientWidth;
    const column = width / 31;
    const lines = [];
    for (const made of track.querySelectorAll(".chip")) {
      const start = (Number(made.dataset.day) - 1) * column;
      made.classList.remove("flipped");
      made.style.maxWidth = "";
      made.style.left = "0"; // measured where nothing squeezes it
      made.querySelector(".mark").style.width = `${column}px`;
      const wanted = Math.ceil(made.getBoundingClientRect().width);
      const after = width - start;
      const before = start + column;
      const flipped = wanted > after && before > after;
      made.classList.toggle("flipped", flipped);
      const size = Math.min(wanted, flipped ? before : after);
      const left = flipped ? before - size : start;
      let line = lines.findIndex((taken) => taken.every(([a, b]) => left >= b || left + size <= a));
      if (line < 0) {
        line = lines.push([]) - 1;
      }
      lines[line].push([left, left + size + 2]);
      made.style.left = `${left}px`;
      made.style.maxWidth = `${size}px`;
      made.style.top = `${4 + line * 28}px`;
    }
    track.style.minHeight = `${8 + Math.max(lines.length, 1) * 28}px`;
  }
}

function render(next) {
  wall = next;
  showProblems(wall.problems.map((problem) => problem.text));
  byId("empty").hidden = !wall.empty;
  // With the data file missing or unreadable, an empty planner would look like lost entries.
  const lost = wall.problems.some((problem) => problem.code.startsWith("data_"));
  byId("new").hidden = wall.empty || lost;
  byId("content").hidden = wall.empty || lost;
  byId("tiles").replaceChildren(...wall.tiles.map(tile));
  byId("months").replaceChildren(...wall.months.map(monthRow));
  byId("beyond").replaceChildren(...wall.beyond.map(chip));
  byId("later").hidden = wall.beyond.length === 0;
  arrange();
}

function items() {
  return [...wall.months.flatMap((month) => month.items), ...wall.beyond];
}

async function refresh() {
  const number = ++requested;
  try {
    const next = await call("GET", "/api/wall");
    if (number > drawn) {
      drawn = number;
      render(next);
      await followOpenEntry();
    }
  } catch (error) {
    showProblems([error.message]);
  }
}

// ---- the panel ----

function fill(entry) {
  form.reset();
  field("kind").value = entry.kind;
  field("title").value = entry.title ?? "";
  field("note").value = entry.note ?? "";
  field("lead_days").value = entry.lead_days ?? LEAD_DEFAULTS[entry.kind];
  if (entry.kind === "cancellation") {
    field("contract_end").value = entry.contract_end;
    [field("notice").value, field("notice_unit").value] = entry.notice;
    field("renews").checked = entry.renewal !== null;
    [field("renewal").value, field("renewal_unit").value] = entry.renewal ?? [12, "months"];
  } else if (entry.first_due) {
    field("first_due").value = entry.first_due;
    [field("every").value, field("every_unit").value] = entry.every;
    field("mode").value = entry.mode;
  }
  showKind();
}

function showKind() {
  const cancellation = field("kind").value === "cancellation";
  byId("dated").hidden = cancellation;
  byId("contract").hidden = !cancellation;
  byId("renewal").hidden = !field("renews").checked;
  preview();
}

function showStatus(item) {
  const panel = byId("panel");
  panel.className = item ? `kind-${item.kind} tone-${item.tone}` : `kind-${field("kind").value}`;
  byId("panel-status").textContent = item
    ? `${item.kind_label} · ${item.label} · ${item.due.split("-").reverse().join(".")}`
    : "";
}

function clearError() {
  byId("form-error").textContent = "";
  for (const marked of form.querySelectorAll("[aria-invalid]")) {
    marked.removeAttribute("aria-invalid");
  }
}

function showError(error) {
  clearError();
  byId("form-error").textContent = error.message;
  const wrong = error.field && field(FIELD_OF[error.field] ?? error.field);
  if (wrong) {
    wrong.setAttribute("aria-invalid", "true");
    wrong.focus();
  }
}

function showPanel(entry, item) {
  clearError();
  fill(entry);
  byId("panel-title").textContent = item ? item.title : "Neuer Eintrag";
  showStatus(item);
  field("kind").disabled = Boolean(open.id);
  byId("tick").hidden = !item?.can.includes("tick");
  byId("cancel").hidden = !item?.can.includes("cancel");
  byId("delete").hidden = !open.id;
  byId("panel").hidden = false;
}

async function openEntry(item) {
  try {
    const entry = await call("GET", `/api/entries/${item.ref.entry}`);
    open = { id: entry.id, ref: item.ref, snapshot: JSON.stringify(entry), dirty: false };
    showPanel(entry, item);
    field("title").focus();
  } catch (error) {
    closePanel();
    await refresh();
    showProblems([error.message]);
  }
}

function newEntry() {
  open = { id: null, ref: null, snapshot: "", dirty: false };
  showPanel({ kind: "maintenance" }, null);
  field("title").focus();
}

function closePanel() {
  open = null;
  byId("panel").hidden = true;
}

// A tick on the phone moves the date; an untouched panel shows it at once.
async function followOpenEntry() {
  if (!open?.id || open.dirty || busy) {
    return;
  }
  const same = items().find(
    (item) => item.ref.entry === open.ref.entry && item.ref.key === open.ref.key,
  );
  if (same) {
    showStatus(same);
    return;
  }
  const other = items().find((item) => item.ref.entry === open.id);
  if (other) {
    await openEntry(other);
  } else {
    closePanel();
  }
}

function number(name) {
  const value = field(name).value;
  return value === "" ? null : Number(value);
}

function draft() {
  const kind = field("kind").value;
  const common = {
    kind,
    title: field("title").value,
    note: field("note").value,
    lead_days: number("lead_days"),
  };
  if (kind !== "cancellation") {
    return {
      ...common,
      first_due: field("first_due").value,
      every: [number("every"), field("every_unit").value],
      mode: field("mode").value,
    };
  }
  return {
    ...common,
    contract_end: field("contract_end").value,
    notice: [number("notice"), field("notice_unit").value],
    renewal: field("renews").checked ? [number("renewal"), field("renewal_unit").value] : null,
  };
}

async function preview() {
  const number = ++previewed;
  const output = byId("preview");
  if (field("kind").value !== "cancellation" || !field("contract_end").value) {
    output.textContent = "";
    return;
  }
  let text;
  try {
    // The title and note play no part in the dates, and a long one is judged on saving.
    text = (await call("POST", "/api/preview", { ...draft(), title: "", note: "" })).text;
  } catch (error) {
    text = error.message;
  }
  if (number === previewed) {
    output.textContent = text;
  }
}

// One write at a time, so that a double click does not add an entry twice.
async function write(action) {
  if (busy) {
    return;
  }
  busy = true;
  const buttons = form.querySelectorAll("button");
  for (const each of buttons) {
    each.disabled = true;
  }
  try {
    const next = await action();
    if (next) {
      drawn = ++requested;
      closePanel();
      render(next);
    }
  } catch (error) {
    showError(error);
    if (error.status === 404) {
      closePanel();
      showProblems([error.message]);
    }
  } finally {
    busy = false;
    for (const each of buttons) {
      each.disabled = false;
    }
  }
}

async function save() {
  // What is sent is what stood in the form at the click, whatever is opened meanwhile.
  const target = open;
  const sent = draft();
  if (!target.id) {
    return call("POST", "/api/entries", sent);
  }
  const current = await call("GET", `/api/entries/${target.id}`);
  if (JSON.stringify(current) !== target.snapshot) {
    target.snapshot = JSON.stringify(current);
    if (open === target) {
      fill(current);
      showError(new Error("Der Eintrag hat sich inzwischen geändert. Bitte noch einmal prüfen."));
    }
    return null;
  }
  return call("PUT", `/api/entries/${target.id}`, sent);
}

for (const name of ["every_unit", "notice_unit", "renewal_unit"]) {
  field(name).append(...Object.entries(UNITS).map(([value, text]) => new Option(text, value)));
}
field("every_unit").querySelector('[value="years"]').defaultSelected = true;
field("notice_unit").querySelector('[value="months"]').defaultSelected = true;
field("renewal_unit").querySelector('[value="months"]').defaultSelected = true;

form.addEventListener("input", (event) => {
  open.dirty = true;
  if (event.target === field("kind")) {
    if (Object.values(LEAD_DEFAULTS).map(String).includes(field("lead_days").value)) {
      field("lead_days").value = LEAD_DEFAULTS[field("kind").value];
    }
    showStatus(null);
  }
  showKind();
});
form.addEventListener("submit", (event) => {
  event.preventDefault();
  write(save);
});
byId("tick").addEventListener("click", () => write(() => call("POST", "/api/tick", open.ref)));
byId("cancel").addEventListener("click", () => {
  if (confirm("Als gekündigt markieren? Der Eintrag ist dann beendet.")) {
    write(() => call("POST", `/api/entries/${open.id}/cancel`));
  }
});
byId("delete").addEventListener("click", () => {
  if (confirm("Diesen Eintrag löschen?")) {
    write(() => call("DELETE", `/api/entries/${open.id}`));
  }
});
byId("close").addEventListener("click", closePanel);
byId("new").addEventListener("click", newEntry);
byId("first").addEventListener("click", newEntry);
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape") {
    closePanel();
  }
});
byId("days").append(...Array.from({ length: 31 }, (_, index) => element("span", "", index + 1)));
window.addEventListener("resize", () => wall && arrange());
window.addEventListener("focus", refresh);
setInterval(refresh, 60_000);
document.fonts.ready.then(refresh);
