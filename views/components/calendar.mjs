// The booking calendar's month grid (T11.39), drawn by views/calendar.py.
//
// Our own code, with no library and no request to another host: Streamlit loads this file's text
// as the component's JavaScript. It builds the grid with createElement and sets every text with
// textContent, never as markup; the texts come from src/i18n/ and the store's dates, never from a
// person's typing. It keeps nothing in the browser: a pick or a month step goes back to Python as
// a trigger value (the day's ISO date, or -1 / 1), which the page checks before it uses it.

const MARKS = ["pending", "confirmed", "free"];

/** Return the dots to draw for a day: the known kinds only, in their fixed order. */
export function marksOf(day) {
  const given = Array.isArray(day && day.marks) ? day.marks : [];
  return MARKS.filter((mark) => given.includes(mark));
}

/** Return a label's text from the data, or an empty text. */
function label(data, name) {
  const labels = data && data.labels;
  return labels && typeof labels[name] === "string" ? labels[name] : "";
}

/** Return a new element with its class and, when given, its text. */
function element(tag, className, text) {
  const made = document.createElement(tag);
  made.className = className;
  if (text !== undefined) made.textContent = String(text);
  return made;
}

/** Return one day's button: its number, its dots and a label that says both. */
function dayButton(day, data, setTriggerValue) {
  const button = element("button", "fk-cal-day");
  button.type = "button";
  if (!day.in_month) button.classList.add("fk-cal-outside");
  if (day.today) button.classList.add("fk-cal-today");
  if (day.picked) {
    button.classList.add("fk-cal-picked");
    button.setAttribute("aria-pressed", "true");
  }
  button.append(element("span", "fk-cal-number", day.day));
  const dots = element("span", "fk-cal-dots");
  const said = [];
  for (const mark of marksOf(day)) {
    dots.append(element("span", `fk-cal-dot fk-cal-${mark}`));
    said.push(label(data, mark));
  }
  button.append(dots);
  button.setAttribute("aria-label", [String(day.date), ...said].join(", "));
  button.addEventListener("click", () => setTriggerValue("pick", String(day.date)));
  return button;
}

/** Return the header: the previous month's arrow, the title and the next month's arrow. */
function header(data, setTriggerValue) {
  const row = element("div", "fk-cal-header");
  for (const [step, name, arrow] of [
    [-1, "prev", "‹"],
    [1, "next", "›"],
  ]) {
    const button = element("button", `fk-cal-step fk-cal-${name}`, arrow);
    button.type = "button";
    button.setAttribute("aria-label", label(data, name));
    button.addEventListener("click", () => setTriggerValue("month", step));
    row.append(button);
  }
  row.insertBefore(element("h3", "fk-cal-title", data.title || ""), row.lastChild);
  return row;
}

/** Return the legend: one dot and its word per kind. */
function legend(data) {
  const row = element("div", "fk-cal-legend");
  for (const mark of MARKS) {
    const item = element("span", "fk-cal-key");
    item.append(element("span", `fk-cal-dot fk-cal-${mark}`), element("span", "", label(data, mark)));
    row.append(item);
  }
  return row;
}

/** Mount or update the grid: Streamlit calls this on every run whose data changed. */
export default function (component) {
  const { data, parentElement, setTriggerValue } = component;
  const root = parentElement.querySelector(".fk-calendar");
  const grid = element("div", "fk-cal-grid");
  grid.setAttribute("role", "grid");
  for (const name of Array.isArray(data && data.weekdays) ? data.weekdays : []) {
    grid.append(element("span", "fk-cal-weekday", name));
  }
  for (const week of Array.isArray(data && data.weeks) ? data.weeks : []) {
    for (const day of week) grid.append(dayButton(day, data, setTriggerValue));
  }
  root.replaceChildren(header(data || {}, setTriggerValue), grid, legend(data));
}
