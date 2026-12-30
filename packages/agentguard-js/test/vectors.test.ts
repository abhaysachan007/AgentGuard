/**
 * Cross-language key equality. Reads the SAME golden file as the Python suite
 * (tests/fixtures/key_vectors.json). If either canonicalizer drifts, this fails.
 */
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";
import { fingerprint } from "../dist/index.js";

const here = dirname(fileURLToPath(import.meta.url));
const vectorsPath = join(here, "..", "..", "..", "tests", "fixtures", "key_vectors.json");
const data = JSON.parse(readFileSync(vectorsPath, "utf8"));

test("golden vectors match the Python-generated keys", () => {
  const mismatches: string[] = [];
  for (const c of data.cases) {
    const got = fingerprint({
      actionType: c.action_type,
      resource: c.resource,
      businessParams: c.business_params,
      scope: c.scope ?? "",
      dedupWindow: c.dedup_window ?? "",
    });
    if (got !== c.key) mismatches.push(`${c.name}: expected ${c.key}, got ${got}`);
  }
  assert.deepEqual(mismatches, []);
});

test("equivalent pairs hash identically in TS too", () => {
  for (const p of data.equivalent_pairs) {
    const a = fingerprint({ actionType: p.action_type, resource: p.resource, businessParams: p.a });
    const b = fingerprint({ actionType: p.action_type, resource: p.resource, businessParams: p.b });
    assert.equal(a, b, `${p.name}: ${a} != ${b}`);
  }
});
