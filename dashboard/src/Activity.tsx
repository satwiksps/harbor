import { useEffect, useState } from "react";
import type { ReactNode } from "react";
import { RefreshCw } from "lucide-react";
import { date } from "./api";
import type {
  Audit,
  AuditSummary,
  AuditWindow,
  Member,
  Server,
  User,
} from "./api";
import { CallState, callOutcomes, inWords, when } from "./parts";
import {
  CopyButton,
  ErrorBox,
  Modal,
  PageHead,
  Spinner,
  useResource,
} from "./ui";

export function ActivityPage({
  user,
  servers,
}: {
  user: User;
  servers: Server[];
}) {
  const [outcome, setOutcome] = useState("");
  const [changes, setChanges] = useState("");
  const [server, setServer] = useState("");
  const [person, setPerson] = useState("");
  const [window, setWindow] = useState<AuditWindow>("24h");
  const [offset, setOffset] = useState(0);
  const [selectedRecord, setSelected] = useState<Audit>();
  const params = new URLSearchParams({
    limit: "25",
    offset: String(offset),
    ...(outcome ? { outcome } : {}),
    ...(changes ? { changes } : {}),
    ...(server ? { server_id: server } : {}),
    ...(person ? { user_id: person } : {}),
  });
  const records = useResource<{ items: Audit[]; total: number }>(
    `/audit?${params}`,
  );
  const selected =
    records.data?.items.find((record) => record.id === selectedRecord?.id) ??
    selectedRecord;
  const summaryParams = new URLSearchParams({
    window,
    ...(server ? { server_id: server } : {}),
    ...(person ? { user_id: person } : {}),
  });
  const summary = useResource<AuditSummary>(`/audit/summary?${summaryParams}`);
  const members = useResource<Member[]>(
    user.role === "admin" ? "/members" : null,
  );
  useEffect(() => {
    if (!records.data || records.loading) return;
    const lastPage = Math.max(0, Math.ceil(records.data.total / 25) - 1) * 25;
    if (offset > lastPage) setOffset(lastPage);
  }, [records.data, records.loading, offset]);
  function filter(setter: (v: string) => void, value: string) {
    setter(value);
    setOffset(0);
  }
  const filtered = !!(outcome || server || person || changes);
  return (
    <>
      <PageHead
        title="Activity"
        description={
          user.role === "admin"
            ? "Every call AI clients made for your team, and how it went."
            : "Every call AI clients made for you, and how it went."
        }
      >
        <button
          className="button secondary"
          onClick={() => {
            void records.refresh();
            void summary.refresh();
          }}
          disabled={records.loading || summary.loading}
        >
          <RefreshCw
            size={15}
            className={records.loading || summary.loading ? "spin" : ""}
            aria-hidden="true"
          />
          Refresh
        </button>
      </PageHead>
      <div className="filters">
        <label>
          <span className="sr-only">Connection</span>
          <select
            value={server}
            onChange={(e) => filter(setServer, e.target.value)}
          >
            <option value="">All connections</option>
            {server && !servers.some((item) => String(item.id) === server) && (
              <option value={server}>Removed connection</option>
            )}
            {servers.map((item) => (
              <option key={item.id} value={item.id}>
                {item.name}
              </option>
            ))}
          </select>
        </label>
        {user.role === "admin" && (
          <label>
            <span className="sr-only">Person</span>
            <select
              value={person}
              disabled={members.loading || !!members.error}
              onChange={(e) => filter(setPerson, e.target.value)}
            >
              <option value="">Everyone</option>
              {members.data?.map((member) => (
                <option key={member.id} value={member.id}>
                  {member.name}
                </option>
              ))}
            </select>
          </label>
        )}
        {(server || person) && (
          <button
            className="text-button"
            onClick={() => {
              setServer("");
              setPerson("");
              setOffset(0);
            }}
          >
            Clear filters
          </button>
        )}
      </div>
      {members.error && (
        <ErrorBox
          message={`The list of people is unavailable. ${members.error}`}
          retry={members.refresh}
        />
      )}
      <section className="sheet" aria-labelledby="calls">
        <div className="sheet-head">
          <h2 id="calls">Calls</h2>
          <div className="filters">
            <label>
              <span className="sr-only">Kind</span>
              <select
                value={changes}
                onChange={(e) => filter(setChanges, e.target.value)}
              >
                <option value="">Changes and look-ups</option>
                <option value="true">Only changes</option>
                <option value="false">Only look-ups</option>
              </select>
            </label>
            <label>
              <span className="sr-only">Outcome</span>
              <select
                value={outcome}
                onChange={(e) => filter(setOutcome, e.target.value)}
              >
                <option value="">All outcomes</option>
                {callOutcomes.map(({ id, label }) => (
                  <option key={id} value={id}>
                    {label}
                  </option>
                ))}
              </select>
            </label>
          </div>
        </div>
        {records.error && (
          <ErrorBox message={records.error} retry={records.refresh} />
        )}
        {records.loading && !records.data ? (
          <div className="loading-sheet">
            <Spinner label="Loading activity" />
          </div>
        ) : records.data?.items.length === 0 ? (
          <div className="nothing">
            <h3>{filtered ? "Nothing matches" : "No calls yet"}</h3>
            <p>
              {filtered
                ? "Try another filter."
                : "Calls appear here once an AI client uses a tool."}
            </p>
          </div>
        ) : (
          <table className="ledger activity-list">
            <tbody>
              {records.data?.items.map((record) => (
                <tr key={record.id}>
                  <td>
                    <time
                      dateTime={record.timestamp}
                      title={date(record.timestamp, true)}
                    >
                      {when(record.timestamp)}
                    </time>
                  </td>
                  <td>
                    <strong>{inWords(record)}</strong>
                    <small>
                      {record.user_name || "Unknown person"}
                      {record.client && ` through ${record.client}`}
                      {record.server_name &&
                        record.server_name !== "Gateway" &&
                        ` on ${record.server_name}`}
                    </small>
                  </td>
                  <td>
                    <div className="activity-end">
                      <CallState outcome={record.outcome} />
                      <button
                        className="text-button"
                        onClick={() => setSelected(record)}
                        aria-label={`Details of ${inWords(record)}`}
                      >
                        Details
                      </button>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        <div className="sheet-foot pages">
          <span>
            {records.loading && !records.data
              ? "Loading"
              : !records.data
                ? "Activity is unavailable"
                : records.data.total
                  ? `${(offset + 1).toLocaleString()} to ${Math.min(offset + 25, records.data.total).toLocaleString()} of ${records.data.total.toLocaleString()} calls`
                  : "0 calls"}
          </span>
          <div>
            <button
              className="button secondary small"
              disabled={offset === 0 || records.loading}
              onClick={() => setOffset(Math.max(0, offset - 25))}
            >
              Previous
            </button>
            <button
              className="button secondary small"
              disabled={
                !records.data ||
                offset + 25 >= records.data.total ||
                records.loading
              }
              onClick={() => setOffset(offset + 25)}
            >
              Next
            </button>
          </div>
        </div>
      </section>
      <section
        className="sheet"
        aria-labelledby="speed"
        aria-busy={summary.loading}
      >
        <div className="sheet-head">
          <h2 id="speed">Speed and failures</h2>
          <div className="segments" role="group" aria-label="Period">
            {(["1h", "24h", "7d"] as const).map((value) => (
              <button
                key={value}
                type="button"
                aria-pressed={window === value}
                onClick={() => setWindow(value)}
              >
                {{ "1h": "1 hour", "24h": "24 hours", "7d": "7 days" }[value]}
              </button>
            ))}
          </div>
        </div>
        {summary.error ? (
          <ErrorBox
            message={`These numbers are unavailable. ${summary.error}`}
            retry={summary.refresh}
          />
        ) : summary.data ? (
          <Performance data={summary.data} />
        ) : (
          <div className="loading-sheet">
            <Spinner label="Loading the numbers" />
          </div>
        )}
      </section>
      {selected && (
        <Modal title={inWords(selected)} onClose={() => setSelected(undefined)}>
          {selected.error && <ErrorBox message={selected.error} />}
          <dl className="detail-list">
            <Detail name="Outcome">
              <CallState outcome={selected.outcome} />
            </Detail>
            <Detail name="Person">
              {selected.user_name}
              {selected.user_email && (
                <span className="field-hint">{selected.user_email}</span>
              )}
            </Detail>
            {selected.client && (
              <Detail name="Through">{selected.client}</Detail>
            )}
            <Detail name="Connection">
              {selected.server_name === "Gateway" || !selected.server_name
                ? "None"
                : selected.server_name}
            </Detail>
            {selected.rule && <Detail name="Rule">{selected.rule}</Detail>}
            {selected.approved_by && (
              <Detail name="Approved by">{selected.approved_by}</Detail>
            )}
            <Detail name="Time">{date(selected.timestamp, true)}</Detail>
            <Detail name="Took">
              {selected.outcome === "pending"
                ? "Still running"
                : `${selected.duration_ms.toLocaleString()} ms`}
            </Detail>
            <Detail name="Tool">
              <code>{selected.tool_name}</code>
            </Detail>
            <Detail name="Request ID">
              <code>{selected.request_id}</code>
            </Detail>
          </dl>
          <div className="modal-actions">
            <CopyButton
              value={selected.request_id}
              label="Copy request ID"
              className="button secondary"
            />
          </div>
        </Modal>
      )}
    </>
  );
}

function Detail({ name, children }: { name: string; children: ReactNode }) {
  return (
    <div>
      <dt>{name}</dt>
      <dd>{children}</dd>
    </div>
  );
}

function Performance({ data }: { data: AuditSummary }) {
  const totals = data.totals;
  if (!totals.calls)
    return (
      <div className="nothing">
        <h3>No calls in this period</h3>
        <p>Choose a longer period or change the filters.</p>
      </div>
    );
  return (
    <>
      <dl className="speed">
        <div>
          <dt>Calls</dt>
          <dd>{totals.calls.toLocaleString()}</dd>
        </div>
        <div>
          <dt>Failed</dt>
          <dd>
            {failureRate(totals.failure_rate)}
            <small>
              {totals.completed_calls
                ? `${totals.failed_calls.toLocaleString()} of ${totals.completed_calls.toLocaleString()} that ran`
                : "None ran"}
            </small>
          </dd>
        </div>
        <div>
          <dt>Usual time</dt>
          <dd>
            {latency(totals.p50_latency_ms)}
            <small>Half were faster</small>
          </dd>
        </div>
        <div>
          <dt>Slow calls</dt>
          <dd>
            {latency(totals.p95_latency_ms)}
            <small>19 of 20 were faster</small>
          </dd>
        </div>
      </dl>
      <table className="data">
        <thead>
          <tr>
            <th scope="col">Connection</th>
            <th scope="col" className="is-number">
              Calls
            </th>
            <th scope="col" className="is-number">
              Failed
            </th>
            <th scope="col" className="is-number">
              Usual time
            </th>
            <th scope="col" className="is-number">
              Slow calls
            </th>
          </tr>
        </thead>
        <tbody>
          {data.servers.map((connection) => (
            <tr key={connection.server_id ?? "none"}>
              <td>
                <strong>
                  {connection.server_id === null
                    ? "No connection"
                    : connection.server_name}
                </strong>
                {connection.server_deleted && <small>Removed</small>}
              </td>
              <td className="is-number" data-label="Calls">
                {connection.calls.toLocaleString()}
              </td>
              <td className="is-number" data-label="Failed">
                {failureRate(connection.failure_rate)}
              </td>
              <td className="is-number" data-label="Usual time">
                {latency(connection.p50_latency_ms)}
              </td>
              <td className="is-number" data-label="Slow calls">
                {latency(connection.p95_latency_ms)}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="sheet-foot">
        {windowLabel(data.window)}, up to{" "}
        <time dateTime={data.to}>{date(data.to)}</time>. Times include Reeve
        itself and the connection. Calls that were blocked, cancelled or are
        waiting count as calls, but not as failures.
      </p>
    </>
  );
}

function windowLabel(window: AuditWindow) {
  return { "1h": "Last hour", "24h": "Last 24 hours", "7d": "Last 7 days" }[
    window
  ];
}

function failureRate(value: number | null) {
  if (value === null) return "No data";
  if (value > 0 && value < 0.001) return "<0.1%";
  return `${(value * 100).toLocaleString(undefined, { maximumFractionDigits: 1 })}%`;
}

function latency(value: number | null) {
  if (value === null) return "No data";
  return `${value.toLocaleString(undefined, { maximumFractionDigits: 1 })} ms`;
}
