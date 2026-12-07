import { useState } from "react";
import type { FormEvent } from "react";
import {
  Activity,
  ArrowRight,
  CircleHelp,
  KeyRound,
  LockKeyhole,
  Network,
  ShieldCheck,
} from "lucide-react";
import { api, errorMessage } from "./api";
import type { AuthResponse, Role } from "./api";
import { ErrorBox, Logo, Spinner, useResource } from "./ui";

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

export function AuthLayout({ children }: { children: React.ReactNode }) {
  return (
    <div className="auth-layout">
      <div className="auth-intro">
        <Logo />
        <div className="auth-story">
          <p className="eyebrow">CONNECTED COMMERCE</p>
          <h1>
            Your store. <br />
            Your tools. <br />
            <span>One workspace.</span>
          </h1>
          <p>
            Manage WooCommerce tools, teammate access, and AI actions in one
            workspace.
          </p>
          <div className="auth-principles">
            <span>
              <Network size={18} />
              One gateway for connected tools
            </span>
            <span>
              <ShieldCheck size={18} />
              Permission to act, built in
            </span>
            <span>
              <Activity size={18} />A clear record of every action
            </span>
          </div>
        </div>
        <div className="auth-footnote">
          Open source under Apache 2.0 <span>Reeve</span>
        </div>
      </div>
      <main className="auth-form-side">
        {children}
        <p className="auth-support">
          <CircleHelp size={15} />
          Need access? Ask your workspace administrator.
        </p>
      </main>
    </div>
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
      <form className="auth-form" onSubmit={submit}>
        <div className="auth-icon">
          <LockKeyhole size={22} />
        </div>
        <p className="eyebrow">WORKSPACE SIGN IN</p>
        <h2>Welcome back.</h2>
        <p className="muted">
          {switchingAccount
            ? "Sign in with the account you want to use in this browser. Other open workspace tabs will use this account too."
            : connecting
              ? "An app wants to use your team's tools. Sign in first, then decide."
              : "Sign in to your Reeve workspace."}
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
          {busy ? (
            <Spinner label="Signing in" />
          ) : (
            <>
              Sign in <ArrowRight size={17} />
            </>
          )}
        </button>
        <p className="form-note">
          Use the email associated with your workspace invitation.
        </p>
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
      <form className="auth-form" onSubmit={submit}>
        <div className="auth-icon">
          <KeyRound size={22} />
        </div>
        <p className="eyebrow">TEAM INVITATION</p>
        <h2>Join your workspace.</h2>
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
            <p className="notice invitation-session-note">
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
                <>
                  Accept invitation
                  <ArrowRight size={17} />
                </>
              )}
            </button>
          </>
        )}
        <a className="text-button invitation-sign-in" href="/login">
          Already joined? Sign in to your account <ArrowRight size={15} />
        </a>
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
      <form className="auth-form" onSubmit={submit}>
        <div className="auth-icon">
          <KeyRound size={22} />
        </div>
        <p className="eyebrow">FIRST-TIME SETUP</p>
        <h2>Create the administrator.</h2>
        <p className="muted">
          This account connects stores, invites teammates and decides what AI
          clients may do.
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
          {busy ? (
            <Spinner label="Creating account" />
          ) : (
            <>
              Finish setup <ArrowRight size={17} />
            </>
          )}
        </button>
      </form>
    </AuthLayout>
  );
}
