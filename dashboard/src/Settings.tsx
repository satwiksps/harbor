import { useState } from "react";
import type { FormEvent } from "react";
import { Trash2 } from "lucide-react";
import { api, date, errorMessage } from "./api";
import type { AlertChannel, Health, User } from "./api";
import { ThemeSwitch } from "./Shell";
import {
  CopyButton,
  ErrorBox,
  Modal,
  PageHead,
  Spinner,
  useResource,
} from "./ui";

export function SettingsPage({
  user,
  health,
  notify,
}: {
  user: User;
  health?: Health;
  notify: (message: string) => void;
}) {
  const [changing, setChanging] = useState(false);
  return (
    <>
      <PageHead title="Settings" />
      <section className="sheet" aria-labelledby="account">
        <div className="sheet-head">
          <h2 id="account">You</h2>
        </div>
        <div className="setting">
          <div>
            <strong>{user.name}</strong>
            <p>
              {user.email}, {user.role === "admin" ? "administrator" : "member"}
            </p>
          </div>
          <button
            className="button secondary small"
            onClick={() => setChanging(true)}
          >
            Change password
          </button>
        </div>
        <div className="setting">
          <div>
            <strong>Theme</strong>
            <p>For this browser. Device follows your system.</p>
          </div>
          <ThemeSwitch />
        </div>
      </section>
      {user.role === "admin" && (
        <>
          <Alerts notify={notify} />
          <section className="sheet" aria-labelledby="assistant-setting">
            <div className="sheet-head">
              <h2 id="assistant-setting">Assistant</h2>
            </div>
            <div className="setting">
              <p>
                {health?.chat_configured
                  ? "The built-in assistant is on. It uses Google Gemini, so what people ask and what the tools answer goes to Google."
                  : "The built-in assistant is off. Set GEMINI_API_KEY on the server to turn it on. Other AI clients work without it."}
              </p>
            </div>
          </section>
        </>
      )}
      {changing && (
        <PasswordForm
          onClose={() => setChanging(false)}
          onSaved={() => {
            setChanging(false);
            notify("Password changed. Other browsers were signed out.");
          }}
        />
      )}
    </>
  );
}

function PasswordForm({
  onClose,
  onSaved,
}: {
  onClose: () => void;
  onSaved: () => void;
}) {
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  return (
    <Modal title="Change password" busy={busy} onClose={onClose}>
      <form
        onSubmit={async (event: FormEvent) => {
          event.preventDefault();
          if (busy) return;
          setBusy(true);
          setError("");
          try {
            await api("/auth/password", {
              method: "POST",
              body: { current, new: next },
            });
            onSaved();
          } catch (e) {
            setError(errorMessage(e));
            setBusy(false);
          }
        }}
      >
        <label>
          Current password
          <input
            type="password"
            required
            disabled={busy}
            autoComplete="current-password"
            value={current}
            onChange={(e) => setCurrent(e.target.value)}
          />
        </label>
        <label>
          New password
          <input
            type="password"
            required
            minLength={12}
            maxLength={128}
            disabled={busy}
            autoComplete="new-password"
            value={next}
            onChange={(e) => setNext(e.target.value)}
          />
          <span className="field-hint">
            Use at least 12 characters. Every other browser is signed out. Keys
            and connected apps keep working.
          </span>
        </label>
        {error && <ErrorBox message={error} />}
        <div className="modal-actions">
          <button
            type="button"
            className="button secondary"
            disabled={busy}
            onClick={onClose}
          >
            Cancel
          </button>
          <button className="button primary" disabled={busy}>
            {busy ? <Spinner label="Saving" /> : "Change password"}
          </button>
        </div>
      </form>
    </Modal>
  );
}

const KINDS = { slack: "Slack", webhook: "Webhook", email: "Email" } as const;

function Alerts({ notify }: { notify: (message: string) => void }) {
  const alerts = useResource<{
    email_ready: boolean;
    channels: AlertChannel[];
  }>("/alerts");
  const [adding, setAdding] = useState(false);
  const [secret, setSecret] = useState("");
  const [busy, setBusy] = useState("");
  const [problem, setProblem] = useState("");
  async function act(id: string, work: () => Promise<unknown>, done: string) {
    if (busy) return;
    setBusy(id);
    setProblem("");
    try {
      await work();
      notify(done);
    } catch (e) {
      setProblem(errorMessage(e));
    } finally {
      await alerts.refresh();
      setBusy("");
    }
  }
  return (
    <section className="sheet" aria-labelledby="alerts">
      <div className="sheet-head">
        <div>
          <h2 id="alerts">Alerts</h2>
          <p>Hear about changes that wait for approval, wherever you are.</p>
        </div>
        <button
          className="button secondary small"
          onClick={() => setAdding(true)}
        >
          Add alert
        </button>
      </div>
      {problem && <ErrorBox message={problem} />}
      {alerts.error && (
        <ErrorBox message={alerts.error} retry={alerts.refresh} />
      )}
      {alerts.data?.channels.length === 0 && (
        <p className="sheet-body muted">
          No alerts yet. Requests only show up in Approvals.
        </p>
      )}
      <ul className="alert-list">
        {alerts.data?.channels.map((channel) => (
          <li key={channel.id}>
            <div>
              <strong>{channel.name}</strong>
              <p>
                {KINDS[channel.kind]}, {channel.target}
                {channel.last_sent_at &&
                  `, last sent ${date(channel.last_sent_at)}`}
              </p>
              {channel.last_error && (
                <p className="alert-error">{channel.last_error}</p>
              )}
            </div>
            <div className="rule-actions">
              <button
                className="text-button"
                disabled={!!busy}
                onClick={() =>
                  void act(
                    channel.id,
                    () => api(`/alerts/${channel.id}/test`, { method: "POST" }),
                    "Test message sent.",
                  )
                }
              >
                {busy === channel.id ? (
                  <Spinner label="Working" />
                ) : (
                  "Send test"
                )}
              </button>
              <button
                className={`switch-label ${channel.enabled ? "is-on" : ""}`}
                role="switch"
                aria-checked={channel.enabled}
                aria-label={`Use ${channel.name}`}
                disabled={!!busy}
                onClick={() =>
                  void act(
                    channel.id,
                    () =>
                      api(`/alerts/${channel.id}`, {
                        method: "PATCH",
                        body: { enabled: !channel.enabled },
                      }),
                    `${channel.name} ${channel.enabled ? "paused" : "is on"}.`,
                  )
                }
              >
                <span className="switch-track">
                  <span />
                </span>
                {channel.enabled ? "On" : "Paused"}
              </button>
              <button
                className="icon-button"
                aria-label={`Remove ${channel.name}`}
                title="Remove"
                disabled={!!busy}
                onClick={() =>
                  void act(
                    channel.id,
                    () => api(`/alerts/${channel.id}`, { method: "DELETE" }),
                    "Alert removed.",
                  )
                }
              >
                <Trash2 size={16} />
              </button>
            </div>
          </li>
        ))}
      </ul>
      {adding && (
        <AlertForm
          emailReady={!!alerts.data?.email_ready}
          onClose={() => setAdding(false)}
          onSaved={async (created) => {
            setAdding(false);
            setSecret(created ?? "");
            await alerts.refresh();
            notify("Alert added. Send a test to check it.");
          }}
        />
      )}
      {secret && (
        <Modal title="Signing secret" onClose={() => setSecret("")}>
          <p>
            Your receiver can use this to check that a message came from Reeve.
            It is shown once.
          </p>
          <pre tabIndex={0}>{secret}</pre>
          <div className="modal-actions">
            <CopyButton value={secret} label="Copy secret" />
            <button className="button primary" onClick={() => setSecret("")}>
              Done
            </button>
          </div>
        </Modal>
      )}
    </section>
  );
}

function AlertForm({
  emailReady,
  onClose,
  onSaved,
}: {
  emailReady: boolean;
  onClose: () => void;
  onSaved: (secret: string | null) => Promise<void>;
}) {
  const [kind, setKind] = useState<AlertChannel["kind"]>("slack");
  const [name, setName] = useState("");
  const [target, setTarget] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const email = kind === "email";
  return (
    <Modal title="Add an alert" busy={busy} onClose={onClose}>
      <form
        onSubmit={async (event: FormEvent) => {
          event.preventDefault();
          if (busy) return;
          setBusy(true);
          setError("");
          try {
            const created = await api<{ secret: string | null }>("/alerts", {
              method: "POST",
              body: {
                kind,
                name: name.trim() || KINDS[kind],
                ...(email ? { email: target } : { url: target }),
              },
            });
            await onSaved(created.secret);
          } catch (e) {
            setError(errorMessage(e));
            setBusy(false);
          }
        }}
      >
        <label>
          Send to
          <select
            disabled={busy}
            value={kind}
            onChange={(e) => {
              setKind(e.target.value as AlertChannel["kind"]);
              setTarget("");
            }}
          >
            <option value="slack">Slack</option>
            <option value="email">Email</option>
            <option value="webhook">Another service (webhook)</option>
          </select>
        </label>
        {email && !emailReady && (
          <p className="field-hint">
            Email needs a mail server first. Set REEVE_SMTP_URL and
            REEVE_EMAIL_FROM.
          </p>
        )}
        <label>
          {email ? "Email address" : "Address"}
          <input
            required
            type={email ? "email" : "url"}
            disabled={busy}
            maxLength={2048}
            autoComplete="off"
            value={target}
            onChange={(e) => setTarget(e.target.value)}
            placeholder={
              email
                ? "team@example.com"
                : kind === "slack"
                  ? "https://hooks.slack.com/services/..."
                  : "https://example.com/reeve"
            }
          />
          {kind === "slack" && (
            <span className="field-hint">
              Create an incoming webhook for your channel in Slack, and paste
              its address.
            </span>
          )}
        </label>
        <label>
          Name (optional)
          <input
            disabled={busy}
            maxLength={100}
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="Store team"
          />
        </label>
        {error && <ErrorBox message={error} />}
        <div className="modal-actions">
          <button
            type="button"
            className="button secondary"
            disabled={busy}
            onClick={onClose}
          >
            Cancel
          </button>
          <button className="button primary" disabled={busy}>
            {busy ? <Spinner label="Saving" /> : "Add alert"}
          </button>
        </div>
      </form>
    </Modal>
  );
}
