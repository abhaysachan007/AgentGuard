/** Postgres backend. Wire-compatible with agentguard/stores/postgres.py.
 *
 * Same table, same columns, same INSERT ... ON CONFLICT DO NOTHING ... RETURNING
 * claim, so a Python and a Node agent sharing one database dedup each other.
 */
import type { ClaimOptions, Record_, Status, Store } from "../store.js";
import { MissingDriverError, StoreUnavailableError, isModuleNotFound } from "./errors.js";

/** The slice of `pg.Pool` this store uses. Lets tests inject a double. */
export interface PgQueryResult {
  /** One entry per row: an object by default, an array under rowMode 'array'. */
  rows: unknown[];
}

export interface PgPoolLike {
  query(text: string, values?: unknown[]): Promise<PgQueryResult>;
  end?(): Promise<void>;
  on?(event: string, listener: (...args: unknown[]) => void): unknown;
}

export interface PostgresStoreOptions {
  /** Connection string. Required unless `pool` is supplied. */
  dsn?: string;
  /** Pre-built pool (or test double). When given, no driver import happens. */
  pool?: PgPoolLike;
  /** Bounds how long a claim can block on a dead server. */
  connectionTimeoutMillis?: number;
  /** A lost claim whose row is already gone is retried this many times before raising. */
  claimRetries?: number;
}

const TABLE = "agentguard_dedup";

const SCHEMA = `
CREATE TABLE IF NOT EXISTS ${TABLE} (
    key         TEXT PRIMARY KEY,
    status      TEXT NOT NULL,
    result      JSONB,
    error       TEXT,
    created_at  DOUBLE PRECISION NOT NULL,
    updated_at  DOUBLE PRECISION NOT NULL,
    ttl         DOUBLE PRECISION,
    actor_id    TEXT,
    trace_id    TEXT
)`;

const SCHEMA_INDEX = `CREATE INDEX IF NOT EXISTS ${TABLE}_ttl_idx ON ${TABLE}(ttl)`;

const COLUMNS =
  "key, status, result, error, created_at, updated_at, ttl, actor_id, trace_id";

export class PostgresStore implements Store {
  private pool: PgPoolLike | null;
  private readonly dsn: string | undefined;
  private readonly connectionTimeoutMillis: number;
  private readonly claimRetries: number;
  private ready: Promise<PgPoolLike> | null = null;

  constructor(options: PostgresStoreOptions | string) {
    const opts: PostgresStoreOptions =
      typeof options === "string" ? { dsn: options } : options;
    this.pool = opts.pool ?? null;
    this.dsn = opts.dsn;
    this.connectionTimeoutMillis = opts.connectionTimeoutMillis ?? 5000;
    this.claimRetries = opts.claimRetries ?? 3;
    if (!this.pool && !this.dsn) {
      throw new StoreUnavailableError("PostgresStore needs either a dsn or a pool");
    }
  }

  private async connect(): Promise<PgPoolLike> {
    if (this.pool) return this.pool;
    // Indirect specifier: `pg` is an optional peer dep with no types installed,
    // so a literal import("pg") would not type-check in a tree without it.
    const specifier = "pg";
    let mod: { Pool?: unknown; default?: { Pool?: unknown } };
    try {
      mod = await import(specifier);
    } catch (cause) {
      if (isModuleNotFound(cause)) throw new MissingDriverError("pg", "pg");
      throw cause;
    }
    const Pool = (mod.Pool ?? mod.default?.Pool) as
      | (new (config: Record<string, unknown>) => PgPoolLike)
      | undefined;
    if (!Pool) throw new MissingDriverError("pg", "pg");
    const pool = new Pool({
      connectionString: this.dsn,
      connectionTimeoutMillis: this.connectionTimeoutMillis,
    });
    // An idle client's error reaches the process as an uncaught exception
    // unless something listens; losing the pool must not kill the agent.
    pool.on?.("error", () => {});
    this.pool = pool;
    return pool;
  }

  private async ensure(): Promise<PgPoolLike> {
    if (!this.ready) {
      this.ready = (async () => {
        const pool = await this.connect();
        await pool.query(SCHEMA);
        await pool.query(SCHEMA_INDEX);
        return pool;
      })().catch((e) => {
        // A failed init must be retryable, not a permanently rejected promise.
        this.ready = null;
        throw e;
      });
    }
    return this.ready;
  }

  async tryClaim(key: string, opts: ClaimOptions = {}): Promise<Record_ | null> {
    const pool = await this.ensure();
    const now = Date.now() / 1000;
    await pool.query(`DELETE FROM ${TABLE} WHERE ttl IS NOT NULL AND ttl < $1`, [now]);

    for (let attempt = 0; attempt <= this.claimRetries; attempt++) {
      const claimed = await pool.query(
        `INSERT INTO ${TABLE} (key, status, created_at, updated_at, ttl, actor_id, trace_id)
         VALUES ($1, $2, $3, $4, $5, $6, $7)
         ON CONFLICT (key) DO NOTHING
         RETURNING key`,
        [key, "in_flight", now, now, opts.ttl ?? null, opts.actorId ?? "", opts.traceId ?? ""],
      );
      if (claimed.rows.length > 0) return null;

      const found = await pool.query(
        `SELECT ${COLUMNS} FROM ${TABLE} WHERE key = $1`,
        [key],
      );
      const row = found.rows[0];
      if (row) return toRecord(row);
      // Lost the insert but the row is already gone (TTL sweep or mark_failed
      // in between). Returning null here would let two callers both execute.
    }
    throw new StoreUnavailableError(
      `Could not resolve a claim for ${key} after ${this.claimRetries + 1} attempts`,
    );
  }

  async markSucceeded(key: string, result: unknown): Promise<void> {
    const pool = await this.ensure();
    await pool.query(
      `UPDATE ${TABLE} SET status = $1, result = $2::jsonb, updated_at = $3 WHERE key = $4`,
      ["succeeded", JSON.stringify(result ?? null), Date.now() / 1000, key],
    );
  }

  async markFailed(key: string, _error: string): Promise<void> {
    const pool = await this.ensure();
    await pool.query(`DELETE FROM ${TABLE} WHERE key = $1`, [key]);
  }

  async get(key: string): Promise<Record_ | null> {
    const pool = await this.ensure();
    const found = await pool.query(`SELECT ${COLUMNS} FROM ${TABLE} WHERE key = $1`, [key]);
    const row = found.rows[0];
    return row ? toRecord(row) : null;
  }

  async close(): Promise<void> {
    await this.pool?.end?.();
    this.pool = null;
    this.ready = null;
  }
}

function toRecord(row: unknown): Record_ {
  const cells = row as unknown[];
  const r = (
    Array.isArray(row)
      ? {
          key: cells[0], status: cells[1], result: cells[2], error: cells[3],
          created_at: cells[4], updated_at: cells[5], ttl: cells[6],
          actor_id: cells[7], trace_id: cells[8],
        }
      : row
  ) as Record<string, unknown>;
  const raw = r.result;
  return {
    key: String(r.key),
    status: String(r.status) as Status,
    result: typeof raw === "string" ? JSON.parse(raw) : (raw ?? undefined),
    error: (r.error as string | null) ?? undefined,
    createdAt: Number(r.created_at),
    updatedAt: Number(r.updated_at),
    ttl: r.ttl === null || r.ttl === undefined ? undefined : Number(r.ttl),
    actorId: (r.actor_id as string | null) ?? undefined,
    traceId: (r.trace_id as string | null) ?? undefined,
  };
}
