import { useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";
import Markdown from "react-markdown";
import type { Components } from "react-markdown";
import remarkGfm from "remark-gfm";
import {
  ArrowDown,
  ArrowRight,
  ArrowUp,
  ChevronDown,
  CircleAlert,
  CircleCheck,
  Plus,
} from "lucide-react";
import { api, ApiError, chatContext, errorMessage, healthy } from "./api";
import type {
  ChatResponse,
  Confirmation,
  Health,
  Message,
  Server,
  User,
} from "./api";
import { Entry } from "./parts";
import { ConfirmModal, ErrorBox, Spinner } from "./ui";

const messageComponents: Components = {
  // The page has a first heading already.
  h1: ({ children }) => <h2>{children}</h2>,
  a: ({ href, title, children }) =>
    href && !href.startsWith("#") ? (
      <a href={href} title={title} target="_blank" rel="noopener noreferrer">
        {children}
      </a>
    ) : (
      <span>{children}</span>
    ),
  // Model responses can offer image links without automatically fetching remote content.
  img: ({ src, alt }) =>
    typeof src === "string" && src ? (
      <a href={src} target="_blank" rel="noopener noreferrer">
        {alt || "View image"}
      </a>
    ) : (
      <span>{alt}</span>
    ),
  table: ({ children }) => (
    <div
      className="message-table-scroll"
      role="region"
      aria-label="Assistant response table"
      tabIndex={0}
    >
      <table>{children}</table>
    </div>
  ),
  pre: ({ children }) => <pre tabIndex={0}>{children}</pre>,
};

const suggestions = [
  "Show me the products in our store, including prices and stock.",
  "What came in today?",
  "What is our return policy?",
];

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function chatResponse(value: unknown): ChatResponse {
  const invalid = () => {
    throw new Error(
      "The workspace returned an invalid chat response. Please retry.",
    );
  };
  if (!isRecord(value) || typeof value.message !== "string") return invalid();
  const calls = value.tool_calls ?? [];
  if (
    !Array.isArray(calls) ||
    calls.some(
      (call) =>
        !isRecord(call) ||
        typeof call.name !== "string" ||
        !isRecord(call.arguments) ||
        typeof call.is_error !== "boolean" ||
        typeof call.duration_ms !== "number" ||
        !Number.isFinite(call.duration_ms),
    )
  )
    return invalid();
  const confirmation = value.confirmation;
  if (
    confirmation != null &&
    (!isRecord(confirmation) ||
      typeof confirmation.id !== "string" ||
      !confirmation.id ||
      typeof confirmation.summary !== "string" ||
      typeof confirmation.tool_name !== "string" ||
      typeof confirmation.version !== "string" ||
      !Array.isArray(confirmation.changes) ||
      !Array.isArray(confirmation.notes) ||
      !isRecord(confirmation.arguments))
  )
    return invalid();
  return {
    ...value,
    tool_calls: calls,
    confirmation: confirmation ?? undefined,
  } as unknown as ChatResponse;
}

export function Assistant({
  user,
  health,
  servers,
  serversLoading,
  serversError,
  refreshServers,
}: {
  user: User;
  health?: Health;
  servers: Server[];
  serversLoading: boolean;
  serversError: string;
  refreshServers: () => Promise<void>;
}) {
  const [messages, setMessages] = useState<Message[]>([]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [failedRequest, setFailedRequest] = useState<Message[]>();
  const [recentContext, setRecentContext] = useState(false);
  const [confirmation, setConfirmation] = useState<Confirmation>();
  const [clear, setClear] = useState(false);
  const [showLatest, setShowLatest] = useState(false);
  const [retryAt, setRetryAt] = useState(0);
  const [retryRemaining, setRetryRemaining] = useState(0);
  const [pendingDecision, setPendingDecision] = useState<
    "approve" | "cancel"
  >();
  const conversation = useRef<HTMLDivElement>(null);
  const textarea = useRef<HTMLTextAreaElement>(null);
  const approvalHeading = useRef<HTMLHeadingElement>(null);
  const followConversation = useRef(true);
  const focusNewChat = useRef(false);
  const inFlight = useRef(false);
  const wasBusy = useRef(false);
  const request = useRef<AbortController | undefined>(undefined);
  useEffect(() => () => request.current?.abort(), []);
  useEffect(() => {
    if (!retryAt) return;
    const update = () => {
      const remaining = Math.max(0, Math.ceil((retryAt - Date.now()) / 1000));
      setRetryRemaining(remaining);
      if (!remaining) setRetryAt(0);
    };
    update();
    const timer = setInterval(update, 250);
    return () => clearInterval(timer);
  }, [retryAt]);
  function respectRetryAfter(error: unknown) {
    if (error instanceof ApiError && error.retryAfterSeconds) {
      setRetryAt(Date.now() + error.retryAfterSeconds * 1000);
      setRetryRemaining(Math.ceil(error.retryAfterSeconds));
    }
  }
  useEffect(() => {
    if (
      wasBusy.current &&
      !busy &&
      !confirmation &&
      textarea.current?.getClientRects().length &&
      (document.activeElement === document.body ||
        document.activeElement === textarea.current)
    )
      textarea.current.focus({ preventScroll: true });
    wasBusy.current = busy;
  }, [busy, confirmation]);
  const availableTools = (server: Server) =>
    (server.tools ?? []).filter(
      (tool) => user.role === "admin" || tool.permission === "read",
    );
  const connected = servers.filter(healthy);
  const toolCount = connected.reduce(
    (sum, server) => sum + availableTools(server).length,
    0,
  );
  useEffect(() => {
    const node = conversation.current;
    if (!node) return;
    const empty = messages.length === 0;
    if (empty || followConversation.current) {
      node.scrollTo({ top: empty ? 0 : node.scrollHeight, behavior: "auto" });
      setShowLatest(false);
    } else {
      setShowLatest(
        node.scrollHeight - node.scrollTop - node.clientHeight > 80,
      );
    }
  }, [messages, busy, confirmation]);
  useEffect(() => {
    if (confirmation && approvalHeading.current?.getClientRects().length)
      approvalHeading.current.focus({ preventScroll: true });
  }, [confirmation]);
  useEffect(() => {
    if (!clear && focusNewChat.current) {
      focusNewChat.current = false;
      textarea.current?.focus({ preventScroll: true });
    }
  }, [clear]);
  function apply(result: ChatResponse) {
    if (result.confirmation) followConversation.current = true;
    setMessages((prev) => [
      ...prev,
      {
        role: "assistant",
        content: result.message,
        tool_calls: result.tool_calls ?? [],
      },
    ]);
    setConfirmation(result.confirmation);
  }
  async function sendRequest(next: Message[]) {
    if (
      inFlight.current ||
      confirmation ||
      Date.now() < retryAt ||
      health?.chat_configured === false
    )
      return;
    inFlight.current = true;
    const controller = new AbortController();
    request.current = controller;
    const context = chatContext(next);
    setRecentContext(
      context.length < next.length ||
        next.some((message) => message.content.length > 16000),
    );
    setBusy(true);
    setError("");
    setFailedRequest(undefined);
    try {
      const result = chatResponse(
        await api<unknown>("/chat", {
          method: "POST",
          signal: controller.signal,
          body: {
            messages: context,
          },
        }),
      );
      if (!controller.signal.aborted) apply(result);
    } catch (e) {
      if (controller.signal.aborted) return;
      respectRetryAfter(e);
      setError(errorMessage(e));
      setFailedRequest(next);
    } finally {
      inFlight.current = false;
      if (!controller.signal.aborted) setBusy(false);
    }
  }
  async function send(e?: FormEvent) {
    e?.preventDefault();
    if (
      !input.trim() ||
      inFlight.current ||
      confirmation ||
      Date.now() < retryAt ||
      health?.chat_configured === false
    )
      return;
    const next: Message[] = [
      ...messages,
      { role: "user", content: input.trim() },
    ];
    followConversation.current = true;
    setMessages(next);
    setInput("");
    await sendRequest(next);
  }
  async function decide(approve: boolean) {
    if (!confirmation || inFlight.current || Date.now() < retryAt) return;
    inFlight.current = true;
    const controller = new AbortController();
    request.current = controller;
    setPendingDecision(approve ? "approve" : "cancel");
    setBusy(true);
    setError("");
    try {
      const result = chatResponse(
        await api<unknown>("/chat/confirm", {
          method: "POST",
          signal: controller.signal,
          body: {
            id: confirmation.id,
            version: confirmation.version,
            approve,
          },
        }),
      );
      if (controller.signal.aborted) return;
      setConfirmation(undefined);
      apply(result);
    } catch (e) {
      if (controller.signal.aborted) return;
      respectRetryAfter(e);
      if (e instanceof ApiError && [403, 404, 409, 410].includes(e.status)) {
        setConfirmation(undefined);
        setError(
          `${errorMessage(e)}. Check Activity before requesting this change again.`,
        );
      } else {
        setError(
          `${errorMessage(e)} Check Activity if the result of this change is uncertain.`,
        );
      }
    } finally {
      inFlight.current = false;
      if (!controller.signal.aborted) {
        setPendingDecision(undefined);
        setBusy(false);
      }
    }
  }
  const names = connected.map((server) => server.name);
  const reach =
    names.length > 2
      ? `${names.slice(0, 2).join(", ")} and ${names.length - 2} more`
      : names.join(" and ");
  const off = health?.chat_configured === false;
  return (
    <div className="assistant-view">
      <header className="assistant-head">
        <div>
          <h1>Assistant</h1>
          <p>
            {serversLoading ? (
              "Checking your tools"
            ) : toolCount ? (
              <>
                Uses {toolCount} {toolCount === 1 ? "tool" : "tools"} from{" "}
                <a href="#stores">{reach}</a>
              </>
            ) : (
              <a href="#stores">
                {servers.length
                  ? "No tools are available right now"
                  : user.role === "admin"
                    ? "Connect a store first"
                    : "No tools are connected yet"}
              </a>
            )}
          </p>
        </div>
        <button
          className="button secondary small"
          disabled={messages.length === 0 || busy || !!confirmation}
          onClick={() => setClear(true)}
        >
          <Plus size={15} aria-hidden="true" />
          New chat
        </button>
      </header>
      {off && (
        <div className="notice">
          <CircleAlert size={17} aria-hidden="true" />
          <div>
            <strong>The assistant needs a model first.</strong>
            {user.role === "admin"
              ? "Set GEMINI_API_KEY on the server to turn it on."
              : "Ask an administrator to turn it on."}{" "}
            Your other AI clients work without it.
          </div>
        </div>
      )}
      {serversError && (
        <ErrorBox
          message={`Connection status is unavailable. ${serversError}`}
          retry={refreshServers}
        />
      )}
      <div
        ref={conversation}
        className="conversation"
        role="log"
        aria-label="Conversation"
        aria-live="polite"
        onScroll={(event) => {
          const node = event.currentTarget;
          const atLatest =
            node.scrollHeight - node.scrollTop - node.clientHeight <= 80;
          followConversation.current = atLatest;
          setShowLatest(!atLatest && messages.length > 0);
        }}
      >
        {messages.length === 0 ? (
          <div className="assistant-start">
            <h2>What do you want to know?</h2>
            <p>
              {user.role === "admin"
                ? "Ask about your store, or ask for a change. Your rules decide which changes need your approval."
                : "Ask about your store. You can use the tools your team shares."}
            </p>
            <ul>
              {suggestions.map((suggestion) => (
                <li key={suggestion}>
                  <button
                    disabled={off}
                    onClick={() => {
                      setInput(suggestion);
                      textarea.current?.focus();
                    }}
                  >
                    {suggestion}
                    <ArrowRight size={16} aria-hidden="true" />
                  </button>
                </li>
              ))}
            </ul>
          </div>
        ) : (
          <div className="messages">
            {messages.map((message, i) => (
              <article key={i} className={`message ${message.role}`}>
                <span className="sr-only">
                  {message.role === "assistant" ? "Assistant:" : "You:"}
                </span>
                {message.role === "assistant" ? (
                  <div className="message-text assistant-markdown">
                    <Markdown
                      remarkPlugins={[remarkGfm]}
                      components={messageComponents}
                      skipHtml
                    >
                      {message.content}
                    </Markdown>
                  </div>
                ) : (
                  <div className="message-text">{message.content}</div>
                )}
                {message.tool_calls?.map((call, n) => (
                  <details className="tool-call" key={`${call.name}-${n}`}>
                    <summary>
                      {call.is_error ? (
                        <CircleAlert
                          size={15}
                          className="is-bad"
                          aria-label="Failed:"
                        />
                      ) : (
                        <CircleCheck
                          size={15}
                          className="is-good"
                          aria-label="Completed:"
                        />
                      )}
                      <code>{call.name}</code>
                      <span>{call.duration_ms} ms</span>
                      <ChevronDown size={14} aria-hidden="true" />
                    </summary>
                    <p>Sent</p>
                    <pre tabIndex={0}>
                      {JSON.stringify(call.arguments, null, 2)}
                    </pre>
                    <p>Received</p>
                    <pre tabIndex={0}>
                      {typeof call.result === "string"
                        ? call.result
                        : JSON.stringify(call.result, null, 2)}
                    </pre>
                  </details>
                ))}
              </article>
            ))}
          </div>
        )}
        {busy && (
          <div className="thinking">
            <Spinner
              label={
                pendingDecision === "approve"
                  ? "Making the approved change"
                  : pendingDecision === "cancel"
                    ? "Taking the change back"
                    : "Working on it"
              }
            />
          </div>
        )}
        {confirmation && (
          <section
            className="write-confirmation"
            aria-labelledby="approval-title"
          >
            <h2 id="approval-title" ref={approvalHeading} tabIndex={-1}>
              {confirmation.can_approve
                ? "Review this action"
                : "This waits for approval"}
            </h2>
            <p className="confirmation-summary">{confirmation.summary}</p>
            {!!confirmation.changes.length && (
              <dl className="figures">
                {confirmation.changes.map((change, index) => (
                  <div key={`${change.label}-${index}`}>
                    <dt>{change.label}</dt>
                    <dd>
                      <Entry change={change} />
                    </dd>
                  </div>
                ))}
              </dl>
            )}
            {confirmation.notes.map((note) => (
              <p className="approval-note" key={note}>
                {note}
              </p>
            ))}
            <p className="approval-note">
              {confirmation.can_approve
                ? "Nothing has changed yet. Approving makes this change with your access."
                : "An administrator can decide about it in Approvals. Nothing has changed yet."}
            </p>
            <footer>
              <details className="request-exact">
                <summary>
                  Exact request <ChevronDown size={14} aria-hidden="true" />
                </summary>
                <pre tabIndex={0}>
                  {confirmation.tool_name}{" "}
                  {JSON.stringify(confirmation.arguments, null, 2)}
                </pre>
              </details>
              <div className="confirmation-actions">
                <button
                  className="button secondary"
                  disabled={busy || retryRemaining > 0}
                  onClick={() => void decide(false)}
                >
                  {confirmation.can_approve ? "Cancel action" : "Take it back"}
                </button>
                {confirmation.can_approve ? (
                  <button
                    className="button primary"
                    disabled={busy || retryRemaining > 0}
                    onClick={() => void decide(true)}
                  >
                    Approve & run
                  </button>
                ) : (
                  <button
                    className="button primary"
                    disabled={busy}
                    onClick={() => setConfirmation(undefined)}
                  >
                    Keep it waiting
                  </button>
                )}
              </div>
            </footer>
          </section>
        )}
      </div>
      <div className="composer-area">
        {showLatest && (
          <button
            type="button"
            className="button secondary small jump"
            onClick={() => {
              followConversation.current = true;
              conversation.current?.scrollTo({
                top: conversation.current.scrollHeight,
                behavior: "auto",
              });
              setShowLatest(false);
              if (!confirmation && !busy)
                textarea.current?.focus({ preventScroll: true });
            }}
          >
            <ArrowDown size={15} aria-hidden="true" />
            Jump to latest
          </button>
        )}
        {error && <ErrorBox message={error} />}
        {(retryRemaining > 0 || failedRequest) && (
          <div className="composer-retry">
            {failedRequest && (
              <button
                type="button"
                className="text-button"
                disabled={busy || !!confirmation || retryRemaining > 0 || off}
                onClick={() => void sendRequest(failedRequest)}
              >
                Retry message
              </button>
            )}
            {retryRemaining > 0 && (
              <p className="field-hint">
                Try again in {retryRemaining}{" "}
                {retryRemaining === 1 ? "second" : "seconds"}. Your message will
                not be sent automatically.
              </p>
            )}
          </div>
        )}
        <form className="composer" onSubmit={send}>
          <label className="sr-only" htmlFor="chat-message">
            Message the Reeve assistant
          </label>
          <textarea
            id="chat-message"
            ref={textarea}
            value={input}
            onChange={(e) => setInput(e.target.value)}
            placeholder={
              confirmation
                ? "Decide about the change first"
                : "Ask about your store"
            }
            rows={1}
            aria-describedby="chat-composer-hint"
            maxLength={12000}
            disabled={busy || !!confirmation || off}
            onKeyDown={(e) => {
              if (
                e.key === "Enter" &&
                !e.shiftKey &&
                !e.nativeEvent.isComposing
              ) {
                e.preventDefault();
                void send();
              }
            }}
          />
          <button
            className="send-button"
            type="submit"
            disabled={
              !input.trim() ||
              busy ||
              !!confirmation ||
              retryRemaining > 0 ||
              off
            }
            aria-label="Send message"
          >
            <ArrowUp size={19} />
          </button>
        </form>
        <p className="composer-note" id="chat-composer-hint">
          {recentContext
            ? "Only recent messages are sent. Earlier messages remain visible here."
            : "It can make mistakes, so check important answers. Shift + Enter starts a new line."}
        </p>
      </div>
      {clear && (
        <ConfirmModal
          title="Start a new conversation?"
          description="This clears the conversation from this browser tab. What the assistant did stays in Activity."
          label="Start new chat"
          danger={false}
          onConfirm={async () => {
            followConversation.current = true;
            focusNewChat.current = true;
            setMessages([]);
            setError("");
            setInput("");
            setFailedRequest(undefined);
            setRecentContext(false);
          }}
          onClose={() => setClear(false)}
        />
      )}
    </div>
  );
}
