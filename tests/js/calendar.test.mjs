// Node tests of the Calendar grid's pure part (T11.39), run by tests/test_calendar_component.py.

import assert from "node:assert/strict";
import { test } from "node:test";

import { marksOf } from "../../views/components/calendar.mjs";

test("marks are the known kinds only, in their fixed order", () => {
  assert.deepEqual(marksOf({ marks: ["free", "pending", "confirmed"] }), [
    "pending",
    "confirmed",
    "free",
  ]);
  assert.deepEqual(marksOf({ marks: ["free", "<img>", "free"] }), ["free"]);
});

test("a day with no marks, or marks that are not a list, has none", () => {
  assert.deepEqual(marksOf({}), []);
  assert.deepEqual(marksOf({ marks: "pending" }), []);
  assert.deepEqual(marksOf(null), []);
});
