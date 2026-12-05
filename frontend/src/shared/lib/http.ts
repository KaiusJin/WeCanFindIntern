// The only module that calls fetch(). Feature api.ts files build on these helpers.

export function errorMessage(error: unknown, fallback = "An unexpected error occurred."): string {
  if (typeof error === "string" && error.trim()) return error.trim();
  const candidate = error as { message?: unknown; detail?: unknown } | null | undefined;
  if (candidate?.message && String(candidate.message).trim()) return String(candidate.message).trim();
  if (typeof candidate?.detail === "string") return candidate.detail.trim();
  return fallback;
}

/** Turn a failed response into a readable message, including FastAPI validation details. */
export async function responseErrorMessage(response: Response, fallback = "The request could not be completed."): Promise<string> {
  const text = await response.text().catch(() => "");
  let payload: { detail?: unknown; error?: unknown; message?: unknown } | null = null;
  try { payload = text ? JSON.parse(text) : null; } catch { payload = null; }
  const detail = payload?.detail ?? payload?.error ?? payload?.message;
  let reason = "";
  if (typeof detail === "string") {
    reason = detail.trim();
  } else if (Array.isArray(detail)) {
    reason = detail.map((issue: { loc?: unknown[]; msg?: string }) => {
      const path = Array.isArray(issue?.loc) ? issue.loc.filter((part) => part !== "body").join(".") : "";
      const message = issue?.msg || "Invalid value";
      return path ? `${path}: ${message}` : message;
    }).join("\n");
  } else if (text && !text.trim().startsWith("<")) {
    reason = text.trim();
  }
  const status = response?.status ? `HTTP ${response.status}` : "Request failed";
  return reason ? `${fallback}\n\n${reason}` : `${fallback}\n\nThe server returned ${status} without an explanation.`;
}

/** A request that failed with a non-2xx response. `message` is already user-readable. */
export class HttpError extends Error {
  constructor(message: string, readonly status: number) {
    super(message);
  }
}

export type RequestOptions = RequestInit & {
  /** Milliseconds before the request is aborted with a timeout error. 0 disables it. */
  timeoutMs?: number;
  /** Message shown when the server rejects the request. */
  failure?: string;
  /** JSON body; sets the content type. */
  json?: unknown;
};

/** fetch() with a timeout. A caller abort rethrows the AbortError; a timeout becomes a plain Error. */
export async function send(url: string, { timeoutMs = 60000, json, failure: _failure, ...options }: RequestOptions = {}): Promise<Response> {
  const controller = new AbortController();
  const timer = timeoutMs ? setTimeout(() => controller.abort(), timeoutMs) : undefined;
  const callerSignal = options.signal;
  if (callerSignal) {
    if (callerSignal.aborted) controller.abort();
    else callerSignal.addEventListener("abort", () => controller.abort(), { once: true });
  }
  const init: RequestInit = { ...options, signal: controller.signal };
  if (json !== undefined) {
    init.body = JSON.stringify(json);
    init.headers = { "Content-Type": "application/json", ...(options.headers || {}) };
  }
  try {
    return await fetch(url, init);
  } catch (error) {
    if ((error as Error)?.name === "AbortError") {
      if (callerSignal?.aborted) throw error;
      throw new Error("Request timed out. Please try again.");
    }
    throw error;
  } finally {
    clearTimeout(timer);
  }
}

/** Send a request and throw an HttpError with the server's explanation when it fails. */
export async function request(url: string, options: RequestOptions = {}): Promise<Response> {
  const response = await send(url, options);
  if (!response.ok) {
    throw new HttpError(await responseErrorMessage(response, options.failure), response.status);
  }
  return response;
}

export async function getJson<T>(url: string, options: RequestOptions = {}): Promise<T> {
  return (await request(url, options)).json() as Promise<T>;
}

export async function sendJson<T>(url: string, method: string, body?: unknown, options: RequestOptions = {}): Promise<T> {
  const response = await request(url, { ...options, method, json: body });
  if (response.status === 204) return undefined as T;
  const text = await response.text();
  return (text ? JSON.parse(text) : undefined) as T;
}

export function isAbort(error: unknown): boolean {
  return (error as Error)?.name === "AbortError";
}

/** Build a query string, skipping empty values and repeating array values. */
export function query(params: Record<string, unknown>): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value === undefined || value === null || value === "") continue;
    if (Array.isArray(value)) value.forEach((item) => search.append(key, String(item)));
    else search.set(key, String(value));
  }
  const text = search.toString();
  return text ? "?" + text : "";
}
