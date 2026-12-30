/** Errors the optional-driver stores raise. Never swallowed into a null claim. */

/** The optional peer dependency is not installed. */
export class MissingDriverError extends Error {
  constructor(pkg: string, extra: string) {
    super(`agentguard: ${pkg} is not installed. Install it to use this store: npm install ${extra}`);
    this.name = "MissingDriverError";
  }
}

/** The store could not be reached, or a claim could not be resolved. */
export class StoreUnavailableError extends Error {
  constructor(message: string, options?: { cause?: unknown }) {
    super(message, options as ErrorOptions);
    this.name = "StoreUnavailableError";
  }
}

/** A genuinely absent module, as opposed to one that threw while loading. */
export function isModuleNotFound(err: unknown): boolean {
  const code = (err as { code?: string } | null)?.code;
  return code === "ERR_MODULE_NOT_FOUND" || code === "MODULE_NOT_FOUND";
}
