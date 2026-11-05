export type Role = "admin" | "member";
export interface User {
  id: number | string;
  email: string;
  name: string;
  role: Role;
}
export interface AuthResponse {
  user: User;
  csrf_token: string;
}
export interface Health {
  status: string;
  chat_configured: boolean;
  store_url: string;
  gateway_url: string;
  app_sign_in?: boolean;
}
export interface Tool {
  name: string;
  description?: string;
  inputSchema: Record<string, unknown>;
  permission?: string;
  changes?: boolean;
  personal?: boolean;
}
export interface Server {
  id: number | string;
  name: string;
  slug: string;
  kind?: "mcp" | "woocommerce";
  store?: { name: string; currency: string; timezone: string } | null;
  url: string;
  enabled: boolean;
  status: string;
  last_error?: string;
  last_checked_at?: string;
  auth_type?: string;
  header_name?: string;
  tools: Tool[];
}
export interface Member extends User {
  created_at: string;
  active: boolean;
}
export interface ApiKey {
  id: number | string;
  name: string;
  prefix: string;
  user_id: number | string;
  created_at: string;
  expires_at?: string | null;
  last_used_at?: string;
  revoked_at?: string;
  /** An app is an AI client that someone signed in to. It has no key to copy. */
  kind?: "key" | "app";
  read_only?: boolean;
}
export interface ConnectRequest {
  client_name: string;
  verified_host: string | null;
  sends_to: string;
  local: boolean;
}
export interface Invite {
  id: number | string;
  email: string;
  role: Role;
  expires_at: string;
  accepted_at?: string;
}
export interface Audit {
  id: number | string;
  user_id: number | string;
  user_name: string;
  user_email: string;
  server_name: string;
  tool_name: string;
  timestamp: string;
  duration_ms: number;
  outcome: string;
  error?: string;
  rule?: string | null;
  approved_by?: string | null;
  request_id: string;
  /** The tool without its connection, and what the change was in words. */
  tool?: string | null;
  title?: string | null;
  client?: string | null;
}
export type AuditWindow = "1h" | "24h" | "7d";
export interface AuditMetrics {
  calls: number;
  completed_calls: number;
  failed_calls: number;
  failure_rate: number | null;
  latency_samples: number;
  p50_latency_ms: number | null;
  p95_latency_ms: number | null;
  outcomes: Record<string, number>;
}
export interface AuditSummary {
  window: AuditWindow;
  from: string;
  to: string;
  scope: "team" | "self";
  user_id: number | string | null;
  server_id: number | string | null;
  totals: AuditMetrics;
  servers: (AuditMetrics & {
    server_id: number | string | null;
    server_name: string;
    server_deleted: boolean;
  })[];
}
export interface ToolCall {
  name: string;
  arguments: Record<string, unknown>;
  result: unknown;
  is_error: boolean;
  duration_ms: number;
}
export interface Change {
  label: string;
  from: string | null;
  to: string | null;
}
export interface Confirmation {
  id: string;
  summary: string;
  tool_name: string;
  arguments: Record<string, unknown>;
  changes: Change[];
  notes: string[];
  version: string;
  can_approve: boolean;
}
export interface Page<T> {
  total: number;
  items: T[];
}
export interface Approval {
  id: string;
  status: string;
  title: string;
  changes: Change[];
  notes: string[];
  arguments: Record<string, unknown> | null;
  rules: string[];
  requested_by: string;
  own: boolean;
  client: string;
  server_name: string;
  tool: string;
  created_at: string;
  expires_at: string;
  decided_at: string | null;
  decided_by: string | null;
  reason: string | null;
  answer: string | null;
  version: string;
  second_person: boolean;
  can_approve: boolean;
}
export interface RecentChange {
  id: string;
  timestamp: string;
  title: string;
  user_name: string;
  client: string | null;
  outcome: string;
  rule: string | null;
  approved_by: string | null;
  error?: string | null;
}
export interface OverviewData {
  days: { date: string; changes: number; lookups: number }[];
  changes: number;
  lookups: number;
  blocked: number;
  turned_down: number;
  failed: number;
  recent: RecentChange[];
  setup?: { has_client: boolean; has_rules: boolean; has_team: boolean };
}
export interface Rule {
  id: string;
  name: string;
  effect: "allow" | "ask" | "block";
  enabled: boolean;
  connections: string[];
  tools: string[];
  people: {
    who: "everyone" | "members" | "administrators" | "only" | "except";
    ids: string[];
  };
  amount: string | null;
  daily_amount: string | null;
  currency: string | null;
  percent: string | null;
  daily_calls: number | null;
  second_person: boolean;
}
export interface RuleTrial {
  checked: number;
  matched: number;
  complete: boolean;
  examples: {
    timestamp: string;
    user_name: string;
    tool: string;
    amount: string | null;
    currency: string | null;
    percent: string | null;
    effect: Rule["effect"];
  }[];
}
export interface AlertChannel {
  id: string;
  kind: "slack" | "webhook" | "email";
  name: string;
  target: string;
  enabled: boolean;
  last_sent_at: string | null;
  last_error: string | null;
}
export interface ChatResponse {
  message: string;
  tool_calls: ToolCall[];
  confirmation?: Confirmation;
}
export interface Message {
  role: "user" | "assistant";
  content: string;
  tool_calls?: ToolCall[];
}

export function chatContext(messages: Message[]) {
  const context: { role: Message["role"]; content: string }[] = [];
  let length = 0;
  for (let index = messages.length - 1; index >= 0; index--) {
    const message = messages[index];
    if (!message.content.trim()) continue;
    // A UTF-16 slice can split an emoji and leave an invalid character in the next request.
    const content = message.content
      .slice(0, 16000)
      .replace(/[\uD800-\uDBFF]$/, "");
    if (context.length === 30 || length + content.length > 40000) break;
    context.unshift({ role: message.role, content });
    length += content.length;
  }
  while (context[0]?.role === "assistant") context.shift();
  return context;
}

let csrf = "";
let sessionVersion = 0;
export function setCsrf(value: string) {
  if (csrf !== value) sessionVersion++;
  csrf = value;
}
export function getSessionVersion() {
  return sessionVersion;
}
export class ApiError extends Error {
  constructor(
    message: string,
    public status: number,
    public retryAfterSeconds?: number,
  ) {
    super(message);
  }
}
function retryAfterSeconds(value: string | null) {
  if (!value) return undefined;
  const seconds = /^\d+(?:\.\d+)?$/.test(value.trim())
    ? Number(value)
    : (Date.parse(value) - Date.now()) / 1000;
  return Number.isFinite(seconds)
    ? Math.min(86400, Math.max(0, Math.ceil(seconds)))
    : undefined;
}
export async function api<T>(
  path: string,
  options: { method?: string; body?: unknown; signal?: AbortSignal } = {},
): Promise<T> {
  const method = options.method ?? "GET";
  const requestSession = sessionVersion;
  // Models can think for minutes, and a store on shared hosting can be slow to answer.
  const limit = path.startsWith("/chat")
    ? 180000
    : path.startsWith("/stores") || path.endsWith("/approve")
      ? 60000
      : 30000;
  const response = await fetch(`/api${path}`, {
    method,
    credentials: "include",
    signal: options.signal
      ? AbortSignal.any([options.signal, AbortSignal.timeout(limit)])
      : AbortSignal.timeout(limit),
    headers: {
      ...(options.body !== undefined
        ? { "Content-Type": "application/json" }
        : {}),
      ...(method !== "GET" && csrf ? { "X-CSRF-Token": csrf } : {}),
    },
    body: options.body === undefined ? undefined : JSON.stringify(options.body),
  });
  if (!response.ok) {
    let detail = `Request failed (${response.status}). Please try again.`;
    try {
      const json = await response.json();
      if (typeof json.detail === "string") detail = json.detail;
      else if (Array.isArray(json.detail))
        detail = json.detail.map((v: { msg: string }) => v.msg).join(". ");
    } catch {
      /* Preserve a safe HTTP error for non-JSON responses. */
    }
    if (
      response.status === 401 &&
      !path.startsWith("/auth/") &&
      requestSession === sessionVersion
    )
      window.dispatchEvent(new Event("session-expired"));
    throw new ApiError(
      detail,
      response.status,
      retryAfterSeconds(response.headers.get("Retry-After")),
    );
  }
  if (response.status === 204) return undefined as T;
  const text = await response.text();
  try {
    return JSON.parse(text) as T;
  } catch {
    throw new Error(
      "The workspace returned an unreadable response. Please try again.",
    );
  }
}
export function errorMessage(error: unknown) {
  if (error instanceof DOMException && error.name === "TimeoutError")
    return "The request timed out. Check your connection and try again.";
  if (error instanceof TypeError)
    return "Cannot reach the workspace. Check your connection and try again.";
  return error instanceof Error
    ? error.message
    : "Something went wrong. Please try again.";
}
export function day(value: string) {
  return new Date(value).toLocaleDateString(undefined, {
    day: "numeric",
    month: "short",
    year: "numeric",
  });
}
export function date(value?: string, full = false) {
  if (!value) return "Not yet";
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return "Unavailable";
  return new Intl.DateTimeFormat(
    undefined,
    full
      ? { dateStyle: "medium", timeStyle: "short" }
      : { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" },
  ).format(d);
}
export function isStore(server: Server) {
  return !!server.kind && server.kind !== "mcp";
}
export function healthy(server: Server) {
  return (
    server.enabled &&
    ["healthy", "online", "connected", "ready", "ok"].includes(
      server.status.toLowerCase(),
    )
  );
}
