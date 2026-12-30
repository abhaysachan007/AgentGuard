/**
 * Intent fingerprinting — MUST produce byte-identical keys to the Python SDK.
 *
 * Key formula (same as Python):
 *   sha256(json.dumps([action_type, resource, canonical(params), scope, dedup_window],
 *                     sort_keys=True, separators=(',',':'), default=str))
 *
 * Matching Python's json.dumps byte-for-byte needs three things JSON.stringify
 * does NOT do: ensure_ascii escaping, Python's float repr, and str() coercion
 * for unknown types. See pyFloatRepr and escapeAscii below.
 */
import { createHash } from "node:crypto";

export type Params = Record<string, unknown>;
export type Canonicalizer = (params: Params) => Params;

const CANONICALIZERS = new Map<string, Canonicalizer>();

const VOLATILE = new Set([
  "timestamp", "ts", "time", "now",
  "request_id", "req_id", "trace_id", "correlation_id", "idempotency_key",
  "nonce", "uuid", "attempt", "retry_count",
]);

export function registerCanonicalizer(actionType: string, fn: Canonicalizer): void {
  CANONICALIZERS.set(actionType, fn);
}

function defaultCanonicalizer(params: Params): Params {
  const out: Params = {};
  for (const [k, v] of Object.entries(params)) {
    if (!VOLATILE.has(k.toLowerCase())) out[k] = v;
  }
  return out;
}

// ---- Python json.dumps compatibility layer ----

/** Python's json.dumps(ensure_ascii=True): every non-ASCII char becomes \uXXXX. */
function escapeAscii(s: string): string {
  let out = '"';
  for (const ch of s) {
    const cp = ch.codePointAt(0)!;
    if (ch === '"') out += '\\"';
    else if (ch === "\\") out += "\\\\";
    else if (ch === "\n") out += "\\n";
    else if (ch === "\r") out += "\\r";
    else if (ch === "\t") out += "\\t";
    else if (cp < 0x20) out += "\\u" + cp.toString(16).padStart(4, "0");
    else if (cp < 0x7f) out += ch;
    else if (cp <= 0xffff) out += "\\u" + cp.toString(16).padStart(4, "0");
    else {
      // Python emits a surrogate pair for astral code points.
      const v = cp - 0x10000;
      const hi = 0xd800 + (v >> 10);
      const lo = 0xdc00 + (v & 0x3ff);
      out += "\\u" + hi.toString(16).padStart(4, "0");
      out += "\\u" + lo.toString(16).padStart(4, "0");
    }
  }
  return out + '"';
}

/**
 * Python's repr(float), which json.dumps uses for floats.
 *
 * Differences from JS Number.prototype.toString():
 *   - integral floats keep a ".0"   -> 10.0   (JS: "10")
 *   - sci notation at exp >= 16     -> 1e+16  (JS: "10000000000000000")
 *   - exponent is zero-padded to 2  -> 1e-07  (JS: "1e-7")
 */
export function pyFloatRepr(n: number): string {
  if (Number.isNaN(n)) return "NaN";
  if (n === Infinity) return "Infinity";
  if (n === -Infinity) return "-Infinity";
  if (n === 0) return Object.is(n, -0) ? "-0.0" : "0.0";

  const exp = Math.floor(Math.log10(Math.abs(n)));
  if (exp >= 16 || exp < -4) {
    // Shortest round-trip mantissa, then Python's exponent formatting.
    let s = n.toExponential();
    if (!s.includes("e")) s = n.toExponential();
    const m = /^(-?)(\d)(?:\.(\d+))?e([+-])(\d+)$/.exec(s);
    if (m) {
      const [, sign, lead, frac, esign, edigits] = m;
      // Re-derive the shortest mantissa that round-trips.
      let mantissa = frac ? `${lead}.${frac}` : lead!;
      for (let prec = 1; prec <= 17; prec++) {
        const cand = n.toExponential(prec - 1);
        if (Number(cand) === n) {
          const cm = /^(-?)(\d(?:\.\d+)?)e/.exec(cand);
          if (cm) mantissa = cm[2]!;
          break;
        }
      }
      return `${sign}${mantissa}e${esign}${edigits!.padStart(2, "0")}`;
    }
    return s;
  }

  const s = String(n);
  return s.includes(".") || s.includes("e") ? s : s + ".0";
}

/** Mirrors Python json.dumps(obj, sort_keys=True, separators=(',',':'), default=str). */
function canonicalJson(value: unknown): string {
  if (value === null || value === undefined) return "null";
  if (typeof value === "boolean") return value ? "true" : "false";
  if (typeof value === "bigint") return value.toString();
  if (typeof value === "number") {
    if (!Number.isFinite(value)) return escapeAscii(pyFloatRepr(value));
    // Python collapses integral floats to ints before serializing (see
    // _normalize_numbers), so both sides agree despite JS's single number type.
    // BigInt, not String, because String(1e21) is "1e+21" and Python prints digits.
    return Number.isInteger(value) ? BigInt(value).toString() : pyFloatRepr(value);
  }
  if (typeof value === "string") return escapeAscii(value);
  if (Array.isArray(value)) return "[" + value.map(canonicalJson).join(",") + "]";
  if (value instanceof PyFloat) return pyFloatRepr(value.value);
  if (typeof value === "object") {
    const keys = Object.keys(value as object).sort();
    return "{" + keys
      .map((k) => escapeAscii(k) + ":" + canonicalJson((value as Params)[k]))
      .join(",") + "}";
  }
  // Python's default=str fallback.
  return escapeAscii(String(value));
}

/** Marks a number that must serialize as a Python float (10 -> "10.0"). */
export class PyFloat {
  constructor(public readonly value: number) {}
}

export interface FingerprintArgs {
  actionType: string;
  resource: string;
  businessParams: Params;
  scope?: string;
  dedupWindow?: string;
}

export function fingerprint(args: FingerprintArgs): string {
  const { actionType, resource, businessParams, scope = "", dedupWindow = "" } = args;
  const canon = CANONICALIZERS.get(actionType) ?? defaultCanonicalizer;
  const cleaned = canon(businessParams);
  const payload = canonicalJson([actionType, resource, cleaned, scope, dedupWindow]);
  return createHash("sha256").update(payload, "utf8").digest("hex");
}

// ---- Shared helpers (mirror the Python modules) ----

const pyStr = (v: unknown): string => {
  if (v === null) return "None";
  if (v === undefined) return "None";
  if (typeof v === "boolean") return v ? "True" : "False";
  if (typeof v === "number" && !Number.isInteger(v)) return pyFloatRepr(v);
  return String(v);
};

const lowerStrip = (v: unknown): string => pyStr(v).trim().toLowerCase();
const upperStrip = (v: unknown): string => pyStr(v).trim().toUpperCase();
const normText = (v: unknown): string => pyStr(v).trim().toLowerCase().replace(/\s+/g, " ");
/** Python's `//` floor division, for the length buckets. */
const floorDiv = (a: number, b: number): number => Math.floor(a / b);

// ---- Built-in canonicalizers (must match Python exactly) ----

function paymentCanonicalizer(params: Params): Params {
  const keep: Params = {};
  for (const k of ["recipient", "to", "payee", "merchant"]) {
    if (k in params) { keep.recipient = lowerStrip(params[k]); break; }
  }
  for (const k of ["amount", "value"]) {
    if (k in params) {
      const raw = params[k];
      // Python float() rejects "", None, [] and non-numeric strings; JS Number()
      // turns several of those into 0, so they are rejected explicitly here.
      const bad = raw === null || raw === undefined || typeof raw === "boolean" ||
                  Array.isArray(raw) || (typeof raw === "object") ||
                  (typeof raw === "string" && raw.trim() === "");
      const n = bad ? NaN : Number(raw);
      keep.amount = Number.isFinite(n) ? pyRound(n * 100) : raw;
      break;
    }
  }
  for (const k of ["currency", "ccy"]) {
    if (k in params) { keep.currency = upperStrip(params[k]); break; }
  }
  return keep;
}

/** Python's round(): banker's rounding (half to even), unlike Math.round. */
export function pyRound(n: number): number {
  const floor = Math.floor(n);
  const diff = n - floor;
  if (Math.abs(diff - 0.5) > Number.EPSILON * Math.max(1, Math.abs(n))) {
    return Math.round(n);
  }
  return floor % 2 === 0 ? floor : floor + 1;
}

function flightCanonicalizer(params: Params): Params {
  const keep: Params = {};
  for (const k of ["passenger", "name"]) {
    if (k in params) { keep.passenger = lowerStrip(params[k]); break; }
  }
  for (const k of ["from", "origin", "depart_from"]) {
    if (k in params) { keep.origin = upperStrip(params[k]); break; }
  }
  for (const k of ["to", "destination", "arrive_at"]) {
    if (k in params) { keep.destination = upperStrip(params[k]); break; }
  }
  for (const k of ["date", "depart_date", "departure"]) {
    if (k in params) { keep.date = pyStr(params[k]).slice(0, 10); break; }
  }
  return keep;
}

function emailCanonicalizer(params: Params): Params {
  const keep: Params = {};
  for (const k of ["to", "recipient", "email"]) {
    if (k in params) {
      const addr = pyStr(params[k]).trim().toLowerCase();
      const at = addr.indexOf("@");
      let local = at === -1 ? addr : addr.slice(0, at);
      const domain = at === -1 ? "" : addr.slice(at + 1);
      if (domain === "gmail.com" || domain === "googlemail.com") {
        local = local.split("+")[0]!.replace(/\./g, "");
      }
      keep.to = `${local}@${domain}`;
      break;
    }
  }
  for (const k of ["subject", "title"]) {
    if (k in params) { keep.subject = normText(params[k]); break; }
  }
  for (const k of ["body", "content", "text"]) {
    if (k in params) { keep.body_len_bucket = floorDiv(pyStr(params[k]).length, 100); break; }
  }
  for (const k of ["template_id", "template"]) {
    if (k in params) { keep.template_id = pyStr(params[k]); break; }
  }
  return keep;
}

function httpRequestCanonicalizer(params: Params): Params {
  const keep: Params = {};
  if ("method" in params) keep.method = pyStr(params.method).toUpperCase();
  if ("url" in params) keep.url = pyStr(params.url).trim();
  if ("body" in params) {
    const body = params.body;
    if (body !== null && typeof body === "object" && !Array.isArray(body)) {
      const clean: Params = {};
      for (const [k, v] of Object.entries(body as Params)) {
        if (!["timestamp", "nonce", "request_id"].includes(k.toLowerCase())) clean[k] = v;
      }
      keep.body = clean;
    } else {
      keep.body = body;
    }
  }
  return keep;
}

function orderCanonicalizer(params: Params): Params {
  const keep: Params = {};
  for (const k of ["customer_id", "customer", "buyer"]) {
    if (k in params) { keep.customer = lowerStrip(params[k]); break; }
  }
  if (Array.isArray(params.items)) {
    const pairs = (params.items as Params[]).map((i) => {
      const sku = pyStr(i?.sku ?? "").toUpperCase();
      const qtyRaw = i?.qty ?? 1;
      const qty = Number.isFinite(Number(qtyRaw)) ? Math.trunc(Number(qtyRaw)) : 1;
      return [sku, qty] as [string, number];
    });
    // Python sorts tuples lexicographically: sku first, then qty.
    pairs.sort((a, b) => (a[0] < b[0] ? -1 : a[0] > b[0] ? 1 : a[1] - b[1]));
    keep.items = pairs;
  }
  for (const k of ["shipping_address", "address"]) {
    if (k in params) { keep.shipping = lowerStrip(params[k]); break; }
  }
  return keep;
}

function subscriptionCanonicalizer(params: Params): Params {
  const keep: Params = {};
  for (const k of ["customer_id", "user_id", "customer"]) {
    if (k in params) { keep.customer = lowerStrip(params[k]); break; }
  }
  for (const k of ["plan_id", "plan", "tier"]) {
    if (k in params) { keep.plan = lowerStrip(params[k]); break; }
  }
  if ("billing_period" in params) keep.period = lowerStrip(params.billing_period);
  return keep;
}

function slackCanonicalizer(params: Params): Params {
  const keep: Params = {};
  for (const k of ["channel", "channel_id"]) {
    if (k in params) {
      keep.channel = pyStr(params[k]).trim().toLowerCase().replace(/^#+/, "");
      break;
    }
  }
  if ("thread_ts" in params) keep.thread = pyStr(params.thread_ts);
  if ("text" in params) keep.text_len_bucket = floorDiv(pyStr(params.text).length, 50);
  if ("blocks" in params) {
    keep.blocks_count = Array.isArray(params.blocks) ? params.blocks.length : 1;
  }
  return keep;
}

function calendarCanonicalizer(params: Params): Params {
  const keep: Params = {};
  for (const k of ["title", "summary", "subject"]) {
    if (k in params) { keep.title = lowerStrip(params[k]); break; }
  }
  if ("start" in params) keep.start = pyStr(params.start).slice(0, 16);
  if ("end" in params) keep.end = pyStr(params.end).slice(0, 16);
  if (Array.isArray(params.attendees)) {
    const uniq = [...new Set((params.attendees as unknown[]).map(lowerStrip))];
    uniq.sort();
    keep.attendees = uniq;
  }
  return keep;
}

function smsCanonicalizer(params: Params): Params {
  const keep: Params = {};
  for (const k of ["to", "recipient", "phone"]) {
    if (k in params) {
      // Python str.isdigit() is true for Unicode decimal digits too.
      keep.to = [...pyStr(params[k])].filter((c) => /\p{Nd}/u.test(c) || c === "+").join("");
      break;
    }
  }
  if ("body" in params) keep.body_len_bucket = floorDiv(pyStr(params.body).length, 50);
  if ("template_id" in params) keep.template_id = pyStr(params.template_id);
  return keep;
}

registerCanonicalizer("charge_card", paymentCanonicalizer);
registerCanonicalizer("payment", paymentCanonicalizer);
registerCanonicalizer("book_flight", flightCanonicalizer);
registerCanonicalizer("send_email", emailCanonicalizer);
registerCanonicalizer("http_request", httpRequestCanonicalizer);
registerCanonicalizer("place_order", orderCanonicalizer);
registerCanonicalizer("create_order", orderCanonicalizer);
registerCanonicalizer("subscribe", subscriptionCanonicalizer);
registerCanonicalizer("create_subscription", subscriptionCanonicalizer);
registerCanonicalizer("send_slack", slackCanonicalizer);
registerCanonicalizer("slack_message", slackCanonicalizer);
registerCanonicalizer("create_calendar_event", calendarCanonicalizer);
registerCanonicalizer("send_sms", smsCanonicalizer);
