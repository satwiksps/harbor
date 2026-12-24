import {
  ArrowRight,
  Ban,
  CircleAlert,
  CircleCheck,
  CircleHelp,
  Clock,
  Undo2,
} from "lucide-react";
import { healthy } from "./api";
import type { Change, Server } from "./api";

/** A value before and after. */
export function Entry({ change }: { change: Change }) {
  return (
    <span className="entry">
      {change.from !== null && (
        <>
          <del>
            <span className="sr-only">Now </span>
            {change.from}
          </del>
          <ArrowRight size={13} aria-hidden="true" />
        </>
      )}
      <ins>
        <span className="sr-only">After </span>
        {change.to ?? "none"}
      </ins>
    </span>
  );
}

export function timeLeft(moment: string) {
  const hours = (Date.parse(moment) - Date.now()) / 3_600_000;
  if (hours < 1) return "less than an hour left";
  const whole = Math.round(hours);
  return whole === 1 ? "1 hour left" : `${whole} hours left`;
}

type Look = [label: string, tone: string, icon: typeof Ban];
const CALLS: Record<string, Look> = {
  success: ["Done", "is-good", CircleCheck],
  waiting: ["Asked for approval", "", Clock],
  pending: ["In progress", "", Clock],
  denied: ["Blocked", "", Ban],
  cancelled: ["Cancelled", "", Ban],
  tool_error: ["Failed", "is-bad", CircleAlert],
  error: ["Connection failed", "is-bad", CircleAlert],
  invalid_arguments: ["Wrong arguments", "is-bad", CircleAlert],
  timeout: ["Timed out", "is-bad", CircleHelp],
  other: ["Other", "", CircleHelp],
};
const REQUESTS: Record<string, Look> = {
  waiting: ["Waiting", "is-waiting", Clock],
  running: ["Running", "is-waiting", Clock],
  done: ["Approved", "is-good", CircleCheck],
  failed: ["Approved, but failed", "is-bad", CircleAlert],
  unclear: ["Outcome unknown", "is-bad", CircleHelp],
  rejected: ["Turned down", "", Undo2],
  expired: ["Expired", "", Clock],
};

export const callOutcomes = Object.entries(CALLS)
  .filter(([id]) => id !== "other")
  .map(([id, [label]]) => ({ id, label }));

function Look({ look: [label, tone, Icon] }: { look: Look }) {
  return (
    <span className={`state ${tone}`}>
      <Icon size={15} aria-hidden="true" />
      {label}
    </span>
  );
}
export function CallState({ outcome }: { outcome: string }) {
  return <Look look={CALLS[outcome] ?? [outcome, "", CircleHelp]} />;
}
export function RequestState({ status }: { status: string }) {
  return <Look look={REQUESTS[status] ?? [status, "", CircleHelp]} />;
}
export function ConnectionState({ server }: { server: Server }) {
  return (
    <Look
      look={
        !server.enabled
          ? ["Paused", "", Ban]
          : healthy(server)
            ? ["Connected", "is-good", CircleCheck]
            : ["Not reachable", "is-bad", CircleAlert]
      }
    />
  );
}

/** What a call did, for someone who does not know the names of tools. */
export function inWords(call: {
  title?: string | null;
  tool?: string | null;
  tool_name: string;
}) {
  if (call.title) return call.title;
  const name = (call.tool ?? call.tool_name).replaceAll("_", " ").trim();
  return name.slice(0, 1).toUpperCase() + name.slice(1);
}

/** The time today, the date before that. */
export function when(moment: string) {
  const value = new Date(moment);
  const today = value.toDateString() === new Date().toDateString();
  return value.toLocaleString(
    undefined,
    today
      ? { hour: "2-digit", minute: "2-digit" }
      : { day: "numeric", month: "short" },
  );
}
