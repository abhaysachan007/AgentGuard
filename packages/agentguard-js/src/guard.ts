/** Guard — execute-once orchestrator. Mirrors Python agentguard.guard.Guard. */
import { fingerprint, type Params } from "./fingerprint.js";
import { MemoryStore, type Store } from "./store.js";

export class StoreError extends Error {}
export class StorePersistError extends Error {}
export class DuplicateBlockedError extends Error {}
export class InFlightTimeoutError extends Error {}

export type AuditEvent = "executed" | "replay" | "failed" | "persist_failed";
export type AuditHook = (event: AuditEvent, payload: Record<string, unknown>) => void;

export interface GuardOptions {
  store?: Store;
  confirmHook?: (actionType: string, params: Params) => Promise<boolean> | boolean;
  destructiveActions?: string[];
  inFlightWaitSeconds?: number;
  defaultTtlSeconds?: number;
  persistRetryAttempts?: number;
  persistRetryInitialDelayMs?: number;
  auditHook?: AuditHook;
}

export interface RunArgs<T> {
  actionType: string;
  resource: string;
  businessParams: Params;
  fn: () => Promise<T> | T;
  scope?: string;
  dedupWindow?: string;
  actorId?: string;
  traceId?: string;
}

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

export class Guard {
  private store: Store;
  private opts: Required<Omit<GuardOptions, "store" | "confirmHook" | "auditHook">> &
    Pick<GuardOptions, "confirmHook" | "auditHook">;

  constructor(options: GuardOptions = {}) {
    this.store = options.store ?? new MemoryStore();
    this.opts = {
      destructiveActions: options.destructiveActions ?? [],
      inFlightWaitSeconds: options.inFlightWaitSeconds ?? 30,
      defaultTtlSeconds: options.defaultTtlSeconds ?? 0,
      persistRetryAttempts: options.persistRetryAttempts ?? 5,
      persistRetryInitialDelayMs: options.persistRetryInitialDelayMs ?? 50,
      confirmHook: options.confirmHook,
      auditHook: options.auditHook,
    };
  }

  async run<T>(args: RunArgs<T>): Promise<T> {
    const {
      actionType, resource, businessParams, fn,
      scope = "", dedupWindow = "", actorId = "", traceId = "",
    } = args;

    const key = fingerprint({ actionType, resource, businessParams, scope, dedupWindow });

    if (this.opts.destructiveActions.includes(actionType) && this.opts.confirmHook) {
      const existing = await this.store.get(key);
      if (!existing) {
        const ok = await this.opts.confirmHook(actionType, businessParams);
        if (!ok) throw new DuplicateBlockedError(`Confirm hook rejected ${actionType}`);
      }
    }

    const ttl = this.opts.defaultTtlSeconds
      ? Date.now() / 1000 + this.opts.defaultTtlSeconds
      : undefined;

    let existing;
    try {
      existing = await this.store.tryClaim(key, { actorId, traceId, ttl });
    } catch (e) {
      // Fail-safe: never execute when the store is unreachable.
      throw new StoreError(`Store claim failed: ${String(e)}`);
    }

    if (existing === null) {
      let result: T;
      try {
        result = await fn();
      } catch (e) {
        await this.store.markFailed(key, String(e));
        this.audit("failed", { key, action_type: actionType, error: String(e) });
        throw e;
      }
      await this.persistSuccess(key, result, actionType, actorId, traceId);
      return result;
    }

    if (existing.status === "succeeded") {
      this.audit("replay", { key, action_type: actionType, actor_id: actorId });
      return existing.result as T;
    }

    if (existing.status === "in_flight") return this.waitForCompletion<T>(key);

    return this.run(args);
  }

  private async persistSuccess(
    key: string, result: unknown, actionType: string, actorId: string, traceId: string,
  ): Promise<void> {
    let delay = this.opts.persistRetryInitialDelayMs;
    let lastErr: unknown;
    for (let attempt = 0; attempt < this.opts.persistRetryAttempts; attempt++) {
      try {
        await this.store.markSucceeded(key, result);
        this.audit("executed", {
          key, action_type: actionType, actor_id: actorId,
          trace_id: traceId, persist_attempts: attempt + 1,
        });
        return;
      } catch (e) {
        lastErr = e;
        if (attempt < this.opts.persistRetryAttempts - 1) {
          await sleep(delay);
          delay = Math.min(delay * 2, 2000);
        }
      }
    }
    this.audit("persist_failed", { key, action_type: actionType, error: String(lastErr) });
    throw new StorePersistError(
      `Action executed but markSucceeded failed after ` +
      `${this.opts.persistRetryAttempts} attempts: ${String(lastErr)}. ` +
      `Manual reconciliation needed for key ${key}.`,
    );
  }

  private async waitForCompletion<T>(key: string): Promise<T> {
    const deadline = Date.now() + this.opts.inFlightWaitSeconds * 1000;
    let delay = 10;
    while (Date.now() < deadline) {
      const rec = await this.store.get(key);
      if (!rec) throw new StoreError(`Dedup record for ${key} vanished mid-wait`);
      if (rec.status === "succeeded") return rec.result as T;
      if (rec.status === "failed") throw new StoreError(`Original call failed: ${rec.error}`);
      await sleep(delay);
      delay = Math.min(delay * 2, 500);
    }
    throw new InFlightTimeoutError(
      `In-flight call for ${key} did not complete in ${this.opts.inFlightWaitSeconds}s`,
    );
  }

  private audit(event: AuditEvent, payload: Record<string, unknown>): void {
    if (!this.opts.auditHook) return;
    try {
      this.opts.auditHook(event, { ...payload, ts: Date.now() / 1000 });
    } catch {
      // audit must never break the main path
    }
  }
}
