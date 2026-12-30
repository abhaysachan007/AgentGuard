/** LangChain.js adapter: wrap a StructuredTool's _call / invoke. */
import { Guard, type Params } from "../index.js";

export interface GuardedLCOptions {
  guard: Guard;
  actionType: string;
  resource: string;
  extractParams: (input: Record<string, unknown>) => Params;
  scope?: string;
}

export function guardedLangchainTool<T extends object>(tool: T, opts: GuardedLCOptions): T {
  const candidate = ["_call", "call", "invoke"].find(
    (k) => typeof (tool as Record<string, unknown>)[k] === "function",
  );
  if (!candidate) throw new TypeError("No callable _call/call/invoke on tool");

  const original = ((tool as Record<string, unknown>)[candidate] as (...a: unknown[]) => unknown)
    .bind(tool);

  (tool as Record<string, unknown>)[candidate] = async (
    input: Record<string, unknown>, ...rest: unknown[]
  ) =>
    opts.guard.run({
      actionType: opts.actionType,
      resource: opts.resource,
      businessParams: opts.extractParams(input),
      scope: opts.scope ?? "",
      fn: () => original(input, ...rest),
    });

  return tool;
}
