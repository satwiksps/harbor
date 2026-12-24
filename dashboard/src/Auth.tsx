import { useState } from "react";
import type { FormEvent, ReactNode } from "react";
import { api, errorMessage } from "./api";
import type { AuthResponse, Role } from "./api";
import { ErrorBox, Mark, Spinner, useResource } from "./ui";

export function authResponse(value: unknown): AuthResponse {
  if (value && typeof value === "object") {
    const response = value as Partial<AuthResponse>;
    const user = response.user;
    if (
      typeof response.csrf_token === "string" &&
      response.csrf_token &&
      user &&
      typeof user === "object" &&
      ((typeof user.id === "string" && user.id) ||
        (typeof user.id === "number" && Number.isFinite(user.id))) &&
      typeof user.name === "string" &&
      user.name.trim() &&
      typeof user.email === "string" &&
      user.email &&
      (user.role === "admin" || user.role === "member")
    )
      return response as AuthResponse;
  }
  throw new Error(
    "The workspace returned an invalid sign-in response. Please try again.",
  );
}

/** The frame around everything that happens before someone is in the workspace. */
export function AuthLayout({ children }: { children: ReactNode }) {
  return (
    <main className="door">
      <p className="door-brand">
        <Mark />
        Reeve
      </p>
      {children}
    </main>
  );
}

export function Login({
  error: initialError,
  retryAuth,
  switchingAccount = false,
  connecting = false,
  onLogin,
}: {
  error: string;
  retryAuth: () => Promise<void>;
  switchingAccount?: boolean;
  connecting?: boolean;
  onLogin: (auth: AuthResponse) => void;
}) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function submit(e: FormEvent) {
    e.preventDefault();
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      onLogin(
        authResponse(
          await api<unknown>("/auth/login", {
            method: "POST",
            body: { email, password },
          }),
        ),
      );
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <AuthLayout>
      <form className="sheet door-card" onSubmit={submit}>
        <h1>Sign in</h1>
        <p className="muted">
          {switchingAccount
            ? "Sign in with the account you want to use in this browser. Other open tabs switch to it too."
            : connecting
              ? "An app wants to use your team's tools. Sign in first, then decide."
              : "No account yet? Ask an administrator for an invitation."}
        </p>
        {(error || initialError) && (
          <ErrorBox
            message={error || initialError}
            retry={!error && !busy ? retryAuth : undefined}
          />
        )}
        <label>
          Email address
          <input
            type="email"
            required
            autoComplete="username"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            placeholder="you@company.com"
            autoFocus
          />
        </label>
        <label>
          Password
          <input
            type="password"
            required
            autoComplete="current-password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            placeholder="Enter your password"
          />
        </label>
        <button className="button primary full" disabled={busy}>
          {busy ? <Spinner label="Signing in" /> : "Sign in"}
        </button>
      </form>
    </AuthLayout>
  );
}

export function InviteAcceptance({
  token,
  onAccepted,
}: {
  token: string;
  onAccepted: (auth: AuthResponse) => void;
}) {
  const invite = useResource<{ email: string; role: Role; expires_at: string }>(
    `/invites/${encodeURIComponent(token)}`,
  );
  const [name, setName] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function submit(e: FormEvent) {
    e.preventDefault();
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      const response = authResponse(
        await api<unknown>("/auth/accept-invite", {
          method: "POST",
          body: { token, name: name.trim(), password },
        }),
      );
      setPassword("");
      onAccepted(response);
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <AuthLayout>
      <form className="sheet door-card" onSubmit={submit}>
        <h1>Join your team</h1>
        {invite.loading && <Spinner label="Checking invitation" />}
        {invite.error && (
          <ErrorBox message={invite.error} retry={invite.refresh} />
        )}{" "}
        {invite.data && (
          <>
            <p className="muted">
              You have been invited as{" "}
              {invite.data.role === "admin"
                ? "an administrator"
                : "a team member"}
              .
            </p>
            <p className="notice">
              Accepting signs you in as {invite.data.email} in this browser,
              including other open workspace tabs.
            </p>
            <label>
              Email address
              <input type="email" value={invite.data.email} disabled />
            </label>
            <label>
              Your name
              <input
                required
                minLength={2}
                maxLength={100}
                autoComplete="name"
                value={name}
                onChange={(e) => setName(e.target.value)}
                autoFocus
              />
            </label>
            <label>
              Create a password
              <input
                type="password"
                required
                minLength={12}
                maxLength={128}
                autoComplete="new-password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
              />
              <span className="field-hint">Use at least 12 characters.</span>
            </label>
            {error && <ErrorBox message={error} />}
            <button className="button primary full" disabled={busy}>
              {busy ? (
                <Spinner label="Creating account" />
              ) : (
                "Accept invitation"
              )}
            </button>
          </>
        )}
        <p className="door-other">
          Already joined? <a href="/login">Sign in to your account</a>
        </p>
      </form>
    </AuthLayout>
  );
}

export function Setup({ onDone }: { onDone: (auth: AuthResponse) => void }) {
  // The link in the server log carries the code in its fragment, which browsers never send.
  const [code, setCode] = useState(() =>
    location.pathname === "/setup" ? location.hash.slice(1) : "",
  );
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [linked] = useState(!!code);
  async function submit(e: FormEvent) {
    e.preventDefault();
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      const response = authResponse(
        await api<unknown>("/setup", {
          method: "POST",
          body: { code, name: name.trim(), email: email.trim(), password },
        }),
      );
      setPassword("");
      onDone(response);
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <AuthLayout>
      <form className="sheet door-card" onSubmit={submit}>
        <h1>Set up Reeve</h1>
        <p className="muted">
          Create the first account. It connects stores, invites people and
          decides what AI clients may do.
        </p>
        {error && <ErrorBox message={error} />}
        <label>
          Setup code
          <input
            required
            autoComplete="off"
            spellCheck={false}
            value={code}
            onChange={(e) => setCode(e.target.value)}
            placeholder="xxxxx-xxxxx-xxxxx-xxxxx"
            autoFocus={!linked}
          />
          <span className="field-hint">
            Reeve prints it in the server log when it starts.
          </span>
        </label>
        <label>
          Your name
          <input
            required
            maxLength={100}
            autoComplete="name"
            value={name}
            onChange={(e) => setName(e.target.value)}
            autoFocus={linked}
          />
        </label>
        <label>
          Email address
          <input
            type="email"
            required
            autoComplete="username"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            placeholder="you@company.com"
          />
        </label>
        <label>
          Create a password
          <input
            type="password"
            required
            minLength={12}
            maxLength={128}
            autoComplete="new-password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
          <span className="field-hint">Use at least 12 characters.</span>
        </label>
        <button className="button primary full" disabled={busy}>
          {busy ? <Spinner label="Creating account" /> : "Finish setup"}
        </button>
      </form>
    </AuthLayout>
  );
}
