import { useRef, useState } from "react";
import type { FormEvent } from "react";
import { Ban, CircleCheck, Clock } from "lucide-react";
import { ApiError, api, day, errorMessage } from "./api";
import type { Health, Invite, Member, Role, User } from "./api";
import {
  ConfirmModal,
  CopyButton,
  ErrorBox,
  Modal,
  PageHead,
  Spinner,
  useResource,
} from "./ui";

const ROLES: Record<Role, string> = {
  admin: "Administrator",
  member: "Member",
};

export function PeoplePage({
  user,
  health,
  notify,
}: {
  user: User;
  health?: Health;
  notify: (message: string) => void;
}) {
  const members = useResource<Member[]>("/members");
  const invites = useResource<Invite[]>("/invites");
  const [inviting, setInviting] = useState(false);
  const [change, setChange] = useState<{
    member: Member;
    changes: { role?: Role; active?: boolean };
  }>();
  const [showAll, setShowAll] = useState(false);
  const active = members.data?.filter((member) => member.active) ?? [];
  const gone = (members.data?.length ?? 0) - active.length;
  const shown = showAll ? (members.data ?? []) : active;
  return (
    <>
      <PageHead
        title="People"
        description="Who can use Reeve. Members look things up and may ask for changes. Administrators decide, and manage everything else."
      >
        <button className="button primary" onClick={() => setInviting(true)}>
          Invite someone
        </button>
      </PageHead>
      {members.error && (
        <ErrorBox message={members.error} retry={members.refresh} />
      )}
      {members.loading && !members.data && <Spinner label="Loading people" />}
      {members.data && (
        <section className="sheet" aria-labelledby="members">
          <div className="sheet-head">
            <h2 id="members">Your team</h2>
            {gone > 0 && (
              <button
                className="text-button"
                aria-pressed={showAll}
                onClick={() => setShowAll((value) => !value)}
              >
                {showAll ? "Hide deactivated" : `Show deactivated (${gone})`}
              </button>
            )}
          </div>
          <table className="data" aria-label="Your team">
            <thead>
              <tr>
                <th>Name</th>
                <th>Role</th>
                <th>Since</th>
                <th>Status</th>
                <th>
                  <span className="sr-only">Actions</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {shown.map((member) => (
                <tr key={member.id}>
                  <td>
                    <div>
                      <strong>
                        {member.name}
                        {member.id === user.id && " (you)"}
                      </strong>
                      <small>{member.email}</small>
                    </div>
                  </td>
                  <td data-label="Role">
                    {member.id === user.id ? (
                      ROLES[member.role]
                    ) : (
                      <select
                        aria-label={`Role for ${member.name}`}
                        value={member.role}
                        onChange={(e) =>
                          setChange({
                            member,
                            changes: { role: e.target.value as Role },
                          })
                        }
                      >
                        <option value="member">Member</option>
                        <option value="admin">Administrator</option>
                      </select>
                    )}
                  </td>
                  <td className="nowrap" data-label="Since">
                    {member.created_at ? day(member.created_at) : ""}
                  </td>
                  <td data-label="Status">
                    <span className={`state ${member.active ? "is-good" : ""}`}>
                      {member.active ? (
                        <CircleCheck size={15} aria-hidden="true" />
                      ) : (
                        <Ban size={15} aria-hidden="true" />
                      )}
                      {member.active ? "Active" : "Deactivated"}
                    </span>
                  </td>
                  <td>
                    {member.id !== user.id && (
                      <button
                        className={`text-button ${member.active ? "danger-text" : ""}`}
                        aria-label={`${member.active ? "Deactivate" : "Reactivate"} ${member.name}`}
                        onClick={() =>
                          setChange({
                            member,
                            changes: { active: !member.active },
                          })
                        }
                      >
                        {member.active ? "Deactivate" : "Reactivate"}
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      )}
      <Invitations invites={invites} />
      {inviting && (
        <InviteForm
          gatewayUrl={health?.gateway_url}
          onClose={() => setInviting(false)}
          onFailed={() => void invites.refresh()}
          onCreated={() => {
            void invites.refresh();
            notify("Invitation created. Send the link to your teammate.");
          }}
        />
      )}
      {change && (
        <ConfirmModal
          danger={
            change.changes.role === "member" || change.changes.active === false
          }
          title={
            change.changes.role
              ? `Change ${change.member.name}'s role?`
              : `${change.changes.active ? "Reactivate" : "Deactivate"} ${change.member.name}?`
          }
          description={
            change.changes.role === "admin"
              ? "Administrators approve changes, and manage stores, rules and people."
              : change.changes.role === "member"
                ? "Members can look things up and ask for changes, but no longer approve or manage anything."
                : change.changes.active
                  ? "They can sign in again, and their keys and apps work again."
                  : "They are signed out, and their keys and apps stop working immediately."
          }
          label={
            change.changes.role
              ? "Change role"
              : change.changes.active
                ? "Reactivate"
                : "Deactivate"
          }
          onClose={() => setChange(undefined)}
          onConfirm={async () => {
            try {
              await api(`/members/${change.member.id}`, {
                method: "PATCH",
                body: change.changes,
              });
            } finally {
              await members.refresh();
            }
            notify("Access updated.");
          }}
        />
      )}
    </>
  );
}

function Invitations({
  invites,
}: {
  invites: ReturnType<typeof useResource<Invite[]>>;
}) {
  const [showAll, setShowAll] = useState(false);
  const status = (invite: Invite): [string, string, typeof Clock] =>
    invite.accepted_at
      ? ["Accepted", "is-good", CircleCheck]
      : new Date(invite.expires_at) < new Date()
        ? ["Expired", "", Clock]
        : ["Not accepted yet", "", Clock];
  const open = (invites.data ?? []).filter(
    (invite) =>
      !invite.accepted_at && new Date(invite.expires_at) >= new Date(),
  );
  const past = (invites.data?.length ?? 0) - open.length;
  const shown = showAll ? (invites.data ?? []) : open;
  if (invites.error)
    return <ErrorBox message={invites.error} retry={invites.refresh} />;
  if (!invites.data?.length) return null;
  return (
    <section className="sheet" aria-labelledby="invitations">
      <div className="sheet-head">
        <h2 id="invitations">Invitations</h2>
        {past > 0 && (
          <button
            className="text-button"
            aria-pressed={showAll}
            onClick={() => setShowAll((value) => !value)}
          >
            {showAll ? "Hide earlier ones" : `Show earlier ones (${past})`}
          </button>
        )}
      </div>
      {shown.length > 0 ? (
        <table className="data" aria-label="Invitations">
          <thead>
            <tr>
              <th>Email</th>
              <th>Role</th>
              <th>Link works until</th>
              <th>Status</th>
            </tr>
          </thead>
          <tbody>
            {shown.map((invite) => {
              const [label, tone, Icon] = status(invite);
              return (
                <tr key={invite.id}>
                  <td>
                    <strong>{invite.email}</strong>
                  </td>
                  <td data-label="Role">{ROLES[invite.role]}</td>
                  <td className="nowrap" data-label="Link works until">
                    {day(invite.expires_at)}
                  </td>
                  <td data-label="Status">
                    <span className={`state ${tone}`}>
                      <Icon size={15} aria-hidden="true" />
                      {label}
                    </span>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      ) : (
        <p className="sheet-body muted">No open invitations.</p>
      )}
    </section>
  );
}

function InviteForm({
  gatewayUrl,
  onClose,
  onCreated,
  onFailed,
}: {
  gatewayUrl?: string;
  onClose: () => void;
  onCreated: () => void;
  onFailed: () => void;
}) {
  const [email, setEmail] = useState("");
  const [role, setRole] = useState<Role>("member");
  const [url, setUrl] = useState("");
  const [busy, setBusy] = useState(false);
  const submitting = useRef(false);
  const [error, setError] = useState("");
  const [uncertain, setUncertain] = useState(false);
  async function submit(e: FormEvent) {
    e.preventDefault();
    if (submitting.current || uncertain) return;
    submitting.current = true;
    setBusy(true);
    setError("");
    try {
      const result = await api<{ invite_url: string }>("/invites", {
        method: "POST",
        body: { email, role },
      });
      if (typeof result?.invite_url !== "string" || !result.invite_url.trim())
        throw new Error("The invitation response did not contain a link.");
      const invitation = new URL(result.invite_url, location.origin);
      const origins = new Set([location.origin]);
      if (gatewayUrl) {
        try {
          const gateway = new URL(gatewayUrl);
          if (
            ["http:", "https:"].includes(gateway.protocol) &&
            !gateway.username &&
            !gateway.password
          )
            origins.add(gateway.origin);
        } catch {
          // An invalid health URL must not expand the accepted destinations.
        }
      }
      if (
        !origins.has(invitation.origin) ||
        !invitation.pathname.startsWith("/invite/") ||
        invitation.username ||
        invitation.password
      )
        throw new Error("The invitation link was invalid.");
      setUrl(invitation.toString());
      onCreated();
    } catch (e) {
      if (!(e instanceof ApiError) || e.status >= 500 || e.status === 408) {
        setUncertain(true);
        setError(
          "The invitation may have been created, but its link could not be confirmed. Close this dialog and review invitations before creating a replacement. Share only a link shown after a successful request.",
        );
      } else {
        setError(errorMessage(e));
      }
      onFailed();
    } finally {
      submitting.current = false;
      setBusy(false);
    }
  }
  return (
    <Modal
      title={url ? "Your invitation is ready" : "Invite someone"}
      busy={busy}
      onClose={() => {
        if (!busy) onClose();
      }}
    >
      {url ? (
        <>
          <p className="muted">
            Share this private link with <strong>{email}</strong>. It lets them
            set their name and password.
          </p>
          <div className="secret-box">
            <code>{url}</code>
            <CopyButton value={url} label="Copy invitation" />
          </div>
          <div className="modal-actions">
            <button className="button primary" onClick={onClose}>
              Done
            </button>
          </div>
        </>
      ) : (
        <form onSubmit={submit}>
          <p className="muted">
            You get a link to send them. Reeve does not send it by itself.
          </p>
          <label>
            Email address
            <input
              type="email"
              disabled={busy || uncertain}
              maxLength={254}
              required
              value={email}
              autoFocus
              onChange={(e) => setEmail(e.target.value)}
              placeholder="teammate@company.com"
            />
          </label>
          <label>
            Role
            <select
              disabled={busy || uncertain}
              value={role}
              onChange={(e) => setRole(e.target.value as Role)}
            >
              <option value="member">Member</option>
              <option value="admin">Administrator</option>
            </select>
            <span className="field-hint">
              {role === "member"
                ? "Looks things up, and may ask for changes."
                : "Also approves changes, and manages stores, rules and people."}
            </span>
          </label>
          {error && <ErrorBox message={error} />}
          <div className="modal-actions">
            <button
              type="button"
              className="button secondary"
              onClick={onClose}
              disabled={busy}
            >
              Cancel
            </button>
            <button className="button primary" disabled={busy || uncertain}>
              {busy ? (
                <Spinner label="Creating invitation" />
              ) : (
                "Create invitation"
              )}
            </button>
          </div>
        </form>
      )}
    </Modal>
  );
}
