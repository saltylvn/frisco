// Run: node --test playground/
const test = require("node:test");
const assert = require("node:assert/strict");
const D = require("./domain.js");

const base = { quota: 500000, avgDeal: 25000, winRate: 25, cycleDays: 45, weeksLeft: 10 };

test("coverage: normal values", () => {
  const r = D.coverage(base);
  assert.equal(r.ok, true);
  assert.equal(r.pipelineNeeded, 2000000);
  assert.equal(r.coverageRatio, 4);
  assert.equal(r.dealsNeeded, 80);
  assert.equal(r.weeklyPipeline, 200000);
  assert.equal(r.cycleFits, true);
});

test("coverage: deals needed rounds up", () => {
  const r = D.coverage({ ...base, quota: 100000, avgDeal: 30000, winRate: 50 });
  assert.equal(r.pipelineNeeded, 200000);
  assert.equal(r.dealsNeeded, 7);
});

test("coverage: 100% win rate needs pipeline equal to quota", () => {
  const r = D.coverage({ ...base, winRate: 100 });
  assert.equal(r.pipelineNeeded, 500000);
  assert.equal(r.coverageRatio, 1);
  assert.equal(r.dealsNeeded, 20);
});

test("coverage: zero win rate is an error, not Infinity", () => {
  const r = D.coverage({ ...base, winRate: 0 });
  assert.equal(r.ok, false);
  assert.ok(r.errors.some(e => /win rate/i.test(e)));
});

test("coverage: zero deal size and zero weeks are errors", () => {
  const r = D.coverage({ ...base, avgDeal: 0, weeksLeft: 0 });
  assert.equal(r.ok, false);
  assert.equal(r.errors.length, 2);
});

test("coverage: zero quota needs nothing", () => {
  const r = D.coverage({ ...base, quota: 0 });
  assert.equal(r.ok, true);
  assert.equal(r.pipelineNeeded, 0);
  assert.equal(r.dealsNeeded, 0);
  assert.equal(r.weeklyPipeline, 0);
});

test("coverage: empty, missing and non-numeric inputs are errors", () => {
  for (const input of [{}, undefined, { quota: "", avgDeal: "", winRate: "", cycleDays: "", weeksLeft: "" },
    { ...base, quota: "abc" }, { ...base, quota: -1 }, { ...base, winRate: 101 }, { ...base, quota: NaN }]) {
    const r = D.coverage(input);
    assert.equal(r.ok, false);
    assert.ok(r.errors.length > 0);
  }
});

test("coverage: accepts numeric strings from form fields", () => {
  const r = D.coverage({ quota: "500000", avgDeal: "25000", winRate: "25", cycleDays: "45", weeksLeft: "10" });
  assert.equal(r.ok, true);
  assert.equal(r.pipelineNeeded, 2000000);
});

test("coverage: flags a cycle longer than the time left", () => {
  const r = D.coverage({ ...base, cycleDays: 90, weeksLeft: 4 });
  assert.equal(r.ok, true);
  assert.equal(r.cycleFits, false);
});

test("coverage: cycle length is optional", () => {
  const r = D.coverage({ ...base, cycleDays: "" });
  assert.equal(r.ok, true);
  assert.equal(r.cycleFits, null);
});
