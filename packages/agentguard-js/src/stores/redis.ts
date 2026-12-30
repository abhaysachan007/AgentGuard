/** Redis backend. Wire-compatible with agentguard/stores/redis_store.py.
 *
 * Same `agentguard:` prefix and same snake_case JSON payload, so a Python and a
 * Node agent pointed at one Redis dedup each other. Claim is SET key value NX.
 */
import type { ClaimOptions, Record_, Status, Store } from "../store.js";
import { MissingDriverError, StoreUnavailableError, isModuleNotFound } from "./errors.js";

/** The slice of a node-redis client this store uses. Lets tests inject a double. */
export interface RedisClientLike {
  connect?(): Promise<unknown>;
  set(
    key: string,
    value: string,
    options?: { NX?: boolean; PX?: number },
  ): Promise<string | null>;
  get(key: string): Promise<string | null>;
  del(key: string): Promise<number>;
  quit?(): Promise<unknown>;
  on?(event: string, listener: (...args: unknown[]) => void): unknown;
}

export interface RedisStoreOptions {
  url?: string;
  /** Pre-built client (or test double). When given, no driver import happens. */
  client?: RedisClientLike;
  keyPrefix?: string;
  connectTimeoutMs?: number;
  claimRetries?: number;
}

export class RedisStore implements Store {
  private client: RedisClientLike | null;
  private readonly url: string;
  private readonly prefix: string;
  private readonly connectTimeoutMs: number;
  private readonly claimRetries: number;
  private ready: Promise<RedisClientLike> | null = null;

  constructor(options: RedisStoreOptions | string = {}) {
    const opts: RedisStoreOptions =
      typeof options === "string" ? { url: options } : options;
    this.client = opts.client ?? null;
    this.url = opts.url ?? "redis://localhost:6379";
    this.prefix = opts.keyPrefix ?? "agentguard:";
    this.connectTimeoutMs = opts.connectTimeoutMs ?? 5000;
    this.claimRetries = opts.claimRetries ?? 3;
  }

  private k(key: string): string {
    return `${this.prefix}${key}`;
  }

  private async connect(): Promise<RedisClientLike> {
    if (this.client) return this.client;
    // Indirect specifier: `redis` is an optional peer dep with no types
    // installed, so a literal import("redis") would not type-check here.
    const specifier = "redis";
    let mod: { createClient?: unknown; default?: { createClient?: unknown } };
    try {
      mod = await import(specifier);
    } catch (cause) {
      if (isModuleNotFound(cause)) throw new MissingDriverError("redis", "redis");
      throw cause;
    }
    const createClient = (mod.createClient ?? mod.default?.createClient) as
      | ((config: Record<string, unknown>) => RedisClientLike)
      | undefined;
    if (!createClient) throw new MissingDriverError("redis", "redis");
    const client = createClient({
      url: this.url,
      // Without these a dead Redis queues commands and retries forever, so a
      // claim would hang instead of raising — and a hang is a silent fail-open.
      disableOfflineQueue: true,
      socket: { connectTimeout: this.connectTimeoutMs, reconnectStrategy: 3000 },
    });
    client.on?.("error", () => {});
    await client.connect?.();
    this.client = client;
    return client;
  }

  private async ensure(): Promise<RedisClientLike> {
    if (!this.ready) {
      this.ready = this.connect().catch((e) => {
        // A failed init must be retryable, not a permanently rejected promise.
        this.ready = null;
        throw e;
      });
    }
    return this.ready;
  }

  async tryClaim(key: string, opts: ClaimOptions = {}): Promise<Record_ | null> {
    const client = await this.ensure();
    const now = Date.now() / 1000;
    const payload = {
      key,
      status: "in_flight",
      created_at: now,
      updated_at: now,
      ttl: opts.ttl ?? null,
      actor_id: opts.actorId ?? "",
      trace_id: opts.traceId ?? "",
    };
    const px = opts.ttl ? Math.max(1, Math.round((opts.ttl - now) * 1000)) : undefined;

    for (let attempt = 0; attempt <= this.claimRetries; attempt++) {
      const setOpts: { NX: boolean; PX?: number } = { NX: true };
      if (px !== undefined) setOpts.PX = px;
      const won = await client.set(this.k(key), JSON.stringify(payload), setOpts);
      if (won) return null;

      const raw = await client.get(this.k(key));
      if (raw) return parse(raw);
      // Lost the SET NX but the value is already gone (expiry or markFailed in
      // between). Returning null here would let two callers both execute.
    }
    throw new StoreUnavailableError(
      `Could not resolve a claim for ${key} after ${this.claimRetries + 1} attempts`,
    );
  }

  async markSucceeded(key: string, result: unknown): Promise<void> {
    const client = await this.ensure();
    const raw = await client.get(this.k(key));
    if (raw === null) return;
    const payload = JSON.parse(raw) as Record<string, unknown>;
    payload.status = "succeeded";
    payload.result = result ?? null;
    payload.updated_at = Date.now() / 1000;
    await client.set(this.k(key), JSON.stringify(payload));
  }

  async markFailed(key: string, _error: string): Promise<void> {
    const client = await this.ensure();
    await client.del(this.k(key));
  }

  async get(key: string): Promise<Record_ | null> {
    const client = await this.ensure();
    const raw = await client.get(this.k(key));
    return raw ? parse(raw) : null;
  }

  async close(): Promise<void> {
    await this.client?.quit?.();
    this.client = null;
    this.ready = null;
  }
}

function parse(raw: string): Record_ {
  const d = JSON.parse(raw) as Record<string, unknown>;
  return {
    key: String(d.key),
    status: String(d.status) as Status,
    result: d.result ?? undefined,
    error: (d.error as string | null) ?? undefined,
    createdAt: Number(d.created_at),
    updatedAt: Number(d.updated_at),
    ttl: d.ttl === null || d.ttl === undefined ? undefined : Number(d.ttl),
    actorId: (d.actor_id as string | null) ?? undefined,
    traceId: (d.trace_id as string | null) ?? undefined,
  };
}
