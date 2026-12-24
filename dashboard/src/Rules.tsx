import { useMemo, useRef, useState } from "react";
import type { FormEvent } from "react";
import {
  BellRing,
  Edit3,
  FlaskConical,
  Plus,
  ShieldCheck,
  Trash2,
} from "lucide-react";
import { api, date, errorMessage } from "./api";
import type {
  AlertChannel,
  Member,
  Rule,
  RuleTrial,
  Server,
  User,
} from "./api";
import {
  Badge,
  ConfirmModal,
  CopyButton,
  Empty,
  ErrorBox,
  Modal,
  PageHeading,
  Spinner,
  useResource,
} from "./ui";

const EFFECTS = {
  allow: { label: "Allow", tone: "good" },
  ask: { label: "Ask first", tone: "warning-badge" },
  block: { label: "Block", tone: "bad" },
} as const;
const BLANK: Omit<Rule, "id"> = {
  name: "",
  effect: "ask",
  enabled: true,
  connections: [],
  tools: [],
  people: { who: "everyone", ids: [] },
  amount: null,
  daily_amount: null,
  currency: null,
  percent: null,
  daily_calls: null,
  second_person: false,
};

function list(names: string[]) {
  return names.length < 2
    ? (names[0] ?? "")
    : `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}`;
}

/** Say a rule the way a person would, so that a wrong one is easy to spot. */
export function describeRule(
  rule: Omit<Rule, "id">,
  servers: Server[],
  members: Member[],
) {
  const what = rule.tools.length ? list(rule.tools) : "every change";
  const where = rule.connections.length
    ? ` on ${list(
        rule.connections.map(
          (id) =>
            servers.find((server) => String(server.id) === id)?.name ??
            "a removed connection",
        ),
      )}`
    : "";
  const names = rule.people.ids.map(
    (id) =>
      members.find((member) => String(member.id) === id)?.name ?? "someone",
  );
  const who = {
    everyone: "",
    members: " by members",
    administrators: " by administrators",
    only: ` by ${list(names)}`,
    except: ` by anyone except ${list(names)}`,
  }[rule.people.who];
  const side = rule.effect === "allow" ? "up to" : "above";
  const limits = [
    rule.amount && `${side} ${rule.amount} ${rule.currency}`,
    rule.percent && `${side} ${rule.percent}%`,
    rule.daily_amount &&
      `${side} ${rule.daily_amount} ${rule.currency} a day in total`,
    rule.daily_calls !== null && `${side} ${rule.daily_calls} a day`,
  ].filter((limit): limit is string => !!limit);
  const start = { allow: "Allow", ask: "Ask before", block: "Block" }[
    rule.effect
  ];
  const second = rule.second_person ? ". A second person has to approve" : "";
  return `${start} ${what}${where}${who}${limits.length ? `, ${list(limits)}` : ""}${second}.`;
}

export function Rules({
  user,
  servers,
  notify,
}: {
  user: User;
  servers: Server[];
  notify: (message: string) => void;
}) {
  const admin = user.role === "admin";
  const rules = useResource<{ default: "ask" | "allow"; rules: Rule[] }>(
    "/rules",
  );
  const members = useResource<Member[]>(admin ? "/members" : null);
  const [editing, setEditing] = useState<Rule | "new">();
  const [removing, setRemoving] = useState<Rule>();
  const [problem, setProblem] = useState("");
  const [busy, setBusy] = useState(false);
  async function save(work: () => Promise<unknown>, message: string) {
    if (busy) return;
    setBusy(true);
    setProblem("");
    try {
      await work();
      notify(message);
    } catch (e) {
      setProblem(errorMessage(e));
    } finally {
      await rules.refresh();
      setBusy(false);
    }
  }
  return (
    <>
      <PageHeading
        eyebrow="WHAT MAY HAPPEN WITHOUT YOU"
        title="Rules"
        description="They apply to every AI client and to the built-in chat. Block beats ask, and ask beats allow."
        action={
          admin ? (
            <button
              className="button primary"
              onClick={() => setEditing("new")}
            >
              <Plus size={16} />
              Add rule
            </button>
          ) : (
            <Badge tone="neutral">Read-only access</Badge>
          )
        }
      />
      {problem && <ErrorBox message={problem} />}
      {rules.error && <ErrorBox message={rules.error} retry={rules.refresh} />}
      {!rules.data && rules.loading && (
        <div className="panel loading-panel">
          <Spinner label="Loading rules" />
        </div>
      )}
      {rules.data && (
        <>
          <div className="panel rule-default">
            <label htmlFor="rule-default">
              When no rule covers a change
              <span className="field-hint">
                Looking something up never asks, unless a rule names the tool.
              </span>
            </label>
            <select
              id="rule-default"
              disabled={!admin || busy}
              value={rules.data.default}
              onChange={(event) =>
                void save(
                  () =>
                    api("/rules/default", {
                      method: "PUT",
                      body: { effect: event.target.value },
                    }),
                  "Saved.",
                )
              }
            >
              <option value="ask">Ask for approval</option>
              <option value="allow">Allow it</option>
            </select>
          </div>
          {rules.data.rules.length ? (
            <ul className="rule-list">
              {rules.data.rules.map((rule) => (
                <li
                  key={rule.id}
                  className={rule.enabled ? "" : "is-paused"}
                  aria-label={rule.name}
                >
                  <Badge tone={EFFECTS[rule.effect].tone}>
                    {EFFECTS[rule.effect].label}
                  </Badge>
                  <div>
                    <h2>{rule.name}</h2>
                    <p>{describeRule(rule, servers, members.data ?? [])}</p>
                  </div>
                  {admin ? (
                    <div className="rule-actions">
                      <button
                        className={`switch-label ${rule.enabled ? "is-on" : ""}`}
                        role="switch"
                        aria-checked={rule.enabled}
                        aria-label={`Use ${rule.name}`}
                        disabled={busy}
                        onClick={() =>
                          void save(() => {
                            const { id, ...fields } = rule;
                            return api(`/rules/${id}`, {
                              method: "PUT",
                              body: { ...fields, enabled: !rule.enabled },
                            });
                          }, `${rule.name} ${rule.enabled ? "paused" : "is on"}.`)
                        }
                      >
                        <span className="switch-track">
                          <span />
                        </span>
                        {rule.enabled ? "On" : "Paused"}
                      </button>
                      <button
                        className="icon-button"
                        aria-label={`Edit ${rule.name}`}
                        disabled={busy}
                        onClick={() => setEditing(rule)}
                      >
                        <Edit3 size={16} />
                      </button>
                      <button
                        className="icon-button"
                        aria-label={`Remove ${rule.name}`}
                        disabled={busy}
                        onClick={() => setRemoving(rule)}
                      >
                        <Trash2 size={16} />
                      </button>
                    </div>
                  ) : (
                    !rule.enabled && <Badge tone="neutral">Paused</Badge>
                  )}
                </li>
              ))}
            </ul>
          ) : (
            <div className="panel">
              <Empty icon={<ShieldCheck size={30} />} title="No rules yet.">
                <p>
                  {rules.data.default === "ask"
                    ? "Every change asks for approval. Add a rule to let small ones through, or to block some completely."
                    : "Every change goes through. Add a rule to ask first or to block some."}
                </p>
              </Empty>
            </div>
          )}
        </>
      )}
      {admin && <Alerts notify={notify} />}
      {editing && (
        <RuleForm
          rule={editing === "new" ? undefined : editing}
          servers={servers}
          members={members.data ?? []}
          onClose={() => setEditing(undefined)}
          onSaved={async () => {
            setEditing(undefined);
            await rules.refresh();
            notify("Rule saved.");
          }}
        />
      )}
      {removing && (
        <ConfirmModal
          title={`Remove ${removing.name}?`}
          description="Calls it covered follow the other rules from now on. Requests that already wait stay as they are."
          label="Remove rule"
          onClose={() => setRemoving(undefined)}
          onConfirm={async () => {
            await api(`/rules/${removing.id}`, { method: "DELETE" });
            await rules.refresh();
            notify("Rule removed.");
          }}
        />
      )}
    </>
  );
}

function Checks({
  legend,
  options,
  chosen,
  disabled,
  onChange,
}: {
  legend: string;
  options: { id: string; label: string; hint?: string }[];
  chosen: string[];
  disabled: boolean;
  onChange: (ids: string[]) => void;
}) {
  return (
    <fieldset className="check-group">
      <legend className="sr-only">{legend}</legend>
      {options.map((option) => (
        <label className="checkbox-label" key={option.id}>
          <input
            type="checkbox"
            disabled={disabled}
            checked={chosen.includes(option.id)}
            onChange={(event) =>
              onChange(
                event.target.checked
                  ? [...chosen, option.id]
                  : chosen.filter((id) => id !== option.id),
              )
            }
          />
          <span>
            {option.label}
            {option.hint && <span className="field-hint">{option.hint}</span>}
          </span>
        </label>
      ))}
    </fieldset>
  );
}

function RuleForm({
  rule,
  servers,
  members,
  onClose,
  onSaved,
}: {
  rule?: Rule;
  servers: Server[];
  members: Member[];
  onClose: () => void;
  onSaved: () => Promise<void>;
}) {
  const [draft, setDraft] = useState<Omit<Rule, "id">>(() => {
    if (!rule) return BLANK;
    const { id: _, ...fields } = rule;
    return fields;
  });
  const [someConnections, setSomeConnections] = useState(
    draft.connections.length > 0,
  );
  const [someTools, setSomeTools] = useState(draft.tools.length > 0);
  const [trial, setTrial] = useState<RuleTrial>();
  const [busy, setBusy] = useState<"save" | "try">();
  const [error, setError] = useState("");
  const working = useRef(false);
  const currencies = useMemo(
    () => [
      ...new Set(
        [draft.currency, ...servers.map((server) => server.store?.currency)]
          .filter((currency): currency is string => !!currency)
          .sort(),
      ),
    ],
    [servers, draft.currency],
  );
  const tools = useMemo(() => {
    const found = new Map<string, boolean>();
    for (const server of servers)
      if (!someConnections || draft.connections.includes(String(server.id)))
        for (const tool of server.tools ?? [])
          found.set(tool.name, !!tool.changes || !!found.get(tool.name));
    // A tool that no connection offers any more stays visible, so it can be removed.
    for (const name of draft.tools) if (!found.has(name)) found.set(name, true);
    return [...found]
      .sort(([a, x], [b, y]) => Number(y) - Number(x) || a.localeCompare(b))
      .map(([name, changes]) => ({
        id: name,
        label: name,
        hint: changes ? undefined : "Only looks things up",
      }));
  }, [servers, someConnections, draft.connections, draft.tools]);
  function change(fields: Partial<Omit<Rule, "id">>) {
    setDraft((current) => ({ ...current, ...fields }));
    setTrial(undefined);
  }
  function body() {
    if (someConnections && !draft.connections.length)
      throw new Error("Choose at least one connection.");
    if (someTools && !draft.tools.length)
      throw new Error("Choose at least one tool.");
    const money = !!draft.amount || !!draft.daily_amount;
    return {
      ...draft,
      connections: someConnections ? draft.connections : [],
      tools: someTools ? draft.tools : [],
      currency: money ? (draft.currency ?? currencies[0] ?? null) : null,
      second_person: draft.effect === "ask" && draft.second_person,
    };
  }
  async function run(kind: "save" | "try") {
    if (working.current) return;
    working.current = true;
    setBusy(kind);
    setError("");
    try {
      const fields = body();
      if (kind === "try")
        setTrial(
          await api<RuleTrial>("/rules/try", {
            method: "POST",
            body: {
              rule: { ...fields, name: fields.name.trim() || "New rule" },
              ...(rule ? { replaces: rule.id } : {}),
            },
          }),
        );
      else {
        await api(rule ? `/rules/${rule.id}` : "/rules", {
          method: rule ? "PUT" : "POST",
          body: fields,
        });
        await onSaved();
      }
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      working.current = false;
      setBusy(undefined);
    }
  }
  const side = draft.effect === "allow" ? "Up to" : "Above";
  const number = (value: string) => value.trim() || null;
  return (
    <Modal
      title={rule ? "Edit rule" : "Add a rule"}
      wide
      busy={!!busy}
      onClose={onClose}
    >
      <form
        className="rule-form"
        onSubmit={(event: FormEvent) => {
          event.preventDefault();
          void run("save");
        }}
      >
        <label>
          Name
          <input
            required
            maxLength={100}
            disabled={!!busy}
            value={draft.name}
            onChange={(e) => change({ name: e.target.value })}
            placeholder="Large refunds"
          />
        </label>
        <label>
          What should happen
          <select
            disabled={!!busy}
            value={draft.effect}
            onChange={(e) =>
              change({ effect: e.target.value as Rule["effect"] })
            }
          >
            <option value="ask">Ask for approval</option>
            <option value="allow">Allow without asking</option>
            <option value="block">Block</option>
          </select>
        </label>
        <label>
          Where
          <select
            disabled={!!busy}
            value={someConnections ? "some" : "all"}
            onChange={(e) => {
              setSomeConnections(e.target.value === "some");
              setTrial(undefined);
            }}
          >
            <option value="all">Every connection</option>
            <option value="some">Only some connections</option>
          </select>
        </label>
        {someConnections && (
          <Checks
            legend="Connections"
            disabled={!!busy}
            options={servers.map((server) => ({
              id: String(server.id),
              label: server.name,
            }))}
            chosen={draft.connections}
            onChange={(connections) => change({ connections })}
          />
        )}
        <label>
          For
          <select
            disabled={!!busy}
            value={someTools ? "some" : "all"}
            onChange={(e) => {
              setSomeTools(e.target.value === "some");
              setTrial(undefined);
            }}
          >
            <option value="all">Every tool that makes changes</option>
            <option value="some">Only some tools</option>
          </select>
        </label>
        {someTools && (
          <Checks
            legend="Tools"
            disabled={!!busy}
            options={tools}
            chosen={draft.tools}
            onChange={(chosen) => change({ tools: chosen })}
          />
        )}
        <label>
          Used by
          <select
            disabled={!!busy}
            value={draft.people.who}
            onChange={(e) =>
              change({
                people: {
                  who: e.target.value as Rule["people"]["who"],
                  ids: draft.people.ids,
                },
              })
            }
          >
            <option value="everyone">Everyone</option>
            <option value="members">Members</option>
            <option value="administrators">Administrators</option>
            <option value="only">Only some people</option>
            <option value="except">Everyone except some people</option>
          </select>
        </label>
        {["only", "except"].includes(draft.people.who) && (
          <Checks
            legend="People"
            disabled={!!busy}
            options={members.map((member) => ({
              id: String(member.id),
              label: member.name,
              hint: member.email,
            }))}
            chosen={draft.people.ids}
            onChange={(ids) =>
              change({ people: { who: draft.people.who, ids } })
            }
          />
        )}
        <fieldset className="limit-group">
          <legend>{side} these limits (optional)</legend>
          <label>
            Amount of one change
            <input
              inputMode="decimal"
              disabled={!!busy}
              value={draft.amount ?? ""}
              onChange={(e) => change({ amount: number(e.target.value) })}
              placeholder="500"
            />
          </label>
          <label>
            Amount in one day
            <input
              inputMode="decimal"
              disabled={!!busy}
              value={draft.daily_amount ?? ""}
              onChange={(e) => change({ daily_amount: number(e.target.value) })}
              placeholder="2000"
            />
          </label>
          <label>
            Currency
            <select
              disabled={!!busy || !currencies.length}
              value={draft.currency ?? currencies[0] ?? ""}
              onChange={(e) => change({ currency: e.target.value })}
            >
              {currencies.length ? (
                currencies.map((currency) => (
                  <option key={currency}>{currency}</option>
                ))
              ) : (
                <option value="">No store yet</option>
              )}
            </select>
          </label>
          <label>
            Size in percent
            <input
              inputMode="decimal"
              disabled={!!busy}
              value={draft.percent ?? ""}
              onChange={(e) => change({ percent: number(e.target.value) })}
              placeholder="20"
            />
          </label>
          <label>
            Times in one day
            <input
              type="number"
              min={0}
              max={1000000}
              disabled={!!busy}
              value={draft.daily_calls ?? ""}
              onChange={(e) =>
                change({
                  daily_calls:
                    e.target.value === "" ? null : Number(e.target.value),
                })
              }
              placeholder="10"
            />
          </label>
          <p className="field-hint">
            Refunds and fixed coupons have an amount. Price, stock and refund
            changes have a size, compared with the value before. With several
            limits, all of them have to be true.
          </p>
        </fieldset>
        {draft.effect === "ask" && (
          <label className="checkbox-label">
            <input
              type="checkbox"
              disabled={!!busy}
              checked={draft.second_person}
              onChange={(e) => change({ second_person: e.target.checked })}
            />
            <span>
              Someone else has to approve
              <span className="field-hint">
                Administrators cannot approve what they asked for themselves.
              </span>
            </span>
          </label>
        )}
        <p className="rule-sentence" role="status">
          {describeRule(
            {
              ...draft,
              connections: someConnections ? draft.connections : [],
              tools: someTools ? draft.tools : [],
              currency: draft.currency ?? currencies[0] ?? null,
              second_person: draft.effect === "ask" && draft.second_person,
            },
            servers,
            members,
          )}
        </p>
        {trial && <Trial trial={trial} effect={draft.effect} />}
        {error && <ErrorBox message={error} />}
        <div className="modal-actions">
          <button
            type="button"
            className="button secondary rule-try"
            disabled={!!busy}
            onClick={() => void run("try")}
          >
            {busy === "try" ? (
              <Spinner label="Checking past calls" />
            ) : (
              <>
                <FlaskConical size={16} />
                Try on the last 30 days
              </>
            )}
          </button>
          <button
            type="button"
            className="button secondary"
            disabled={!!busy}
            onClick={onClose}
          >
            Cancel
          </button>
          <button className="button primary" disabled={!!busy}>
            {busy === "save" ? <Spinner label="Saving" /> : "Save rule"}
          </button>
        </div>
      </form>
    </Modal>
  );
}

function Trial({
  trial,
  effect,
}: {
  trial: RuleTrial;
  effect: Rule["effect"];
}) {
  const past = { allow: "allowed", ask: "asked about", block: "blocked" };
  return (
    <section className="rule-trial" aria-label="Result of the trial">
      <strong>
        {trial.checked === 0
          ? "No calls like this in the last 30 days, so there is nothing to compare."
          : `It would have ${past[effect]} ${trial.matched} of ${trial.checked} past ${trial.checked === 1 ? "call" : "calls"}.`}
      </strong>
      {!trial.complete && (
        <p className="field-hint">Only the latest 5,000 calls were checked.</p>
      )}
      {trial.examples.length > 0 && (
        <ul>
          {trial.examples.slice(0, 5).map((item, index) => (
            <li key={index}>
              <code>{item.tool}</code>
              <span>
                {[
                  item.amount && `${item.amount} ${item.currency ?? ""}`.trim(),
                  item.percent && `${item.percent}%`,
                  item.user_name,
                  date(item.timestamp),
                ]
                  .filter(Boolean)
                  .join(", ")}
              </span>
              {item.effect !== effect && (
                <span>
                  {item.effect === "block"
                    ? "Another rule blocks it"
                    : "Another rule asks"}
                </span>
              )}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

const KINDS = { slack: "Slack", webhook: "Webhook", email: "Email" } as const;

function Alerts({ notify }: { notify: (message: string) => void }) {
  const alerts = useResource<{
    email_ready: boolean;
    channels: AlertChannel[];
  }>("/alerts");
  const [adding, setAdding] = useState(false);
  const [secret, setSecret] = useState("");
  const [busy, setBusy] = useState("");
  const [problem, setProblem] = useState("");
  async function act(id: string, work: () => Promise<unknown>, done: string) {
    if (busy) return;
    setBusy(id);
    setProblem("");
    try {
      await work();
      notify(done);
    } catch (e) {
      setProblem(errorMessage(e));
    } finally {
      await alerts.refresh();
      setBusy("");
    }
  }
  return (
    <section className="panel alert-panel" aria-labelledby="alerts-title">
      <div className="panel-heading">
        <div>
          <h2 id="alerts-title">Alerts</h2>
          <p className="muted">
            Hear about requests that wait for approval, wherever your team is.
          </p>
        </div>
        <button
          className="button secondary small"
          onClick={() => setAdding(true)}
        >
          <Plus size={15} />
          Add alert
        </button>
      </div>
      {problem && <ErrorBox message={problem} />}
      {alerts.error && (
        <ErrorBox message={alerts.error} retry={alerts.refresh} />
      )}
      {alerts.data?.channels.length === 0 && (
        <p className="muted alert-empty">
          <BellRing size={16} aria-hidden="true" />
          No alerts yet. Requests only appear in Approvals.
        </p>
      )}
      <ul>
        {alerts.data?.channels.map((channel) => (
          <li key={channel.id}>
            <div>
              <strong>{channel.name}</strong>
              <p>
                {KINDS[channel.kind]}, {channel.target}
                {channel.last_sent_at &&
                  `, last sent ${date(channel.last_sent_at)}`}
              </p>
              {channel.last_error && (
                <p className="alert-error">{channel.last_error}</p>
              )}
            </div>
            <div className="alert-actions">
              <button
                className="text-button"
                disabled={!!busy}
                onClick={() =>
                  void act(
                    channel.id,
                    () => api(`/alerts/${channel.id}/test`, { method: "POST" }),
                    "Test message sent.",
                  )
                }
              >
                {busy === channel.id ? <Spinner label="Working" /> : "Send test"}
              </button>
              <button
                className={`switch-label ${channel.enabled ? "is-on" : ""}`}
                role="switch"
                aria-checked={channel.enabled}
                aria-label={`Use ${channel.name}`}
                disabled={!!busy}
                onClick={() =>
                  void act(
                    channel.id,
                    () =>
                      api(`/alerts/${channel.id}`, {
                        method: "PATCH",
                        body: { enabled: !channel.enabled },
                      }),
                    `${channel.name} ${channel.enabled ? "paused" : "is on"}.`,
                  )
                }
              >
                <span className="switch-track">
                  <span />
                </span>
                {channel.enabled ? "On" : "Paused"}
              </button>
              <button
                className="icon-button"
                aria-label={`Remove ${channel.name}`}
                disabled={!!busy}
                onClick={() =>
                  void act(
                    channel.id,
                    () => api(`/alerts/${channel.id}`, { method: "DELETE" }),
                    "Alert removed.",
                  )
                }
              >
                <Trash2 size={16} />
              </button>
            </div>
          </li>
        ))}
      </ul>
      {adding && (
        <AlertForm
          emailReady={!!alerts.data?.email_ready}
          onClose={() => setAdding(false)}
          onSaved={async (created) => {
            setAdding(false);
            setSecret(created ?? "");
            await alerts.refresh();
            notify("Alert added. Send a test to check it.");
          }}
        />
      )}
      {secret && (
        <Modal title="Signing secret" onClose={() => setSecret("")}>
          <p>
            Your receiver can use this to check that a message came from Reeve.
            It is shown once.
          </p>
          <pre tabIndex={0}>{secret}</pre>
          <div className="modal-actions">
            <CopyButton value={secret} label="Copy secret" />
            <button className="button primary" onClick={() => setSecret("")}>
              Done
            </button>
          </div>
        </Modal>
      )}
    </section>
  );
}

function AlertForm({
  emailReady,
  onClose,
  onSaved,
}: {
  emailReady: boolean;
  onClose: () => void;
  onSaved: (secret: string | null) => Promise<void>;
}) {
  const [kind, setKind] = useState<AlertChannel["kind"]>("slack");
  const [name, setName] = useState("");
  const [target, setTarget] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const email = kind === "email";
  return (
    <Modal title="Add an alert" busy={busy} onClose={onClose}>
      <form
        onSubmit={async (event: FormEvent) => {
          event.preventDefault();
          if (busy) return;
          setBusy(true);
          setError("");
          try {
            const created = await api<{ secret: string | null }>("/alerts", {
              method: "POST",
              body: {
                kind,
                name: name.trim() || KINDS[kind],
                ...(email ? { email: target } : { url: target }),
              },
            });
            await onSaved(created.secret);
          } catch (e) {
            setError(errorMessage(e));
            setBusy(false);
          }
        }}
      >
        <label>
          Send to
          <select
            disabled={busy}
            value={kind}
            onChange={(e) => {
              setKind(e.target.value as AlertChannel["kind"]);
              setTarget("");
            }}
          >
            <option value="slack">Slack</option>
            <option value="email">Email</option>
            <option value="webhook">Another service (webhook)</option>
          </select>
        </label>
        {email && !emailReady && (
          <p className="field-hint">
            Email needs a mail server first. Set REEVE_SMTP_URL and
            REEVE_EMAIL_FROM.
          </p>
        )}
        <label>
          {email ? "Email address" : "Address"}
          <input
            required
            type={email ? "email" : "url"}
            disabled={busy}
            maxLength={2048}
            autoComplete="off"
            value={target}
            onChange={(e) => setTarget(e.target.value)}
            placeholder={
              email
                ? "team@example.com"
                : kind === "slack"
                  ? "https://hooks.slack.com/services/..."
                  : "https://example.com/reeve"
            }
          />
          {kind === "slack" && (
            <span className="field-hint">
              Create an incoming webhook for your channel in Slack, and paste
              its address.
            </span>
          )}
        </label>
        <label>
          Name (optional)
          <input
            disabled={busy}
            maxLength={100}
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="Store team"
          />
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
            {busy ? <Spinner label="Saving" /> : "Add alert"}
          </button>
        </div>
      </form>
    </Modal>
  );
}
