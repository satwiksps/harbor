import { useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";
import { ChevronDown, CircleCheck, Clock } from "lucide-react";
import { api, errorMessage } from "./api";
import type { Approval, Page, User } from "./api";
import { Entry, RequestState, timeLeft, when } from "./parts";
import { ErrorBox, Modal, PageHead, Spinner, useResource } from "./ui";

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
      <PageHead
        title="Approvals"
        description={
          admin
            ? "Changes that AI clients asked for and may not make by themselves. Nothing happens until you decide."
            : "Changes you asked for that an administrator has to approve first."
        }
      />
      {problem && <ErrorBox message={problem} />}
      {waiting.error && (
        <ErrorBox message={waiting.error} retry={() => void refresh()} />
      )}
      <div className="approvals-pair">
        {!items && waiting.loading ? (
          <Spinner label="Loading requests" />
        ) : items?.length === 0 ? (
          <div className="sheet nothing is-good">
            <CircleCheck size={26} aria-hidden="true" />
            <h2>
              {admin ? "Nothing is waiting for you" : "Nothing is waiting"}
            </h2>
            <p>
              {admin ? (
                <>
                  Your <a href="#rules">rules</a> decide which changes ask
                  first.
                </>
              ) : (
                "Requests appear here when a change needs approval."
              )}
            </p>
          </div>
        ) : (
          <div className="requests">
            {items?.map((item) => (
              <article
                className={`sheet request ${item.id === highlighted ? "is-linked" : ""}`}
                key={item.id}
                id={`approval-${item.id}`}
                tabIndex={-1}
                aria-labelledby={`approval-title-${item.id}`}
              >
                <header className="request-head">
                  <h2 id={`approval-title-${item.id}`}>{item.title}</h2>
                  <span className="state is-waiting">
                    <Clock size={15} aria-hidden="true" />
                    {timeLeft(item.expires_at)}
                  </span>
                  <p>
                    {item.own ? "You" : item.requested_by} asked through{" "}
                    {item.client} on {item.server_name}
                  </p>
                </header>
                {!!item.changes.length && (
                  <dl className="figures">
                    {item.changes.map((change, index) => (
                      <div key={`${change.label}-${index}`}>
                        <dt>{change.label}</dt>
                        <dd>
                          <Entry change={change} />
                        </dd>
                      </div>
                    ))}
                  </dl>
                )}
                {!!item.notes.length && (
                  <ul className="request-notes">
                    {item.notes.map((note) => (
                      <li key={note}>{note}</li>
                    ))}
                  </ul>
                )}
                <p className="request-why">
                  {item.rules.length
                    ? `Asks because of ${item.rules.map((rule) => `“${rule}”`).join(" and ")}.`
                    : "Asks because no rule covers it."}
                  {item.second_person &&
                    (item.own
                      ? " Someone else has to approve it."
                      : " It needs a second person.")}
                </p>
                <footer className="request-foot">
                  <details className="request-exact">
                    <summary>
                      Exact request <ChevronDown size={14} aria-hidden="true" />
                    </summary>
                    <pre tabIndex={0}>
                      {item.tool} {JSON.stringify(item.arguments, null, 2)}
                    </pre>
                  </details>
                  <div className="request-actions">
                    {item.can_approve ? (
                      <button
                        className="button secondary"
                        disabled={!!busy}
                        onClick={() => setRejecting(item)}
                      >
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
                          "Approve"
                        )}
                      </button>
                    )}
                  </div>
                </footer>
              </article>
            ))}
          </div>
        )}
        <section className="sheet decided" aria-labelledby="decided">
          <div className="sheet-head">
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
            <p className="decided-none">Decisions will be listed here.</p>
          )}
          <table className="ledger">
            <tbody>
              {decided.data?.items.map((item) => (
                <tr
                  key={item.id}
                  id={`approval-${item.id}`}
                  tabIndex={-1}
                  className={item.id === highlighted ? "is-linked" : ""}
                >
                  <td>
                    <time dateTime={item.decided_at ?? item.expires_at}>
                      {when(item.decided_at ?? item.expires_at)}
                    </time>
                  </td>
                  <td>
                    <strong>{item.title}</strong>
                    <small>
                      {item.requested_by} through {item.client}
                      {item.decided_by && `, decided by ${item.decided_by}`}
                      {item.reason && <span>Reason: {item.reason}</span>}
                      {["failed", "unclear"].includes(item.status) &&
                        item.answer && <span>{item.answer}</span>}
                    </small>
                  </td>
                  <td>
                    <RequestState status={item.status} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      </div>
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
