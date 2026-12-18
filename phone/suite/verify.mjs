import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const platform = process.argv[2];
assert(platform === "ios" || platform === "android");
const { run } = JSON.parse(readFileSync(0, "utf8"));
const expected = platform === "ios" ? ["draft.e2e.ts", "sessions.e2e.ts"] : ["sessions.e2e.ts"];
const selected = run.results.filter((item) => item.selected);
assert.deepEqual(selected.map((item) => item.file).toSorted(), expected);
assert.equal(run.exitCode, 0);
assert.equal(run.errors.length, 0);
for (const key of ["selected", "executed", "passed"]) {
  assert.equal(run.summary[key], expected.length, key);
}
for (const key of ["failed", "flaky", "interrupted", "skipped"]) {
  assert.equal(run.summary[key], 0, key);
}
for (const item of selected) {
  assert.equal(item.targetId, platform);
  assert.equal(item.status, "passed");
  assert.equal(item.attempts.length, 1);
  const [attempt] = item.attempts;
  assert.equal(attempt.status, "passed");
  assert.equal(attempt.secondaryErrors.length, 0);
  assert(attempt.steps.every((step) => step.status === "passed"));
  const apis = attempt.steps.map((step) => step.api);
  assert(apis.includes("app.open") && apis.at(-1) === "app.close");
  if (item.file === "draft.e2e.ts") {
    const input = apis.indexOf("locator.pressSequentially");
    assert(input >= 0 && apis[input + 1] === "expect.toHaveValue");
    assert(apis.slice(input + 2).includes("expect.toHaveCount"));
    assert(apis.includes("screen.screenshot"));
  } else if (platform === "ios") {
    assert(apis.includes("app.isInstalled") && apis.includes("context.storage.clear"));
    assert(apis.includes("screen.swipe"));
  } else {
    assert(apis.includes("screen.back"));
  }
}
console.log(`Verified ${platform} on the first attempt for ${expected.join(" and ")}.`);
