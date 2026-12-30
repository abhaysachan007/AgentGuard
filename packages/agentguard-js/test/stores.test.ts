import { test } from "node:test";
import assert from "node:assert/strict";
import {
  Guard, MemoryStore, PostgresStore, RedisStore,
  MissingDriverError, StoreError,
  type PgQueryResult, type Store,
} from "../dist/index.js";

// --- doubles -----------------------------------------------------------------
// pg and redis are optional peer deps and are deliberately NOT installed, so the
// contract is exercised against doubles that answer exactly the statements the
// stores issue. A double is not a server: the real-server runs are the skipped
// POSTGRES_URL / REDIS_URL tests below.

type Row = Record<string, unknown>;

class FakePgPool {
  rows = new Map<string, Row>();
  async query(text: string, values: unknown[] = []): Promise<PgQueryResult> {
    const t = text.trim();
    if (t.startsWith("CREATE")) return { rows: [] };
    if (t.startsWith("DELETE") && t.includes("ttl <")) {
      const now = values[0] as number;
      for (const [k, r] of this.rows) {
        if (r.ttl !== null && r.ttl !== undefined && (r.ttl as number) < now) this.rows.delete(k);
      }
      return { rows: [] };
    }
    if (t.startsWith("INSERT")) {
      const [key, status, created, updated, ttl, actor, trace] = values;
      if (this.rows.has(key as string)) return { rows: [] };
      this.rows.set(key as string, {
        key, status, result: null, error: null,
        created_at: created, updated_at: updated, ttl,
        actor_id: actor, trace_id: trace,
      });
      return { rows: [{ key }] };
    }
    if (t.startsWith("SELECT")) {
      const r = this.rows.get(values[0] as string);
      return { rows: r ? [r] : [] };
    }
    if (t.startsWith("UPDATE")) {
      const [status, result, updated, key] = values;
      const r = this.rows.get(key as string);
      if (r) Object.assign(r, { status, result, updated_at: updated });
      return { rows: [] };
    }
    if (t.startsWith("DELETE")) {
      this.rows.delete(values[0] as string);
      return { rows: [] };
    }
    throw new Error(`FakePgPool got an unexpected statement: ${t}`);
  }
  async end(): Promise<void> {}
}

class FakeRedisClient {
  data = new Map<string, string>();
  async set(key: string, value: string, options?: { NX?: boolean }): Promise<string | null> {
    if (options?.NX && this.data.has(key)) return null;
    this.data.set(key, value);
    return "OK";
  }
  async get(key: string): Promise<string | null> {
    return this.data.get(key) ?? null;
  }
  async del(key: string): Promise<number> {
    return this.data.delete(key) ? 1 : 0;
  }
  async quit(): Promise<void> {}
}

const DOWN = () => new Error("ECONNREFUSED: store unreachable");

// --- the contract ------------------------------------------------------------

function contract(label: string, make: () => Store, opts: { skip?: string } = {}) {
  const o = opts.skip ? { skip: opts.skip } : {};

  test(`${label}: a second claim of the same key returns the existing record`, o, async () => {
    const store = make();
    const first = await store.tryClaim("k1", { actorId: "agent-a" });
    assert.equal(first, null, "the first claim must win");

    const second = await store.tryClaim("k1", { actorId: "agent-b" });
    assert.notEqual(second, null, "a second claim must never also win");
    assert.equal(second?.key, "k1");
    assert.equal(second?.status, "in_flight");
    assert.equal(second?.actorId, "agent-a", "the record belongs to the first writer");
  });

  test(`${label}: markSucceeded makes the result replayable`, o, async () => {
    const store = make();
    await store.tryClaim("k2");
    await store.markSucceeded("k2", { id: "ch_1", amount: 10 });

    const rec = await store.get("k2");
    assert.equal(rec?.status, "succeeded");
    assert.deepEqual(rec?.result, { id: "ch_1", amount: 10 });

    const replay = await store.tryClaim("k2");
    assert.equal(replay?.status, "succeeded");
    assert.deepEqual(replay?.result, { id: "ch_1", amount: 10 });
  });

  test(`${label}: markFailed releases the key for retry`, o, async () => {
    const store = make();
    await store.tryClaim("k3");
    await store.markFailed("k3", "boom");

    assert.equal(await store.get("k3"), null, "a failure must not be cached");
    assert.equal(await store.tryClaim("k3"), null, "the retry must be able to claim");
  });

  test(`${label}: guard runs the action once and replays the second call`, o, async () => {
    let n = 0;
    const guard = new Guard({ store: make() });
    const params = { recipient: "acme", amount: 10, currency: "USD" };
    const args = {
      actionType: "charge_card", resource: "stripe",
      businessParams: params, fn: () => { n++; return { id: `ch_${n}` }; },
    };
    const a = await guard.run(args);
    const b = await guard.run({ ...args, businessParams: { recipient: "ACME", amount: "10.0", currency: "usd" } });
    assert.equal(n, 1);
    assert.deepEqual(a, b);
  });
}

contract("MemoryStore", () => new MemoryStore());
contract("PostgresStore (fake pool)", () => new PostgresStore({ pool: new FakePgPool() }));
contract("RedisStore (fake client)", () => new RedisStore({ client: new FakeRedisClient() }));

// --- fail-safe: a connection failure must raise, never return null -----------

test("PostgresStore: a connection failure raises and never claims", async () => {
  const dead = { async query(): Promise<PgQueryResult> { throw DOWN(); } };
  const store = new PostgresStore({ pool: dead });
  await assert.rejects(() => store.tryClaim("k"), /unreachable/);
});

test("RedisStore: a connection failure raises and never claims", async () => {
  const dead = {
    async set(): Promise<string | null> { throw DOWN(); },
    async get(): Promise<string | null> { throw DOWN(); },
    async del(): Promise<number> { throw DOWN(); },
  };
  const store = new RedisStore({ client: dead });
  await assert.rejects(() => store.tryClaim("k"), /unreachable/);
});

test("a store that cannot be reached blocks execution — fn never runs", async () => {
  for (const store of [
    new PostgresStore({ pool: { async query(): Promise<PgQueryResult> { throw DOWN(); } } }),
    new RedisStore({ client: {
      async set(): Promise<string | null> { throw DOWN(); },
      async get(): Promise<string | null> { throw DOWN(); },
      async del(): Promise<number> { throw DOWN(); },
    } }),
  ]) {
    let ran = false;
    const guard = new Guard({ store });
    await assert.rejects(
      () => guard.run({
        actionType: "charge_card", resource: "stripe",
        businessParams: { recipient: "acme", amount: 1, currency: "USD" },
        fn: () => { ran = true; },
      }),
      StoreError,
    );
    assert.equal(ran, false, "never fail open");
  }
});

test("a lost claim whose record has vanished raises instead of claiming", async () => {
  // Insert always loses, select always finds nothing — the race the Python
  // stores resolve by returning None, which would let both callers execute.
  const pool = {
    async query(text: string): Promise<PgQueryResult> {
      if (text.trim().startsWith("INSERT")) return { rows: [] };
      return { rows: [] };
    },
  };
  const store = new PostgresStore({ pool, claimRetries: 2 });
  await assert.rejects(() => store.tryClaim("k"), /Could not resolve a claim/);
});

// --- the absent optional peer dependency --------------------------------------

test("PostgresStore without the pg package raises MissingDriverError", async () => {
  const store = new PostgresStore({ dsn: "postgres://localhost:5432/nope" });
  await assert.rejects(() => store.tryClaim("k"), MissingDriverError);
});

test("RedisStore without the redis package raises MissingDriverError", async () => {
  const store = new RedisStore({ url: "redis://localhost:6379" });
  await assert.rejects(() => store.tryClaim("k"), MissingDriverError);
});

test("an absent driver blocks execution — fn never runs", async () => {
  let ran = false;
  const guard = new Guard({ store: new PostgresStore({ dsn: "postgres://localhost:5432/nope" }) });
  await assert.rejects(
    () => guard.run({
      actionType: "charge_card", resource: "stripe",
      businessParams: { recipient: "acme", amount: 1, currency: "USD" },
      fn: () => { ran = true; },
    }),
    StoreError,
  );
  assert.equal(ran, false);
});

// --- real servers, when they are there ----------------------------------------

const POSTGRES_URL = process.env.POSTGRES_URL;
const REDIS_URL = process.env.REDIS_URL;

contract(
  "PostgresStore (real server)",
  () => new PostgresStore({ dsn: POSTGRES_URL as string }),
  POSTGRES_URL ? {} : { skip: "POSTGRES_URL is not set — no Postgres to test against" },
);

contract(
  "RedisStore (real server)",
  () => new RedisStore({ url: REDIS_URL as string }),
  REDIS_URL ? {} : { skip: "REDIS_URL is not set — no Redis to test against" },
);
