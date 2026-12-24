import { useState } from "react";
import { ArrowRight, Check, PlugZap, TriangleAlert } from "lucide-react";
import { api, errorMessage } from "./api";
import type { ConnectRequest, User } from "./api";
import { AuthLayout } from "./Auth";
import { ErrorBox, Spinner, useResource } from "./ui";

/** Shown when a client sent something Reeve cannot answer, so there is nothing to decide. */
export function ConnectProblem() {
  return (
    <AuthLayout>
      <div className="auth-form">
        <div className="auth-icon">
          <TriangleAlert size={22} />
        </div>
        <p className="eyebrow">CONNECT AN APP</p>
        <h2>This app could not be connected.</h2>
        <p className="muted">
          Reeve does not know the app, or the app asked to be answered at an
          address it never registered. Remove Reeve from the app, add it again
          and sign in once more.
        </p>
        <a className="text-button" href="/">
          Open your workspace <ArrowRight size={15} />
        </a>
      </div>
    </AuthLayout>
  );
}

export function Connect({
  id,
  user,
  onSwitchAccount,
}: {
  id: string;
  user: User;
  onSwitchAccount: () => Promise<void>;
}) {
  const path = `/connect/${encodeURIComponent(id)}`;
  const request = useResource<ConnectRequest>(path);
  const [readOnly, setReadOnly] = useState(false);
  const [busy, setBusy] = useState<"approve" | "deny" | "switch">();
  const [done, setDone] = useState<"approve" | "deny">();
  const [error, setError] = useState("");
  const app = request.data;

  async function decide(approve: boolean) {
    if (busy) return;
    setBusy(approve ? "approve" : "deny");
    setError("");
    try {
      const { redirect_url } = await api<{ redirect_url: string }>(path, {
        method: "POST",
        body: { approve, read_only: approve && readOnly },
      });
      // Opening an installed app leaves this page where it is.
      setDone(approve ? "approve" : "deny");
      location.assign(redirect_url);
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setBusy(undefined);
    }
  }

  if (done && app)
    return (
      <AuthLayout>
        <div className="auth-form" role="status">
          <div className="auth-icon">
            <Check size={22} />
          </div>
          <p className="eyebrow">CONNECT AN APP</p>
          <h2>
            {done === "approve"
              ? `Returning to ${app.client_name}.`
              : "Not connected."}
          </h2>
          <p className="muted">
            {done === "approve"
              ? "You can close this page once the app says it is connected. To end its access, open Team & keys."
              : `${app.client_name} was told that you declined. You can close this page.`}
          </p>
        </div>
      </AuthLayout>
    );

  return (
    <AuthLayout>
      <div className="auth-form">
        <div className="auth-icon">
          <PlugZap size={22} />
        </div>
        <p className="eyebrow">CONNECT AN APP</p>
        {!app && !request.error && <Spinner label="Checking the request" />}
        {request.error && (
          <>
            <h2>Nothing to connect.</h2>
            <ErrorBox message={request.error} />
            <a className="text-button" href="/">
              Open your workspace <ArrowRight size={15} />
            </a>
          </>
        )}
        {app && !request.error && (
          <>
            <h2 className="connect-title">Connect {app.client_name}?</h2>
            <p className="muted">
              It will use your team's tools as {user.name} ({user.email}).
            </p>
            <dl className="connect-facts">
              <div>
                <dt>App</dt>
                <dd>
                  {app.verified_host
                    ? `Confirmed by ${app.verified_host}`
                    : "Not confirmed. Any app can choose this name."}
                </dd>
              </div>
              <div>
                <dt>Returns to</dt>
                <dd>{app.sends_to}</dd>
              </div>
            </dl>
            {(app.local || !app.verified_host) && (
              <p className="notice warning connect-warning">
                <TriangleAlert size={17} />
                <span>
                  Only continue if you just started this yourself
                  {app.local
                    ? " in an app on this device."
                    : ` and you trust ${app.sends_to}.`}
                </span>
              </p>
            )}
            {user.role === "admin" ? (
              <fieldset className="connect-choice" disabled={!!busy}>
                <legend>What may it do?</legend>
                <label>
                  <input
                    type="radio"
                    name="access"
                    checked={!readOnly}
                    onChange={() => setReadOnly(false)}
                  />
                  <span>
                    <strong>Look things up and make changes</strong>
                    Changes follow your workspace's rules.
                  </span>
                </label>
                <label>
                  <input
                    type="radio"
                    name="access"
                    checked={readOnly}
                    onChange={() => setReadOnly(true)}
                  />
                  <span>
                    <strong>Only look things up</strong>
                    It cannot see or use tools that change something.
                  </span>
                </label>
              </fieldset>
            ) : (
              <p className="muted">
                It can use the tools your administrator opened to you.
              </p>
            )}
            <p className="form-note connect-note">
              It never gets your password and cannot approve changes. You can
              disconnect it at any time.
            </p>
            {error && <ErrorBox message={error} />}
            <div className="connect-actions">
              <button
                className="button secondary"
                disabled={!!busy}
                onClick={() => void decide(false)}
              >
                {busy === "deny" ? <Spinner label="Declining" /> : "Cancel"}
              </button>
              <button
                className="button primary"
                disabled={!!busy}
                onClick={() => void decide(true)}
              >
                {busy === "approve" ? <Spinner label="Connecting" /> : "Connect"}
              </button>
            </div>
            <button
              className="text-button connect-switch"
              disabled={!!busy}
              onClick={async () => {
                setBusy("switch");
                await onSwitchAccount();
                setBusy(undefined);
              }}
            >
              Use another account
            </button>
          </>
        )}
      </div>
    </AuthLayout>
  );
}
