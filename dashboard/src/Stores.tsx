import { useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";
import {
  ChevronDown,
  ExternalLink,
  RefreshCw,
  Search,
  Store,
} from "lucide-react";
import { api, date, errorMessage, isStore } from "./api";
import type { Server, Tool, User } from "./api";
import { ConnectionState } from "./parts";
import { StoreForm } from "./StoreForm";
import { ConfirmModal, ErrorBox, Modal, PageHead, Spinner } from "./ui";

export function StoresPage({
  user,
  shopUrl,
  servers,
  loading,
  error,
  refresh,
  notify,
}: {
  user: User;
  /** Where customers shop, if the operator set it. */
  shopUrl?: string;
  servers?: Server[];
  loading: boolean;
  error: string;
  refresh: () => Promise<void>;
  notify: (message: string) => void;
}) {
  const [editing, setEditing] = useState<Server | "store" | "server">();
  const [deleting, setDeleting] = useState<Server>();
  const [pending, setPending] = useState<Set<string>>(new Set());
  const pendingActions = useRef(new Set<string>());
  const [actionError, setActionError] = useState("");
  const admin = user.role === "admin";
  const editedServer =
    typeof editing === "object"
      ? (servers?.find((server) => server.id === editing.id) ?? editing)
      : undefined;
  const editsStore = editedServer ? isStore(editedServer) : editing === "store";
  function beginAction(id: string) {
    if (!admin || pendingActions.current.has(id)) return false;
    pendingActions.current.add(id);
    setPending(new Set(pendingActions.current));
    return true;
  }
  function endAction(id: string) {
    pendingActions.current.delete(id);
    setPending(new Set(pendingActions.current));
  }
  async function update(server: Server, action: "refresh" | "toggle") {
    const id = String(server.id);
    if (!beginAction(id)) return;
    setActionError("");
    try {
      await api(
        `/servers/${server.id}${action === "refresh" ? "/refresh" : ""}`,
        {
          method: action === "refresh" ? "POST" : "PATCH",
          ...(action === "toggle"
            ? { body: { enabled: !server.enabled } }
            : {}),
        },
      );
      await refresh();
      notify(
        action === "refresh"
          ? `${server.name} refreshed.`
          : `${server.name} ${server.enabled ? "paused" : "enabled"}.`,
      );
    } catch (e) {
      setActionError(errorMessage(e));
      await refresh();
    } finally {
      endAction(id);
    }
  }
  const stores = servers?.filter(isStore) ?? [];
  const services = servers?.filter((server) => !isStore(server)) ?? [];
  const card = (server: Server) => (
    <ConnectionCard
      key={server.id}
      server={server}
      admin={admin}
      pending={pending.has(String(server.id))}
      refresh={refresh}
      notify={notify}
      beginAction={beginAction}
      endAction={endAction}
      onEdit={() => setEditing(server)}
      onRemove={() => setDeleting(server)}
      onUpdate={(action) => void update(server, action)}
    />
  );
  return (
    <>
      <PageHead
        title="Stores"
        description={
          admin
            ? "What AI clients can reach through Reeve, and who may use it."
            : "What you can reach through Reeve. An administrator can open more tools to you."
        }
      >
        {(admin || shopUrl) && (
          <div className="page-actions">
            {shopUrl && (
              <a
                className="button secondary"
                href={shopUrl}
                target="_blank"
                rel="noreferrer"
              >
                Open store
                <ExternalLink size={14} aria-hidden="true" />
              </a>
            )}
            {admin && (
              <>
                <button
                  className="button secondary"
                  onClick={() => setEditing("server")}
                >
                  Add MCP server
                </button>
                <button
                  className="button primary"
                  onClick={() => setEditing("store")}
                >
                  Connect a store
                </button>
              </>
            )}
          </div>
        )}
      </PageHead>
      {error && <ErrorBox message={error} retry={refresh} />}
      {actionError && <ErrorBox message={actionError} />}
      {loading && !servers ? (
        <Spinner label="Loading connections" />
      ) : servers?.length === 0 ? (
        <div className="sheet nothing">
          <Store size={26} aria-hidden="true" />
          <h2>No store yet</h2>
          <p>
            {admin
              ? "Connect your WooCommerce store, and your AI clients can look things up in it within a minute or two."
              : "Ask an administrator to connect one."}
          </p>
          {admin && (
            <button
              className="button primary"
              onClick={() => setEditing("store")}
            >
              Connect a store
            </button>
          )}
        </div>
      ) : (
        <>
          <div className="connections">{stores.map(card)}</div>
          {services.length > 0 && (
            <section className="services" aria-labelledby="services">
              <h2 id="services">Other services</h2>
              <p>MCP servers that add more tools.</p>
              <div className="connections">{services.map(card)}</div>
            </section>
          )}
        </>
      )}
      {editing && editsStore && (
        <StoreForm
          store={editedServer}
          onClose={() => setEditing(undefined)}
          onFailed={refresh}
          onSaved={async (store) => {
            setEditing(undefined);
            await refresh();
            notify(`${store.name} ${editedServer ? "saved" : "connected"}.`);
          }}
        />
      )}
      {editing && !editsStore && (
        <ServerForm
          server={editedServer}
          onClose={() => setEditing(undefined)}
          onFailed={refresh}
          onSaved={async () => {
            setEditing(undefined);
            await refresh();
            notify("Connection saved.");
          }}
        />
      )}{" "}
      {deleting && (
        <ConfirmModal
          title={`Remove ${deleting.name}?`}
          description="AI clients can no longer use it. What happened so far stays in Activity."
          label="Remove connection"
          onClose={() => setDeleting(undefined)}
          onConfirm={async () => {
            try {
              await api(`/servers/${deleting.id}`, { method: "DELETE" });
            } finally {
              await refresh();
            }
            notify("Connection removed.");
          }}
        />
      )}
    </>
  );
}

function ConnectionCard({
  server,
  admin,
  pending,
  refresh,
  notify,
  beginAction,
  endAction,
  onEdit,
  onRemove,
  onUpdate,
}: {
  server: Server;
  admin: boolean;
  pending: boolean;
  refresh: () => Promise<void>;
  notify: (message: string) => void;
  beginAction: (id: string) => boolean;
  endAction: (id: string) => void;
  onEdit: () => void;
  onRemove: () => void;
  onUpdate: (action: "refresh" | "toggle") => void;
}) {
  const count = server.tools?.length ?? 0;
  const facts = isStore(server)
    ? ["WooCommerce", server.store?.currency, server.store?.timezone]
    : ["MCP server", server.slug];
  return (
    <article className="sheet connection" aria-label={server.name}>
      <header>
        <div>
          <h2>{server.name}</h2>
          <p>{facts.filter(Boolean).join(", ")}</p>
        </div>
        <ConnectionState server={server} />
      </header>
      {server.enabled && server.last_error && (
        <p className="connection-problem">{server.last_error}</p>
      )}
      <p className="connection-address">
        <code title={server.url}>{server.url}</code>
        <span>
          {server.last_checked_at
            ? `Checked ${date(server.last_checked_at)}`
            : "Not checked yet"}
        </span>
      </p>
      <details className="connection-tools">
        <summary>
          {count} {count === 1 ? "tool" : "tools"}
          <span>{admin ? "Who may use them" : "What you may use"}</span>
          <ChevronDown size={15} aria-hidden="true" />
        </summary>
        <ToolPermissions
          key={`${server.id}:${server.url}`}
          server={server}
          admin={admin}
          refresh={refresh}
          notify={notify}
          pending={pending}
          beginAction={beginAction}
          endAction={endAction}
        />
      </details>
      {admin && (
        <footer>
          <button
            className={`switch-label ${server.enabled ? "is-on" : ""}`}
            role="switch"
            aria-checked={server.enabled}
            aria-label={`Use ${server.name}`}
            disabled={pending}
            onClick={() => onUpdate("toggle")}
          >
            <span className="switch-track">
              <span />
            </span>
            {server.enabled ? "On" : "Paused"}
          </button>
          <div>
            <button
              className="button secondary small"
              disabled={pending}
              aria-label={`Check now: ${server.name}`}
              onClick={() => onUpdate("refresh")}
            >
              <RefreshCw
                size={14}
                className={pending ? "spin" : ""}
                aria-hidden="true"
              />
              Check now
            </button>
            <button
              className="button secondary small"
              disabled={pending}
              aria-label={`Edit ${server.name}`}
              onClick={onEdit}
            >
              Edit
            </button>
            <button
              className="button secondary small"
              disabled={pending}
              aria-label={`Remove ${server.name}`}
              onClick={onRemove}
            >
              Remove
            </button>
          </div>
        </footer>
      )}
    </article>
  );
}

function ToolTraits({ tool }: { tool: Tool }) {
  if (!tool.changes && !tool.personal) return null;
  return (
    <span className="tool-traits">
      {tool.changes && <span className="tag">Makes changes</span>}
      {tool.personal && <span className="tag">Customer details</span>}
    </span>
  );
}

function ToolPermissions({
  server,
  admin,
  refresh,
  notify,
  pending,
  beginAction,
  endAction,
}: {
  server: Server;
  admin: boolean;
  refresh: () => Promise<void>;
  notify: (message: string) => void;
  pending: boolean;
  beginAction: (id: string) => boolean;
  endAction: (id: string) => void;
}) {
  const [changes, setChanges] = useState(new Map<string, string>());
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [search, setSearch] = useState("");
  const tools = server.tools ?? [];
  const store = isStore(server);
  const query = search.trim().toLowerCase();
  const visibleTools = tools.filter((tool) =>
    `${tool.name} ${tool.description ?? ""}`.toLowerCase().includes(query),
  );
  const changeCount = changes.size;
  useEffect(() => {
    setChanges(
      (previous) =>
        new Map(
          [...previous].filter(([name, permission]) => {
            const tool = server.tools?.find(
              (candidate) => candidate.name === name,
            );
            return tool && permission !== (tool.permission ?? "admin");
          }),
        ),
    );
  }, [server.tools]);
  async function save() {
    const id = String(server.id);
    if (busy || pending || !changes.size || !beginAction(id)) return;
    setBusy(true);
    setError("");
    try {
      await api(`/servers/${server.id}/tools/permissions`, {
        method: "PATCH",
        body: { permissions: Object.fromEntries(changes) },
      });
      setChanges(new Map());
      await refresh();
      notify("Tool permissions updated.");
    } catch (e) {
      setError(errorMessage(e));
      await refresh();
    } finally {
      setBusy(false);
      endAction(id);
    }
  }
  return (
    <div className="tools-body">
      <p className="tools-hint">
        {store
          ? admin
            ? "Choose who can use each tool. Your rules decide which changes ask for approval first."
            : "Tools marked Whole team are available to you."
          : admin
            ? "Read access lets the whole team use a tool that only looks things up. Write access is for administrators, and rules apply."
            : "You can use tools marked Read access. Other tools are reserved for administrators."}
      </p>
      {tools.length > 0 && (
        <div className="tools-toolbar">
          <label className="search-field">
            <span className="sr-only">Search tools in {server.name}</span>
            <Search size={16} aria-hidden="true" />
            <input
              type="search"
              placeholder="Search tools"
              value={search}
              onChange={(event) => setSearch(event.target.value)}
            />
          </label>
          <span className="tools-result-count" role="status">
            {query ? `${visibleTools.length} of ${tools.length}` : tools.length}{" "}
            {tools.length === 1 ? "tool" : "tools"}
          </span>
        </div>
      )}
      {visibleTools.length ? (
        visibleTools.map((tool) => (
          <div className="tool-row" key={tool.name}>
            <div>
              <code className="tool-name">{tool.name}</code>
              {store && <ToolTraits tool={tool} />}
              <p>
                {tool.description || "No description provided by this server."}
              </p>
              <details className="schema-details">
                <summary>What it expects</summary>
                <pre>{JSON.stringify(tool.inputSchema, null, 2)}</pre>
              </details>
            </div>
            {admin ? (
              <label>
                <span className="sr-only">Permission for {tool.name}</span>
                <select
                  aria-label={`Permission for ${tool.name}`}
                  disabled={busy || pending}
                  value={changes.get(tool.name) ?? tool.permission ?? "admin"}
                  onChange={(e) => {
                    const value = e.target.value;
                    setChanges((previous) => {
                      const next = new Map(previous);
                      if (value === (tool.permission ?? "admin"))
                        next.delete(tool.name);
                      else next.set(tool.name, value);
                      return next;
                    });
                  }}
                >
                  {!store && (
                    <option value="admin" disabled>
                      Admin only
                    </option>
                  )}
                  <option value="read">
                    {store ? "Whole team" : "Read access"}
                  </option>
                  <option value="write">
                    {store ? "Administrators" : "Write access"}
                  </option>
                </select>
              </label>
            ) : (
              <span className="tag">
                {tool.permission !== "read"
                  ? "Admin only"
                  : store
                    ? "Whole team"
                    : "Read access"}
              </span>
            )}
          </div>
        ))
      ) : tools.length ? (
        <div className="tools-empty">
          <p>No tools match this search.</p>
          <button className="text-button" onClick={() => setSearch("")}>
            Clear search
          </button>
        </div>
      ) : (
        <p className="muted">
          {admin
            ? "No tools found yet. Check the connection to look for them."
            : "No tools found yet. An administrator can check this connection."}
        </p>
      )}
      {error && <ErrorBox message={error} />}{" "}
      {changeCount > 0 && (
        <div className="tools-actions">
          <span className="tools-change-count" role="status">
            {changeCount} unsaved {changeCount === 1 ? "change" : "changes"}
          </span>
          <button
            className="button secondary small"
            disabled={busy || pending}
            onClick={() => setChanges(new Map())}
          >
            Discard changes
          </button>
          <button
            className="button primary small"
            disabled={busy || pending}
            onClick={() => void save()}
          >
            {busy ? <Spinner label="Saving" /> : "Save permissions"}
          </button>
        </div>
      )}
    </div>
  );
}

function ServerForm({
  server,
  onClose,
  onSaved,
  onFailed,
}: {
  server?: Server;
  onClose: () => void;
  onSaved: () => Promise<void>;
  onFailed: () => Promise<void>;
}) {
  const [name, setName] = useState(server?.name ?? "");
  const [slug, setSlug] = useState(server?.slug ?? "");
  const [slugTouched, setSlugTouched] = useState(false);
  const [url, setUrl] = useState(server?.url ?? "");
  const [authType, setAuthType] = useState(
    server?.auth_type ?? (server ? "" : "none"),
  );
  const [credential, setCredential] = useState("");
  const [headerName, setHeaderName] = useState(server?.header_name ?? "");
  const [clearCredential, setClearCredential] = useState(false);
  const [enabled, setEnabled] = useState(server?.enabled ?? true);
  const [busy, setBusy] = useState(false);
  const submitting = useRef(false);
  const [error, setError] = useState("");
  const previousServer = useRef(server);
  useEffect(() => {
    const previous = previousServer.current;
    previousServer.current = server;
    if (!server || !previous) return;
    // Keep untouched fields current after a background refresh or a partial
    // failure, while retaining the administrator's explicit edits.
    setName((value) => (value === previous.name ? server.name : value));
    setUrl((value) => (value === previous.url ? server.url : value));
    setEnabled((value) =>
      value === previous.enabled ? server.enabled : value,
    );
    setAuthType((value) =>
      value === previous.auth_type ? (server.auth_type ?? "") : value,
    );
    setHeaderName((value) =>
      value === (previous.header_name ?? "")
        ? (server.header_name ?? "")
        : value,
    );
    if (server.url !== previous.url) {
      setCredential("");
      setClearCredential(false);
      setError(
        "The endpoint changed while this dialog was open. Review the URL and authentication before saving.",
      );
    }
  }, [server]);
  async function submit(e: FormEvent) {
    e.preventDefault();
    if (submitting.current) return;
    submitting.current = true;
    setBusy(true);
    setError("");
    try {
      if (!name.trim()) throw new Error("Enter a connection name.");
      // Send only explicit edits. A stale dialog must not overwrite another
      // administrator's pause, endpoint, or authentication change.
      const body = {
        ...(!server || name.trim() !== server.name
          ? { name: name.trim() }
          : {}),
        ...(!server || url.trim() !== server.url ? { url: url.trim() } : {}),
        ...(!server || enabled !== server.enabled ? { enabled } : {}),
        ...(!server ? { slug } : {}),
        ...(authType && authType !== server?.auth_type
          ? { auth_type: authType }
          : {}),
        ...(authType !== "none" && credential ? { credential } : {}),
        ...(authType === "header" && headerName.trim() !== server?.header_name
          ? { header_name: headerName.trim() }
          : {}),
        ...(clearCredential ? { clear_credential: true } : {}),
      };
      if (!Object.keys(body).length) {
        onClose();
        return;
      }
      await api(server ? `/servers/${server.id}` : "/servers", {
        method: server ? "PATCH" : "POST",
        body,
      });
      await onSaved();
    } catch (e) {
      setError(errorMessage(e));
      await onFailed();
    } finally {
      submitting.current = false;
      setBusy(false);
    }
  }
  return (
    <Modal
      title={server ? "Edit connection" : "Connect an MCP server"}
      busy={busy}
      onClose={() => {
        if (!busy) onClose();
      }}
    >
      <form onSubmit={submit}>
        <p className="muted">
          Connect a Streamable HTTP endpoint. Credentials are stored securely
          and never returned to the browser.
        </p>
        <label>
          Connection name
          <input
            required
            disabled={busy}
            maxLength={100}
            value={name}
            onChange={(e) => {
              setName(e.target.value);
              if (!server && !slugTouched)
                setSlug(
                  e.target.value
                    .toLowerCase()
                    .replace(/[^a-z0-9]+/g, "-")
                    .replace(/^-|-$/g, "")
                    .slice(0, 24),
                );
            }}
            placeholder="Store policies"
            autoFocus
          />
        </label>
        <label>
          Namespace
          <input
            required
            pattern="[a-z][a-z0-9-]*"
            title="Start with a lowercase letter. Use lowercase letters, numbers, and hyphens."
            maxLength={24}
            disabled={busy || !!server}
            value={slug}
            onChange={(e) => {
              setSlugTouched(true);
              setSlug(e.target.value);
            }}
            placeholder="store-policies"
          />
          <span className="field-hint">
            A unique prefix for this server's tools. Cannot be changed later.
          </span>
        </label>
        <label>
          MCP endpoint
          <input
            required
            type="url"
            disabled={busy}
            maxLength={2048}
            value={url}
            onChange={(e) => setUrl(e.target.value)}
            placeholder="https://tools.example.com/mcp"
          />
        </label>
        <label>
          Authentication
          <select
            disabled={busy}
            value={authType}
            onChange={(e) => {
              setAuthType(e.target.value);
              setCredential("");
              setClearCredential(false);
            }}
          >
            {server && <option value="">Keep current configuration</option>}
            <option value="none">No authentication</option>
            <option value="bearer">Bearer token</option>
            <option value="header">Custom header</option>
          </select>
        </label>
        {authType === "header" && (
          <label>
            Header name
            <input
              required
              disabled={busy}
              maxLength={100}
              value={headerName}
              onChange={(e) => setHeaderName(e.target.value)}
              placeholder="X-API-Key"
            />
          </label>
        )}
        {(authType === "bearer" ||
          authType === "header" ||
          (server && authType === "")) && (
          <label>
            {server ? "Replace credential (optional)" : "Credential"}
            <input
              type="password"
              maxLength={8192}
              autoComplete="new-password"
              required={!server}
              value={credential}
              onChange={(e) => {
                setCredential(e.target.value);
                setClearCredential(false);
              }}
              placeholder={
                server
                  ? "Leave blank to keep current credential"
                  : "Enter server credential"
              }
              disabled={busy || clearCredential}
            />
          </label>
        )}
        {server && (
          <label className="checkbox-label">
            <input
              type="checkbox"
              disabled={busy}
              checked={clearCredential}
              onChange={(e) => {
                setClearCredential(e.target.checked);
                setCredential("");
              }}
            />
            Remove saved credential
          </label>
        )}
        <label className="checkbox-label">
          <input
            type="checkbox"
            disabled={busy}
            checked={enabled}
            onChange={(e) => setEnabled(e.target.checked)}
          />
          Enable this connection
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
            {busy ? (
              <Spinner label="Saving connection" />
            ) : server ? (
              "Save changes"
            ) : (
              "Connect server"
            )}
          </button>
        </div>
      </form>
    </Modal>
  );
}
