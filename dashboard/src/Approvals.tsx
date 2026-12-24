import { useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";
import {
  Check,
  ChevronDown,
  ShieldCheck,
  Users,
  X,
} from "lucide-react";
import { api, date, errorMessage } from "./api";
import type { Approval, Page, User } from "./api";
import { Changes } from "./Changes";
import {
  Badge,
  Empty,
  ErrorBox,
  Modal,
  PageHeading,
  Spinner,
  useResource,
} from "./ui";

const STATUS: Record<string, { label: string; tone: string }> = {
  waiting: { label: "Waiting", tone: "warning-badge" },
  running: { label: "Running", tone: "warning-badge" },
  done: { label: "Approved", tone: "good" },
  failed: { label: "Approved, but failed", tone: "bad" },
  unclear: { label: "Outcome unknown", tone: "bad" },
  rejected: { label: "Turned down", tone: "neutral" },
  expired: { label: "Expired", tone: "neutral" },
};

function remaining(until: string) {
  const minutes = Math.round((Date.parse(until) - Date.now()) / 60000);
  if (minutes < 1) return "expires in less than a minute";
  if (minutes < 90)
    return `expires in ${minutes} ${minutes === 1 ? "minute" : "minutes"}`;
  return `expires in ${Math.round(minutes / 60)} hours`;
}

export function Approvals({
  user,
  highlighted,
  notify,
  onDecided,
}: {
  user: User;
  highlighted?: string;
  notify: (message: string) => void;
  onDecided: () => Promise<void>;
}) {
  const waiting = useResource<Page<Approval>>("/approvals?limit=100");
  const decided = useResource<Page<Approval>>(
    "/approvals?status=decided&limit=20",
  );
  const [busy, setBusy] = useState("");
  const [problem, setProblem] = useState("");
  const [rejecting, setRejecting] = useState<Approval>();
  const deciding = useRef(false);
  const admin = user.role === "admin";
  async function refresh() {
    await Promise.all([waiting.refresh(), decided.refresh(), onDecided()]);
  }
  useEffect(() => {
    const timer = setInterval(() => {
      if (document.visibilityState === "visible" && !deciding.current)
        void waiting.refresh();
    }, 5000);
    return () => clearInterval(timer);
  }, [waiting.refresh]);
  const shown = useRef("");
  useEffect(() => {
    // A link from an alert leads to one request. Move there once it has loaded.
    if (!highlighted || shown.current === highlighted) return;
    const card = document.getElementById(`approval-${highlighted}`);
    if (!card) return;
    shown.current = highlighted;
    card.scrollIntoView({ block: "center" });
    card.focus({ preventScroll: true });
  }, [highlighted, waiting.data, decided.data]);
  async function decide(item: Approval, approve: boolean, reason = "") {
    if (deciding.current) return;
    deciding.current = true;
    setBusy(item.id);
    setProblem("");
    try {
      const result = await api<Approval>(
        `/approvals/${item.id}/${approve ? "approve" : "reject"}`,
        {
          method: "POST",
          body: approve ? { version: item.version } : { reason },
        },
      );
      if (result.status === "done") notify(result.answer ?? "Approved.");
      else if (result.status === "rejected")
        notify(item.own ? "Request taken back." : "Request turned down.");
      else
        setProblem(
          result.answer ??
            "The outcome is unknown. Check the store before trying again.",
        );
    } catch (e) {
      setProblem(errorMessage(e));
    } finally {
      deciding.current = false;
      setBusy("");
      setRejecting(undefined);
      await refresh();
    }
  }
  const items = waiting.data?.items;
  return (
    <>
      <PageHeading
        eyebrow="CHANGES THAT NEED A PERSON"
        title="Approvals"
        description={
          admin
            ? "What AI clients asked for and may not do by themselves. Nothing changes until you decide."
            : "What you asked for that an administrator has to approve first."
        }
      />
      {problem && <ErrorBox message={problem} />}
      {waiting.error && (
        <ErrorBox message={waiting.error} retry={() => void refresh()} />
      )}
      {!items && waiting.loading ? (
        <div className="panel loading-panel">
          <Spinner label="Loading requests" />
        </div>
      ) : items?.length === 0 ? (
        <div className="panel">
          <Empty icon={<ShieldCheck size={30} />} title="Nothing waits for you.">
            <p>
              {admin ? (
                <>
                  <a href="#rules">Rules</a> decide which changes ask first.
                </>
              ) : (
                "Requests appear here when a change needs approval."
              )}
            </p>
          </Empty>
        </div>
      ) : (
        <div className="approval-list">
          {items?.map((item) => (
            <article
              className={`approval-card ${item.id === highlighted ? "is-highlighted" : ""}`}
              key={item.id}
              id={`approval-${item.id}`}
              tabIndex={-1}
              aria-labelledby={`approval-title-${item.id}`}
            >
              <header>
                <h2 id={`approval-title-${item.id}`}>{item.title}</h2>
                <p>
                  {item.own ? "You" : item.requested_by} asked through{" "}
                  {item.client} on {item.server_name},{" "}
                  {remaining(item.expires_at)}
                </p>
              </header>
              <Changes changes={item.changes} />
              {item.notes.map((note) => (
                <p className="approval-note" key={note}>
                  {note}
                </p>
              ))}
              <details>
                <summary>
                  Exact request <ChevronDown size={14} />
                </summary>
                <code>{item.tool}</code>
                <pre tabIndex={0}>{JSON.stringify(item.arguments, null, 2)}</pre>
              </details>
              <footer>
                <span>
                  {item.rules.length
                    ? `Because of: ${item.rules.join(", ")}`
                    : "No rule covers this, so it asks"}
                  {item.second_person && (
                    <span className="second-person">
                      <Users size={14} aria-hidden="true" />
                      {item.own
                        ? "Someone else has to approve this"
                        : "Needs a second person"}
                    </span>
                  )}
                </span>
                <div className="approval-actions">
                  {item.can_approve ? (
                    <button
                      className="button secondary"
                      disabled={!!busy}
                      onClick={() => setRejecting(item)}
                    >
                      <X size={16} />
                      Turn down
                    </button>
                  ) : item.own ? (
                    <button
                      className="button secondary"
                      disabled={!!busy}
                      onClick={() => void decide(item, false)}
                    >
                      Take back
                    </button>
                  ) : null}
                  {item.can_approve && (
                    <button
                      className="button primary"
                      disabled={!!busy}
                      onClick={() => void decide(item, true)}
                    >
                      {busy === item.id ? (
                        <Spinner label="Running it" />
                      ) : (
                        <>
                          <Check size={16} />
                          Approve
                        </>
                      )}
                    </button>
                  )}
                </div>
              </footer>
            </article>
          ))}
        </div>
      )}
      <section className="panel approval-history" aria-labelledby="decided">
        <div className="panel-heading">
          <h2 id="decided">Decided</h2>
          {decided.data && decided.data.total > decided.data.items.length && (
            <span className="muted">
              Latest {decided.data.items.length} of {decided.data.total}
            </span>
          )}
        </div>
        {decided.error && (
          <ErrorBox message={decided.error} retry={() => void refresh()} />
        )}
        {decided.data?.items.length === 0 && (
          <p className="muted approval-history-empty">
            Decisions will be listed here.
          </p>
        )}
        <ul>
          {decided.data?.items.map((item) => (
            <li
              key={item.id}
              id={`approval-${item.id}`}
              tabIndex={-1}
              className={item.id === highlighted ? "is-highlighted" : ""}
            >
              <div>
                <strong>{item.title}</strong>
                <p>
                  {item.requested_by} through {item.client}
                  {item.decided_by && `, decided by ${item.decided_by}`},{" "}
                  {date(item.decided_at ?? item.expires_at)}
                </p>
                {item.reason && <p>Reason: {item.reason}</p>}
                {["failed", "unclear"].includes(item.status) && item.answer && (
                  <p>{item.answer}</p>
                )}
              </div>
              <Badge tone={STATUS[item.status]?.tone ?? "neutral"}>
                {STATUS[item.status]?.label ?? item.status}
              </Badge>
            </li>
          ))}
        </ul>
      </section>
      {rejecting && (
        <RejectForm
          item={rejecting}
          busy={!!busy}
          onClose={() => setRejecting(undefined)}
          onReject={(reason) => decide(rejecting, false, reason)}
        />
      )}
    </>
  );
}

function RejectForm({
  item,
  busy,
  onClose,
  onReject,
}: {
  item: Approval;
  busy: boolean;
  onClose: () => void;
  onReject: (reason: string) => Promise<void>;
}) {
  const [reason, setReason] = useState("");
  return (
    <Modal title="Turn this down?" busy={busy} onClose={onClose}>
      <form
        onSubmit={(event: FormEvent) => {
          event.preventDefault();
          void onReject(reason);
        }}
      >
        <p>{item.title}</p>
        <label>
          Reason (optional)
          <textarea
            rows={3}
            maxLength={500}
            disabled={busy}
            value={reason}
            onChange={(e) => setReason(e.target.value)}
          />
          <span className="field-hint">
            The AI client reads this, so it can suggest something else.
          </span>
        </label>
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
            {busy ? <Spinner label="Saving" /> : "Turn down"}
          </button>
        </div>
      </form>
    </Modal>
  );
}
