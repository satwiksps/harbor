import { ArrowRight } from "lucide-react";
import type { Change } from "./api";

/** The values before and after, as in the console's approvals and in chat. */
export function Changes({ changes }: { changes: Change[] }) {
  if (!changes.length) return null;
  return (
    <dl className="change-list">
      {changes.map((change, index) => (
        <div key={`${change.label}-${index}`}>
          <dt>{change.label}</dt>
          <dd>
            {change.from !== null && (
              <>
                <del>
                  <span className="sr-only">Now: </span>
                  {change.from}
                </del>
                <ArrowRight size={14} aria-hidden="true" />
              </>
            )}
            <ins>
              <span className="sr-only">After: </span>
              {change.to ?? "none"}
            </ins>
          </dd>
        </div>
      ))}
    </dl>
  );
}
