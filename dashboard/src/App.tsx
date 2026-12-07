import { useCallback, useEffect, useRef, useState } from "react";
import {
  Activity,
  ArrowUpRight,
  CircleHelp,
  LogOut,
  Menu,
  MessageSquare,
  Network,
  Scale,
  ShieldCheck,
  Store,
  Users,
  X,
} from "lucide-react";
import {
  api,
  ApiError,
  errorMessage,
  getSessionVersion,
  healthy,
  setCsrf,
} from "./api";
import type {
  Approval,
  AuthResponse,
  Health,
  Page as PageOf,
  Server,
  User,
} from "./api";
import { Badge, ErrorBox, Logo, Spinner, Toast, useResource } from "./ui";
import { authResponse, InviteAcceptance, Login, Setup } from "./Auth";
import { Approvals } from "./Approvals";
import { Chat } from "./Chat";
import { Connect, ConnectProblem } from "./Connect";
import { Connections } from "./Connections";
import { Rules } from "./Rules";
import { Team } from "./Team";
import { AuditPage } from "./Audit";

type Page =
  | "chat"
  | "approvals"
  | "connections"
  | "rules"
  | "team"
  | "audit";
const sessionChangeKey = "reeve:session-change";
function announceSessionChange() {
  try {
    localStorage.setItem(sessionChangeKey, crypto.randomUUID());
  } catch {
    // Focus refresh still checks the current cookie when storage is unavailable.
  }
}
const nav = [
  { id: "chat", title: "Chat", icon: MessageSquare },
  { id: "approvals", title: "Approvals", icon: ShieldCheck },
  { id: "connections", title: "Connections", icon: Network },
  { id: "rules", title: "Rules", icon: Scale },
  { id: "team", title: "Team & keys", icon: Users },
  { id: "audit", title: "Activity", icon: Activity },
] as const;
function currentPage(): Page {
  // Alerts link to one request, as in #approvals/its-id.
  const hash = location.hash.slice(1).split("/")[0];
  return nav.some((n) => n.id === hash) ? (hash as Page) : "chat";
}
export function App() {
  const [auth, setAuth] = useState<AuthResponse | null>();
  const [authError, setAuthError] = useState("");
  const [setupRequired, setSetupRequired] = useState(false);
  const [page, setPage] = useState<Page>(currentPage);
  const [toast, setToast] = useState<{
    message: string;
    error?: boolean;
  } | null>(null);
  const [mobile, setMobile] = useState(false);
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
    setPage("chat");
    setMobile(false);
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
      setMobile(false);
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
  useEffect(() => {
    const fn = () => {
      setPage(currentPage());
      setMobile(false);
    };
    window.addEventListener("hashchange", fn);
    return () => window.removeEventListener("hashchange", fn);
  }, []);
  if (isInvite)
    return (
      <InviteAcceptance token={acceptToken!} onAccepted={enterWorkspace} />
    );
  if (connectId === "invalid") return <ConnectProblem />;
  if (auth === undefined && !isSignIn)
    return (
      <div className="boot-screen">
        <Logo />
        <Spinner label="Opening your workspace" />
      </div>
    );
  if (!auth && setupRequired)
    return (
      <Setup
        onDone={(response) => {
          enterWorkspace(response);
          setSetupRequired(false);
          history.replaceState({}, "", "/#connections");
          setPage("connections");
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
      page={page}
      mobile={mobile}
      setMobile={setMobile}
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
  page,
  mobile,
  setMobile,
  notify,
  onLogout,
  children,
}: {
  user: User;
  authError: string;
  retryAuth: () => Promise<void>;
  page: Page;
  mobile: boolean;
  setMobile: (v: boolean) => void;
  notify: (v: string) => void;
  onLogout: () => Promise<void>;
  children: React.ReactNode;
}) {
  const health = useResource<Health>("/health");
  const servers = useResource<Server[]>("/servers");
  const approvals = useResource<PageOf<Approval>>("/approvals?limit=1");
  const sidebar = useRef<HTMLElement>(null);
  const navigationTrigger = useRef<HTMLButtonElement>(null);
  const signingOut = useRef(false);
  const [logoutBusy, setLogoutBusy] = useState(false);
  useEffect(() => {
    if (!mobile) return;
    const desktop = window.matchMedia("(min-width: 761px)");
    const onResize = () => {
      if (desktop.matches) setMobile(false);
    };
    const node = sidebar.current;
    node?.querySelector<HTMLButtonElement>("button")?.focus();
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        event.preventDefault();
        setMobile(false);
      } else if (event.key === "Tab" && node) {
        const focusable = Array.from(
          node.querySelectorAll<HTMLElement>(
            'a[href], button:not([disabled]), [tabindex="0"]',
          ),
        ).filter((element) => element.getClientRects().length > 0);
        const first = focusable[0];
        const last = focusable[focusable.length - 1];
        if (event.shiftKey && document.activeElement === first) {
          event.preventDefault();
          last?.focus();
        } else if (!event.shiftKey && document.activeElement === last) {
          event.preventDefault();
          first?.focus();
        }
      }
    };
    onResize();
    desktop.addEventListener("change", onResize);
    node?.addEventListener("keydown", onKey);
    return () => {
      desktop.removeEventListener("change", onResize);
      node?.removeEventListener("keydown", onKey);
      if (navigationTrigger.current?.getClientRects().length)
        navigationTrigger.current.focus();
      else document.getElementById("main")?.focus();
    };
  }, [mobile, setMobile]);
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
  const active = servers.data?.filter(healthy).length ?? 0;
  const enabled = servers.data?.filter((s) => s.enabled).length ?? 0;
  return (
    <div className="workspace">
      <a
        className="skip-link"
        href="#main"
        onClick={(event) => {
          event.preventDefault();
          document.getElementById("main")?.focus();
        }}
      >
        Skip to content
      </a>
      <aside
        ref={sidebar}
        className={`sidebar ${mobile ? "is-open" : ""}`}
        role={mobile ? "dialog" : undefined}
        aria-modal={mobile || undefined}
        aria-label={mobile ? "Workspace navigation" : undefined}
      >
        <div className="sidebar-brand">
          <Logo />
          <button
            className="icon-button mobile-only"
            aria-label="Close navigation"
            onClick={() => setMobile(false)}
          >
            <X size={20} />
          </button>
        </div>
        <p className="nav-label">YOUR WORKSPACE</p>
        <nav aria-label="Main navigation">
          {nav.map((item) => (
            <a
              key={item.id}
              className={`nav-item ${page === item.id ? "active" : ""}`}
              href={`#${item.id}`}
              aria-current={page === item.id ? "page" : undefined}
              onClick={() => setMobile(false)}
            >
              <item.icon size={19} />
              {item.id === "team" && user.role !== "admin"
                ? "My API keys"
                : item.title}
              {item.id === "approvals" && !!approvals.data?.total && (
                <span className="nav-count is-urgent">
                  {approvals.data.total}
                  <span className="sr-only"> waiting</span>
                </span>
              )}
              {item.id === "connections" && servers.data && (
                <span className="nav-count">{servers.data.length}</span>
              )}
            </a>
          ))}
        </nav>
        <div className="sidebar-bottom">
          <a
            className="sidebar-help"
            href="https://docs.harbor.satwiksps.site/user-guide/"
            target="_blank"
            rel="noreferrer"
          >
            <CircleHelp size={17} />
            Console guide
            <ArrowUpRight size={14} />
          </a>
          <div className="gateway-card">
            <span className="small-label">GATEWAY STATUS</span>
            <div>
              <span
                className={`status-dot ${servers.error ? "is-warning" : active === enabled && enabled > 0 ? "is-good" : "is-warning"}`}
              />
              <strong>
                {servers.error
                  ? "Status unavailable"
                  : servers.data
                    ? `${active} of ${enabled} connected`
                    : "Checking connections"}
              </strong>
            </div>
            <a href="#connections" onClick={() => setMobile(false)}>
              {user.role === "admin"
                ? "Manage connections"
                : "View connections"}{" "}
              <ArrowUpRight size={14} />
            </a>
          </div>
          <div className="sidebar-note">
            <ShieldCheck size={16} />
            <span>Changes follow your team's rules.</span>
          </div>
          <div className="user-profile">
            <span className="avatar">
              {user.name.slice(0, 1).toUpperCase()}
            </span>
            <span>
              <strong>{user.name}</strong>
              <span className="profile-email" title={user.email}>
                {user.email}
              </span>
              <span>
                {user.role === "admin" ? "Administrator" : "Team member"}
              </span>
            </span>
            <button
              className="icon-button"
              onClick={async () => {
                if (signingOut.current) return;
                signingOut.current = true;
                setLogoutBusy(true);
                try {
                  await onLogout();
                } finally {
                  signingOut.current = false;
                  setLogoutBusy(false);
                }
              }}
              disabled={logoutBusy}
              title={`Sign out of ${user.email}`}
              aria-label="Sign out"
            >
              <LogOut size={18} />
            </button>
          </div>
        </div>
      </aside>
      {mobile && (
        <button
          className="sidebar-overlay"
          aria-label="Close navigation backdrop"
          onClick={() => setMobile(false)}
        />
      )}
      <div className="main-shell" inert={mobile}>
        <header className="topbar">
          <div className="breadcrumb">
            <button
              className="icon-button mobile-only"
              ref={navigationTrigger}
              aria-label="Open navigation"
              aria-expanded={mobile}
              onClick={() => setMobile(true)}
            >
              <Menu size={20} />
            </button>
            <span>Workspace</span>
            <span className="breadcrumb-divider">/</span>
            <strong>
              {page === "team" && user.role !== "admin"
                ? "My API keys"
                : nav.find((n) => n.id === page)?.title}
            </strong>
          </div>
          <div className="topbar-actions">
            <Badge tone={user.role === "admin" ? "neutral" : "muted-badge"}>
              {user.role === "admin" ? "Admin access" : "Member access"}
            </Badge>
            {health.data?.store_url && (
              <a
                className="button secondary small"
                aria-label="Open store"
                href={health.data.store_url}
                target="_blank"
                rel="noreferrer"
              >
                <Store size={15} />
                <span>Open store</span>
                <ArrowUpRight size={14} />
              </a>
            )}
          </div>
        </header>
        <main
          id="main"
          tabIndex={-1}
          className={
            page === "chat" ? "main-content chat-main" : "main-content"
          }
        >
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
          <div hidden={page !== "chat"} className="chat-container">
            <Chat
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
            <Rules user={user} servers={servers.data ?? []} notify={notify} />
          )}
          {page === "connections" && (
            <Connections
              user={user}
              servers={servers.data}
              loading={servers.loading}
              error={servers.error}
              refresh={servers.refresh}
              notify={notify}
            />
          )}
          {page === "team" && (
            <Team user={user} health={health.data} notify={notify} />
          )}
          {page === "audit" && (
            <AuditPage user={user} servers={servers.data ?? []} />
          )}
        </main>
      </div>
      {children}
    </div>
  );
}
