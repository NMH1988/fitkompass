// The logo's motion (T11.27): logo D in one of four states, drawn by views/brand_motion.py.
//
// Our own code, with no library and no request to another host: Streamlit loads this file's text
// as the component's JavaScript. The drawing is the component's fixed html (the logo file itself),
// so this code never builds markup: it only sets the state's class on the root and the label's
// text, which the page takes from src/i18n/ and never from a user or a model. The stylesheet
// (brand_motion.css) moves the parts; with the system asking for less motion the root also gets
// the still class, so the logo stands still in every state.

const STATES = ["working", "done", "error", "idle"];
// One query for the system's setting, shared by every logo, so a listener is always removed from
// the list it was added to (each matchMedia() call returns a new list).
const LESS_MOTION = window.matchMedia("(prefers-reduced-motion: reduce)");
// Each drawn logo's listener: added once, as Streamlit calls this function on every update but the
// returned cleanup only when the logo goes.
const listeners = new WeakMap();

/** Return the state to draw: one of the four, else idle (still). */
export function stateOf(value) {
  return STATES.includes(value) ? value : "idle";
}

/** Mount or update the logo: Streamlit calls this on every run whose data changed. */
export default function (component) {
  const { data, parentElement } = component;
  const root = parentElement.querySelector(".fk-brand");
  const label = parentElement.querySelector(".fk-brand-label");
  const state = stateOf(data && data.state);
  let still = listeners.get(root);
  if (!still) {
    still = () => root.classList.toggle("fk-still", LESS_MOTION.matches);
    LESS_MOTION.addEventListener("change", still);
    listeners.set(root, still);
  }
  still();
  if (root.dataset.state !== state) {
    for (const name of STATES) root.classList.remove(`fk-${name}`);
    // Read the layout once, so a new state starts its animation from the beginning.
    void root.offsetWidth;
    root.classList.add(`fk-${state}`);
    root.dataset.state = state;
  }
  label.textContent = data && typeof data.label === "string" ? data.label : "";
  return () => {
    LESS_MOTION.removeEventListener("change", still);
    listeners.delete(root);
  };
}
