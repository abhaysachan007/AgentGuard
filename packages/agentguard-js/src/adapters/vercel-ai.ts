/** Vercel AI SDK adapter: wrap a tool's execute() with execute-once. */
import { Guard, type Params } from "../index.js";

export interface GuardedToolOptions {
  guard: Guard;
  actionType: string;
  resource: string;
  extractParams: (args: Record<string, unknown>) => Params;
  scope?: string;
}

/** Wrap a Vercel AI SDK `tool({ ..., execute })` definition. */
export function guardedTool<T extends { execute: (...a: never[]) => unknown }>(
  toolDef: T,
  opts: GuardedToolOptions,
): T {
  const original = toolDef.execute.bind(toolDef);
  return {
    ...toolDef,
    execute: async (args: Record<string, unknown>, ...rest: never[]) =>
      opts.guard.run({
        actionType: opts.actionType,
        resource: opts.resource,
        businessParams: opts.extractParams(args),
        scope: opts.scope ?? "",
        fn: () => (original as (...a: unknown[]) => unknown)(args, ...rest),
      }),
  } as T;
}
