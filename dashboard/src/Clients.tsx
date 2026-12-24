import { useRef, useState } from "react";
import type { FormEvent } from "react";
import { CircleAlert, CircleCheck, Clock, KeyRound } from "lucide-react";
import { ApiError, api, day, errorMessage } from "./api";
import type { ApiKey, Health, Member, User } from "./api";
import {
  ConfirmModal,
  CopyButton,
  ErrorBox,
  Modal,
  PageHead,
  Spinner,
  useResource,
} from "./ui";

export function ClientsPage({
  user,
  health,
  notify,
}: {
  user: User;
  health?: Health;
  notify: (message: string) => void;
}) {
  const admin = user.role === "admin";
  const members = useResource<Member[]>(admin ? "/members" : null);
  const keys = useResource<ApiKey[]>("/keys");
  const [creating, setCreating] = useState(false);
  const [secret, setSecret] = useState("");
  const [ending, setEnding] = useState<ApiKey>();
  const [showRevoked, setShowRevoked] = useState(false);
  const address = health?.gateway_url || `${location.origin}/mcp`;
  const signIn = health?.app_sign_in !== false;
  const owners = admin ? (members.data ?? []) : undefined;
  const apps =
    keys.data?.filter((key) => key.kind === "app" && !key.revoked_at) ?? [];
  const every = keys.data?.filter((key) => key.kind !== "app") ?? [];
  const active = every.filter((key) => !key.revoked_at);
  const revoked = every.length - active.length;
  const shown = showRevoked ? every : active;
  return (
    <>
      <PageHead
        title="AI clients"
        description={
          admin
            ? "Claude, ChatGPT, Cursor and others that work with your stores. Each one acts as the person who connected it."
            : "Claude, ChatGPT, Cursor and others that work with your team's stores. Each one acts as you."
        }
      />
      <section className="sheet connect-client" aria-labelledby="connect">
        <div>
          <h2 id="connect">Connect a client</h2>
          <p>
            {signIn
              ? "Add this address in the client. It opens Reeve, where you sign in and agree."
              : "Add this address in the client, together with a key from below. Signing in from clients needs HTTPS."}{" "}
            <a
              href="https://docs.harbor.satwiksps.site/external-clients/"
              target="_blank"
              rel="noreferrer"
            >
              Steps for each client
            </a>
          </p>
        </div>
        <div className="copy-field">
          <input readOnly aria-label="Address for AI clients" value={address} />
          <CopyButton value={address} label="Copy address" />
        </div>
      </section>
      {keys.error && <ErrorBox message={keys.error} retry={keys.refresh} />}
      {keys.loading && !keys.data && <Spinner label="Loading clients" />}
      {keys.data && (signIn || apps.length > 0) && (
        <section className="sheet" aria-labelledby="apps">
          <div className="sheet-head">
            <h2 id="apps">Connected apps</h2>
          </div>
          {apps.length ? (
            <AccessList
              label="Connected apps"
              items={apps}
              owners={owners}
              onRevoke={setEnding}
            />
          ) : (
            <p className="sheet-body muted">
              {admin
                ? "Nobody has connected an app yet."
                : "You have not connected an app yet."}
            </p>
          )}
        </section>
      )}
      {keys.data && (
        <section className="sheet" aria-labelledby="keys">
          <div className="sheet-head">
            <div>
              <h2 id="keys">Keys</h2>
              <p>For scripts and clients that cannot sign in.</p>
            </div>
            <div className="page-actions">
              {revoked > 0 && (
                <button
                  className="text-button"
                  aria-pressed={showRevoked}
                  onClick={() => setShowRevoked((value) => !value)}
                >
                  {showRevoked ? "Hide revoked" : `Show revoked (${revoked})`}
                </button>
              )}
              <button
                className="button secondary small"
                onClick={() => setCreating(true)}
              >
                Create key
              </button>
            </div>
          </div>
          {shown.length > 0 && (
            <AccessList
              label="Keys"
              items={shown}
              owners={owners}
              onRevoke={setEnding}
            />
          )}
          {!shown.length && (
            <p className="sheet-body muted">
              {revoked ? "No active keys." : "No keys yet."}
            </p>
          )}
        </section>
      )}
      {creating && (
        <KeyForm
          user={user}
          members={members.data ?? []}
          onClose={() => setCreating(false)}
          onFailed={keys.refresh}
          onCreated={async (key) => {
            setCreating(false);
            setSecret(key);
            await keys.refresh();
          }}
        />
      )}
      {secret && (
        <Modal title="Copy your new key" onClose={() => setSecret("")}>
          <div className="notice">
            <KeyRound size={17} aria-hidden="true" />
            <span>
              This is the only time you see it. Anyone who has it can use Reeve
              as its owner.
            </span>
          </div>
          <div className="secret-box">
            <code>{secret}</code>
            <CopyButton value={secret} label="Copy key" />
          </div>
          <p className="muted">
            Clients send it as the header{" "}
            <code>Authorization: Bearer YOUR_KEY</code>.
          </p>
          <div className="modal-actions">
            <button className="button primary" onClick={() => setSecret("")}>
              I have saved it
            </button>
          </div>
        </Modal>
      )}
      {ending && (
        <ConfirmModal
          title={`${ending.kind === "app" ? "Disconnect" : "Revoke"} ${ending.name}?`}
          description={
            ending.kind === "app"
              ? "The app loses access immediately. Its owner can connect it again by signing in."
              : "Whatever uses this key loses access immediately. This cannot be undone, but you can create a new key."
          }
          label={ending.kind === "app" ? "Disconnect" : "Revoke key"}
          onClose={() => setEnding(undefined)}
          onConfirm={async () => {
            try {
              await api(`/keys/${ending.id}`, { method: "DELETE" });
            } finally {
              await keys.refresh();
            }
            notify(
              ending.kind === "app"
                ? `${ending.name} disconnected.`
                : `${ending.name} revoked.`,
            );
          }}
        />
      )}
    </>
  );
}

const DAY = 86_400_000;

function standing(item: ApiKey, owner?: Member): [string, string] {
  const remaining = item.expires_at
    ? new Date(item.expires_at).getTime() - Date.now()
    : Infinity;
  if (item.revoked_at) return ["Revoked", ""];
  if (remaining <= 0) return ["Expired", "is-bad"];
  if (owner?.active === false) return ["Owner deactivated", ""];
  if (remaining <= 7 * DAY && item.kind !== "app") return ["Expires soon", ""];
  return ["Active", "is-good"];
}

/** Keys and apps, which differ in little more than how they came to be. */
function AccessList({
  label,
  items,
  owners,
  onRevoke,
}: {
  label: string;
  items: ApiKey[];
  owners?: Member[];
  onRevoke: (item: ApiKey) => void;
}) {
  const apps = label === "Connected apps";
  return (
    <table className="data" aria-label={label}>
      <thead>
        <tr>
          <th>{apps ? "App" : "Key"}</th>
          {owners && <th>Owner</th>}
          <th>Last used</th>
          <th>{apps ? "Ends if unused" : "Expires"}</th>
          <th>Status</th>
          <th>
            <span className="sr-only">Actions</span>
          </th>
        </tr>
      </thead>
      <tbody>
        {items.map((item) => {
          const owner = owners?.find((member) => member.id === item.user_id);
          const [status, tone] = standing(item, owner);
          const Icon = { "is-good": CircleCheck, "is-bad": CircleAlert }[tone];
          return (
            <tr key={item.id}>
              <td>
                <div>
                  <strong>{item.name}</strong>
                  <small>
                    {!apps && <code>{item.prefix}…</code>}{" "}
                    {apps
                      ? `Connected ${day(item.created_at)}`
                      : `created ${day(item.created_at)}`}
                    {item.read_only && ", only looks things up"}
                  </small>
                </div>
              </td>
              {owners && (
                <td data-label="Owner">{owner?.name ?? "Unknown person"}</td>
              )}
              <td className="nowrap" data-label="Last used">
                {item.last_used_at ? day(item.last_used_at) : "Never"}
              </td>
              <td
                className="nowrap"
                data-label={apps ? "Ends if unused" : "Expires"}
              >
                {item.expires_at ? day(item.expires_at) : "Never"}
              </td>
              <td data-label="Status">
                <span className={`state ${tone}`}>
                  {Icon ? (
                    <Icon size={15} aria-hidden="true" />
                  ) : (
                    <Clock size={15} aria-hidden="true" />
                  )}
                  {status}
                </span>
              </td>
              <td>
                {!item.revoked_at && (
                  <button
                    className="text-button danger-text"
                    aria-label={`${apps ? "Disconnect" : "Revoke"} ${item.name}`}
                    onClick={() => onRevoke(item)}
                  >
                    {apps ? "Disconnect" : "Revoke"}
                  </button>
                )}
              </td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}

function KeyForm({
  user,
  members,
  onClose,
  onCreated,
  onFailed,
}: {
  user: User;
  members: Member[];
  onClose: () => void;
  onCreated: (key: string) => Promise<void>;
  onFailed: () => Promise<void>;
}) {
  const [name, setName] = useState("");
  const [owner, setOwner] = useState(String(user.id));
  const [lifetime, setLifetime] = useState("90");
  const [readOnly, setReadOnly] = useState(false);
  const [busy, setBusy] = useState(false);
  const submitting = useRef(false);
  const [error, setError] = useState("");
  const [uncertain, setUncertain] = useState(false);
  const owners = members.filter((member) => member.active);
  if (!owners.some((member) => String(member.id) === String(user.id)))
    owners.unshift({ ...user, active: true, created_at: "" });
  async function submit(e: FormEvent) {
    e.preventDefault();
    if (submitting.current || uncertain) return;
    submitting.current = true;
    setBusy(true);
    setError("");
    let attempted = false;
    try {
      if (!name.trim()) throw new Error("Enter a key name.");
      const selectedOwner = owners.find(
        (member) => String(member.id) === owner,
      );
      if (user.role === "admin" && !selectedOwner)
        throw new Error("Choose an active key owner before continuing.");
      attempted = true;
      const result = await api<{ key: string; record: ApiKey }>("/keys", {
        method: "POST",
        body: {
          name: name.trim(),
          ...(lifetime ? { expires_in_days: Number(lifetime) } : {}),
          ...(readOnly ? { read_only: true } : {}),
          ...(user.role === "admin" && owner !== String(user.id)
            ? { user_id: selectedOwner!.id }
            : {}),
        },
      });
      if (typeof result?.key !== "string" || !result.key.trim()) {
        throw new Error("The new key value was missing from the response.");
      }
      await onCreated(result.key);
    } catch (e) {
      if (
        attempted &&
        (!(e instanceof ApiError) || e.status >= 500 || e.status === 408)
      ) {
        setUncertain(true);
        setError(
          "The key may have been created, but its value could not be confirmed. Close this dialog, review the key list and revoke any new key with this name before creating a replacement.",
        );
      } else {
        setError(errorMessage(e));
      }
      await onFailed();
    } finally {
      submitting.current = false;
      setBusy(false);
    }
  }
  return (
    <Modal
      title="Create a key"
      busy={busy}
      onClose={() => {
        if (!busy) onClose();
      }}
    >
      <form onSubmit={submit}>
        <p className="muted">Name it after the place where you will use it.</p>
        <label>
          Name
          <input
            required
            disabled={busy || uncertain}
            minLength={2}
            maxLength={100}
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="My editor"
            autoFocus
          />
        </label>
        <label>
          Expires after
          <select
            disabled={busy || uncertain}
            value={lifetime}
            onChange={(e) => setLifetime(e.target.value)}
          >
            <option value="7">7 days</option>
            <option value="30">30 days</option>
            <option value="90">90 days</option>
            <option value="365">1 year</option>
            <option value="">Never</option>
          </select>
          <span className="field-hint">
            {lifetime
              ? `Stops working on ${day(
                  new Date(Date.now() + Number(lifetime) * DAY).toISOString(),
                )}.`
              : "Works until someone revokes it."}
          </span>
        </label>
        {user.role === "admin" && (
          <label>
            Owner
            <select
              disabled={busy || uncertain}
              value={owner}
              onChange={(e) => setOwner(e.target.value)}
            >
              {owners.map((member) => (
                <option value={String(member.id)} key={member.id}>
                  {member.name}
                  {member.id === user.id ? " (you)" : ""}
                </option>
              ))}
            </select>
            <span className="field-hint">
              The key can do what this person can do.
            </span>
          </label>
        )}
        <label className="checkbox-label">
          <input
            type="checkbox"
            disabled={busy || uncertain}
            checked={readOnly}
            onChange={(e) => setReadOnly(e.target.checked)}
          />
          <span>
            Only look things up
            <span className="field-hint">
              The key cannot see or use tools that change something.
            </span>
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
          <button className="button primary" disabled={busy || uncertain}>
            {busy ? <Spinner label="Creating key" /> : "Create key"}
          </button>
        </div>
      </form>
    </Modal>
  );
}
