import { useCallback, useEffect, useRef, useState } from "react";
import type { ReactNode } from "react";
import { api, ApiError, errorMessage, getSessionVersion, setCsrf } from "./api";
import type {
  Approval,
  AuthResponse,
  Health,
  Page as PageOf,
  Server,
  User,
} from "./api";
import { ErrorBox, Spinner, Toast, useResource } from "./ui";
import {
  AuthLayout,
  authResponse,
  InviteAcceptance,
  Login,
  Setup,
} from "./Auth";
import { Approvals } from "./Approvals";
import { Assistant } from "./Assistant";
import { Connect, ConnectProblem } from "./Connect";
import { ClientsPage } from "./Clients";
import { Overview } from "./Overview";
import { RulesPage } from "./Rules";
import { SettingsPage } from "./Settings";
import { currentPage, pageTitle, Shell } from "./Shell";
import type { Page } from "./Shell";
import { PeoplePage } from "./People";
import { StoresPage } from "./Stores";
import { ActivityPage } from "./Activity";

const sessionChangeKey = "reeve:session-change";
function announceSessionChange() {
  try {
    localStorage.setItem(sessionChangeKey, crypto.randomUUID());
  } catch {
    // Focus refresh still checks the current cookie when storage is unavailable.
  }
}
export function App() {
  const [auth, setAuth] = useState<AuthResponse | null>();
  const [authError, setAuthError] = useState("");
  const [setupRequired, setSetupRequired] = useState(false);
  const [toast, setToast] = useState<{
    message: string;
    error?: boolean;
  } | null>(null);
  const authRequest = useRef(0);
  const currentSession = getSessionVersion();
  const closeToast = useCallback(() => setToast(null), []);
  const notify = useCallback(
    (message: string) => {
      if (currentSession === getSessionVersion()) setToast({ message });
    },
    [currentSession],
  );
  const acceptToken =
    new URLSearchParams(location.search).get("token") ??
    (location.pathname.startsWith("/invite/")
      ? location.pathname.slice("/invite/".length)
      : null);
  const isInvite = location.pathname.includes("invite") && !!acceptToken;
  const isSignIn = location.pathname === "/login";
  // An AI client sent the person here to decide about its access.
  const connectId = location.pathname.startsWith("/connect/")
    ? location.pathname.slice("/connect/".length)
    : "";
  const loadAuth = useCallback(async () => {
    const request = ++authRequest.current;
    setAuthError("");
    try {
      const response = authResponse(await api<unknown>("/auth/me"));
      if (request !== authRequest.current) return;
      setCsrf(response.csrf_token);
      setAuth(response);
    } catch (e) {
      if (request !== authRequest.current) return;
      if (e instanceof ApiError && e.status === 401) {
        // A new installation has nobody who could sign in yet.
        const required = await api<{ required?: boolean }>("/setup").then(
          (status) => status?.required === true,
          () => false,
        );
        if (request !== authRequest.current) return;
        setSetupRequired(required);
        setCsrf("");
        setAuth(null);
      } else {
        setAuth((current) => current ?? null);
        setAuthError(errorMessage(e));
      }
    }
  }, []);
  const enterWorkspace = useCallback((response: AuthResponse) => {
    authRequest.current++;
    if (!location.pathname.startsWith("/connect/"))
      history.replaceState({}, "", "/");
    setCsrf(response.csrf_token);
    setAuth(response);
    setAuthError("");
    setToast({ message: `Signed in as ${response.user.email}.` });
    announceSessionChange();
  }, []);
  useEffect(() => {
    if (isInvite || isSignIn) return;
    void loadAuth();
    const onStorage = (event: StorageEvent) => {
      if (event.key !== sessionChangeKey) return;
      setCsrf("");
      setAuth(undefined);
      setToast(null);
      void loadAuth();
    };
    const onFocus = () => void loadAuth();
    const onVisible = () => {
      if (document.visibilityState === "visible") void loadAuth();
    };
    window.addEventListener("storage", onStorage);
    window.addEventListener("focus", onFocus);
    document.addEventListener("visibilitychange", onVisible);
    const timer = setInterval(onVisible, 30000);
    return () => {
      clearInterval(timer);
      window.removeEventListener("storage", onStorage);
      window.removeEventListener("focus", onFocus);
      document.removeEventListener("visibilitychange", onVisible);
      authRequest.current++;
    };
  }, [loadAuth, isInvite, isSignIn]);
  useEffect(() => {
    const fn = () => {
      authRequest.current++;
      setAuth(null);
      setCsrf("");
      setAuthError("Your session has expired. Sign in to continue.");
    };
    window.addEventListener("session-expired", fn);
    return () => window.removeEventListener("session-expired", fn);
  }, []);
  if (isInvite)
    return (
      <InviteAcceptance token={acceptToken!} onAccepted={enterWorkspace} />
    );
  if (connectId === "invalid") return <ConnectProblem />;
  if (auth === undefined && !isSignIn)
    return (
      <AuthLayout>
        <Spinner label="Opening Reeve" />
      </AuthLayout>
    );
  if (!auth && setupRequired)
    return (
      <Setup
        onDone={(response) => {
          enterWorkspace(response);
          setSetupRequired(false);
          history.replaceState({}, "", "/#overview");
        }}
      />
    );
  if (!auth || isSignIn)
    return (
      <Login
        error={authError}
        retryAuth={loadAuth}
        switchingAccount={isSignIn}
        connecting={!!connectId}
        onLogin={enterWorkspace}
      />
    );
  async function logOut() {
    try {
      try {
        await api("/auth/logout", { method: "POST" });
      } catch (e) {
        // An expired cookie is already signed out on the server.
        if (!(e instanceof ApiError && e.status === 401)) throw e;
      }
      if (currentSession !== getSessionVersion()) return;
      authRequest.current++;
      setCsrf("");
      setAuth(null);
      setAuthError("");
      setToast(null);
      announceSessionChange();
    } catch (e) {
      if (currentSession === getSessionVersion())
        setToast({ message: errorMessage(e), error: true });
    }
  }
  const message = toast && (
    <Toast message={toast.message} error={toast.error} close={closeToast} />
  );
  if (connectId)
    return (
      <>
        <Connect
          key={`${connectId}:${auth.user.id}`}
          id={connectId}
          user={auth.user}
          onSwitchAccount={logOut}
        />
        {message}
      </>
    );
  return (
    <Workspace
      key={`${auth.user.id}:${auth.user.role}:${auth.csrf_token}`}
      user={auth.user}
      authError={authError}
      retryAuth={loadAuth}
      notify={notify}
      onLogout={logOut}
    >
      {message}
    </Workspace>
  );
}

function Workspace({
  user,
  authError,
  retryAuth,
  notify,
  onLogout,
  children,
}: {
  user: User;
  authError: string;
  retryAuth: () => Promise<void>;
  notify: (message: string) => void;
  onLogout: () => Promise<void>;
  children: ReactNode;
}) {
  const admin = user.role === "admin";
  const [page, setPage] = useState<Page>(() => currentPage(admin));
  const health = useResource<Health>("/health");
  const servers = useResource<Server[]>("/servers");
  const approvals = useResource<PageOf<Approval>>("/approvals?limit=3");
  useEffect(() => {
    const onHash = () => setPage(currentPage(admin));
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, [admin]);
  useEffect(() => {
    const timer = setInterval(() => {
      if (document.visibilityState === "visible") {
        void health.refresh();
        void servers.refresh();
      }
    }, 30000);
    const soon = setInterval(() => {
      if (document.visibilityState === "visible") void approvals.refresh();
    }, 10000);
    return () => {
      clearInterval(timer);
      clearInterval(soon);
    };
  }, [health.refresh, servers.refresh, approvals.refresh]);
  // Moving to another page is a good moment for a current number.
  useEffect(() => void approvals.refresh(), [page, approvals.refresh]);
  useEffect(() => {
    // Newer browsers return a promise here, which React would take for a clean-up.
    void window.scrollTo(0, 0);
  }, [page]);
  const waiting = approvals.data?.total ?? 0;
  useEffect(() => {
    // What waits is visible from another tab, too.
    document.title = `${waiting ? `(${waiting}) ` : ""}${pageTitle(page)} | Reeve`;
    return () => {
      document.title = "Reeve";
    };
  }, [page, waiting]);
  return (
    <>
      <Shell user={user} page={page} waiting={waiting} onLogout={onLogout}>
        {authError && (
          <ErrorBox
            message={`Could not verify your session. ${authError}`}
            retry={retryAuth}
          />
        )}
        {health.error && (
          <ErrorBox
            message={`Workspace health is unavailable. ${health.error}`}
            retry={health.refresh}
          />
        )}
        {page === "overview" && (
          <Overview
            user={user}
            servers={servers.data}
            requests={approvals.data}
          />
        )}
        {/* The conversation stays while someone looks at another page. */}
        <div hidden={page !== "assistant"} className="assistant-page">
          <Assistant
            user={user}
            health={health.data}
            servers={servers.data ?? []}
            serversLoading={servers.loading && !servers.data}
            serversError={servers.error}
            refreshServers={servers.refresh}
          />
        </div>
        {page === "approvals" && (
          <Approvals
            user={user}
            highlighted={location.hash.split("/")[1]}
            notify={notify}
            onDecided={approvals.refresh}
          />
        )}
        {page === "rules" && (
          <RulesPage user={user} servers={servers.data ?? []} notify={notify} />
        )}
        {page === "stores" && (
          <StoresPage
            user={user}
            shopUrl={health.data?.store_url}
            servers={servers.data}
            loading={servers.loading}
            error={servers.error}
            refresh={servers.refresh}
            notify={notify}
          />
        )}
        {page === "clients" && (
          <ClientsPage user={user} health={health.data} notify={notify} />
        )}
        {page === "people" && (
          <PeoplePage user={user} health={health.data} notify={notify} />
        )}
        {page === "settings" && (
          <SettingsPage user={user} health={health.data} notify={notify} />
        )}
        {page === "activity" && (
          <ActivityPage user={user} servers={servers.data ?? []} />
        )}
      </Shell>
      {children}
    </>
  );
}
