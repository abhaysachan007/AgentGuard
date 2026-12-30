import { test } from "node:test";
import assert from "node:assert/strict";
import { Guard, MemoryStore, fingerprint } from "../dist/index.js";

test("dedups a reworded retry", async () => {
  let n = 0;
  const guard = new Guard({ store: new MemoryStore() });
  const p = { recipient: "acme", amount: 10, currency: "USD" };

  const r1 = await guard.run({
    actionType: "charge_card", resource: "stripe",
    businessParams: p, fn: () => { n++; return { id: `ch_${n}` }; },
  });
  const r2 = await guard.run({
    actionType: "charge_card", resource: "stripe",
    businessParams: { recipient: "ACME", amount: "10.0", currency: "usd" },
    fn: () => { n++; return { id: `ch_${n}` }; },
  });

  assert.equal(n, 1);
  assert.deepEqual(r1, r2);
});

test("different scope executes again", async () => {
  let n = 0;
  const guard = new Guard({ store: new MemoryStore() });
  const p = { recipient: "acme", amount: 10, currency: "USD" };
  await guard.run({ actionType: "charge_card", resource: "s", businessParams: p, scope: "run-1", fn: () => { n++; } });
  await guard.run({ actionType: "charge_card", resource: "s", businessParams: p, scope: "run-2", fn: () => { n++; } });
  assert.equal(n, 2);
});

test("store failure fails safe — fn never runs", async () => {
  let ran = false;
  const broken = {
    async tryClaim() { throw new Error("store down"); },
    async markSucceeded() {}, async markFailed() {}, async get() { return null; },
  };
  const guard = new Guard({ store: broken as never });
  await assert.rejects(
    guard.run({
      actionType: "charge_card", resource: "s",
      businessParams: { recipient: "a", amount: 1, currency: "USD" },
      fn: () => { ran = true; },
    }),
    /Store claim failed/,
  );
  assert.equal(ran, false);
});

test("field reorder does not change the key", () => {
  const a = fingerprint({
    actionType: "book_flight", resource: "x",
    businessParams: { passenger: "Ada", from: "LHR", to: "JFK", date: "2027-01-15" },
  });
  const b = fingerprint({
    actionType: "book_flight", resource: "x",
    businessParams: { date: "2027-01-15", to: "JFK", from: "LHR", passenger: "Ada" },
  });
  assert.equal(a, b);
});
