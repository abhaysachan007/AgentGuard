/** Store protocol + in-memory implementation. Mirrors the Python Store Protocol. */

export type Status = "in_flight" | "succeeded" | "failed";

export interface Record_ {
  key: string;
  status: Status;
  result?: unknown;
  error?: string;
  createdAt: number;
  updatedAt: number;
  ttl?: number;
  actorId?: string;
  traceId?: string;
}

export interface ClaimOptions {
  actorId?: string;
  traceId?: string;
  ttl?: number;
}

export interface Store {
  /** Returns null if we WON the race (caller executes), else the existing record. */
  tryClaim(key: string, opts?: ClaimOptions): Promise<Record_ | null>;
  markSucceeded(key: string, result: unknown): Promise<void>;
  markFailed(key: string, error: string): Promise<void>;
  get(key: string): Promise<Record_ | null>;
}

export class MemoryStore implements Store {
  private data = new Map<string, Record_>();

  async tryClaim(key: string, opts: ClaimOptions = {}): Promise<Record_ | null> {
    const now = Date.now() / 1000;
    for (const [k, rec] of this.data) {
      if (rec.ttl !== undefined && rec.ttl < now) this.data.delete(k);
    }
    const existing = this.data.get(key);
    if (existing) return existing;
    this.data.set(key, {
      key, status: "in_flight", createdAt: now, updatedAt: now,
      ttl: opts.ttl, actorId: opts.actorId, traceId: opts.traceId,
    });
    return null;
  }

  async markSucceeded(key: string, result: unknown): Promise<void> {
    const rec = this.data.get(key);
    if (!rec) return;
    rec.status = "succeeded";
    rec.result = result;
    rec.updatedAt = Date.now() / 1000;
  }

  async markFailed(key: string, _error: string): Promise<void> {
    this.data.delete(key);
  }

  async get(key: string): Promise<Record_ | null> {
    return this.data.get(key) ?? null;
  }
}
