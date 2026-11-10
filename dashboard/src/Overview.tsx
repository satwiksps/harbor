import { useState } from "react";
import type { ReactNode } from "react";
import { Circle, CircleCheck } from "lucide-react";
import { healthy, isStore } from "./api";
import type { Approval, OverviewData, Page, Server, User } from "./api";
import { CallState, ConnectionState, Entry, timeLeft, when } from "./parts";
import { ErrorBox, PageHead, Spinner, useResource } from "./ui";

const RANGES = [7, 30] as const;

function Waiting({ user, requests }: { user: User; requests: Page<Approval> }) {
  const admin = user.role === "admin";
  const { items, total } = requests;
  if (!total)
    return (
      <div className="sheet waiting-none">
        <CircleCheck size={18} aria-hidden="true" />
        {admin
          ? "Nothing is waiting for you."
          : "None of your requests is waiting."}
      </div>
    );
  const shown = items.slice(0, 3);
  return (
    <section className="sheet waiting" aria-labelledby="waiting">
      <div className="sheet-head">
        <h2 id="waiting">
          {admin
            ? `${total} ${total === 1 ? "change is" : "changes are"} waiting for you`
            : `${total} of your requests ${total === 1 ? "is" : "are"} waiting for an administrator`}
        </h2>
        {total > shown.length && (
          <a className="sheet-link" href="#approvals">
            See all {total}
          </a>
        )}
      </div>
      {shown.map((item) => (
        <article className="waiting-row" key={item.id}>
          <div>
            <h3>{item.title}</h3>
            <p>
              {item.own ? "You" : item.requested_by} through {item.client},{" "}
              {timeLeft(item.expires_at)}
            </p>
          </div>
          {item.changes[0] ? <Entry change={item.changes[0]} /> : <span />}
          <a
            className="button secondary"
            href={`#approvals/${item.id}`}
            aria-label={`${admin ? "Review" : "Open"}: ${item.title}`}
          >
            {admin ? "Review" : "Open"}
          </a>
        </article>
      ))}
    </section>
  );
}

function Columns({
  title,
  unit,
  total,
  days,
  quiet = false,
}: {
  title: string;
  unit: [string, string];
  total: number;
  days: { date: string; count: number }[];
  quiet?: boolean;
}) {
  const most = Math.max(1, ...days.map((day) => day.count));
  const name = (value: string, options: Intl.DateTimeFormatOptions) =>
    new Date(`${value}T12:00:00`).toLocaleDateString(undefined, options);
  const few = days.length <= 7;
  const highest = days.findIndex((day) => day.count === most);
  return (
    <div className="measure">
      <h2>{title}</h2>
      <strong>{total.toLocaleString()}</strong>
      <div className={`columns ${quiet ? "is-quiet" : ""}`} aria-hidden="true">
        {days.map((day, index) => (
          <div
            className={`column ${day.count ? "" : "is-zero"}`}
            key={day.date}
          >
            <i style={{ height: `${(day.count / most) * 100}%` }} />
            {index === highest && (
              <span className="column-most">{day.count.toLocaleString()}</span>
            )}
            <span className="column-tip">
              <b>
                {day.count.toLocaleString()} {unit[day.count === 1 ? 0 : 1]}
              </b>
              {name(day.date, {
                weekday: "short",
                day: "numeric",
                month: "short",
              })}
            </span>
          </div>
        ))}
      </div>
      <div className="columns-axis" aria-hidden="true">
        {few ? (
          days.map((day) => (
            <span key={day.date}>{name(day.date, { weekday: "narrow" })}</span>
          ))
        ) : (
          <>
            <span style={{ textAlign: "left" }}>
              {name(days[0].date, { day: "numeric", month: "short" })}
            </span>
            <span style={{ textAlign: "right" }}>Today</span>
          </>
        )}
      </div>
      <div className="sr-only">
        <table>
          <caption>{title} by day</caption>
          <tbody>
            {days.map((day) => (
              <tr key={day.date}>
                <th>{name(day.date, { dateStyle: "long" })}</th>
                <td>{day.count}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function Step({
  done,
  title,
  children,
  action,
}: {
  done: boolean;
  title: string;
  children: ReactNode;
  action: ReactNode;
}) {
  return (
    <li className={done ? "is-done" : ""}>
      {done ? (
        <CircleCheck size={20} aria-label="Done" />
      ) : (
        <Circle size={20} aria-label="To do" />
      )}
      <div>
        <h3>{title}</h3>
        {!done && <p>{children}</p>}
      </div>
      {!done && action}
    </li>
  );
}

function Start({ servers, data }: { servers: Server[]; data: OverviewData }) {
  return (
    <section className="sheet" aria-labelledby="start">
      <div className="sheet-head">
        <h2 id="start">Get started</h2>
      </div>
      <ol className="start-list">
        <Step
          done={servers.some(isStore)}
          title="Connect your store"
          action={
            <a className="button primary" href="#stores">
              Connect a store
            </a>
          }
        >
          Its address and an API key are enough. There is no plugin to install.
        </Step>
        <Step
          done={!!data.setup?.has_client}
          title="Connect your AI client"
          action={
            <a className="button secondary" href="#clients">
              Show the address
            </a>
          }
        >
          Add one address to Claude, ChatGPT, Cursor or VS Code, then sign in.
        </Step>
        <Step
          done={!!data.setup?.has_rules}
          title="Decide what may happen without you"
          action={
            <a className="button secondary" href="#rules">
              Add a rule
            </a>
          }
        >
          Until you add a rule, every change waits for your approval.
        </Step>
        <Step
          done={!!data.setup?.has_team}
          title="Invite your team"
          action={
            <a className="button secondary" href="#people">
              Invite someone
            </a>
          }
        >
          Each person gets their own access, and you see who did what.
        </Step>
      </ol>
    </section>
  );
}

export function Overview({
  user,
  servers,
  requests,
}: {
  user: User;
  servers?: Server[];
  requests?: Page<Approval>;
}) {
  const [range, setRange] = useState<(typeof RANGES)[number]>(7);
  const zone = Intl.DateTimeFormat().resolvedOptions().timeZone;
  const overview = useResource<OverviewData>(
    `/overview?days=${range}&zone=${encodeURIComponent(zone)}`,
  );
  const data = overview.data;
  const admin = user.role === "admin";
  const quiet = data && !data.changes && !data.lookups;
  const fresh = admin && quiet && servers;
  return (
    <>
      <PageHead title="Overview">
        {data && !fresh && (
          <div className="segments" role="group" aria-label="Period">
            {RANGES.map((days) => (
              <button
                type="button"
                key={days}
                aria-pressed={range === days}
                onClick={() => setRange(days)}
              >
                {days} days
              </button>
            ))}
          </div>
        )}
      </PageHead>
      {overview.error && (
        <ErrorBox message={overview.error} retry={overview.refresh} />
      )}
      {requests && !(fresh && !requests.total) && (
        <Waiting user={user} requests={requests} />
      )}
      {!data ? (
        overview.loading && <Spinner label="Loading the overview" />
      ) : fresh ? (
        <Start servers={servers} data={data} />
      ) : (
        <>
          <section className="sheet week" aria-label={`Last ${range} days`}>
            <Columns
              title="Changes made"
              unit={["change", "changes"]}
              total={data.changes}
              days={data.days.map((day) => ({
                date: day.date,
                count: day.changes,
              }))}
            />
            <Columns
              quiet
              title="Look-ups"
              unit={["look-up", "look-ups"]}
              total={data.lookups}
              days={data.days.map((day) => ({
                date: day.date,
                count: day.lookups,
              }))}
            />
            <div className="measure">
              <h2>Did not go through</h2>
              <strong>
                {(
                  data.blocked +
                  data.turned_down +
                  data.failed
                ).toLocaleString()}
              </strong>
              <dl className="stopped">
                <div>
                  <dt>Blocked by rules or access</dt>
                  <dd>{data.blocked}</dd>
                </div>
                <div>
                  <dt>Turned down by a person</dt>
                  <dd>{data.turned_down}</dd>
                </div>
                <div>
                  <dt>Failed</dt>
                  <dd>{data.failed}</dd>
                </div>
              </dl>
            </div>
          </section>
          <div className="overview-pair">
            <section className="sheet" aria-labelledby="recent">
              <div className="sheet-head">
                <h2 id="recent">Latest changes</h2>
                <a className="sheet-link" href="#activity">
                  All activity
                </a>
              </div>
              <table className="ledger">
                <tbody>
                  {data.recent.map((change) => (
                    <tr key={change.id}>
                      <td>
                        <time dateTime={change.timestamp}>
                          {when(change.timestamp)}
                        </time>
                      </td>
                      <td>
                        <strong>{change.title}</strong>
                        <small>
                          {change.user_name}
                          {change.client && ` through ${change.client}`}
                          {change.approved_by
                            ? `, approved by ${change.approved_by}`
                            : change.rule && `, by the rule “${change.rule}”`}
                          {change.error &&
                            // The rule above already says why.
                            !(change.outcome === "denied" && change.rule) && (
                              <span>{change.error}</span>
                            )}
                        </small>
                      </td>
                      <td>
                        <CallState outcome={change.outcome} />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </section>
            <section className="sheet" aria-labelledby="stores">
              <div className="sheet-head">
                <h2 id="stores">Stores and services</h2>
                <a className="sheet-link" href="#stores">
                  {admin ? "Manage" : "View"}
                </a>
              </div>
              {servers?.map((server) => (
                <div className="store-row" key={server.id}>
                  <strong>{server.name}</strong>
                  <ConnectionState server={server} />
                  <small
                    className={
                      server.enabled && !healthy(server) ? "is-bad" : ""
                    }
                  >
                    {server.enabled && !healthy(server) && server.last_error
                      ? server.last_error
                      : `${isStore(server) ? "WooCommerce" : "MCP server"}, ${server.tools.length} tools`}
                  </small>
                </div>
              ))}
            </section>
          </div>
        </>
      )}
    </>
  );
}
