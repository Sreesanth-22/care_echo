import { useEffect, useState } from "react";
import Button from "./Button";

const ROLE_LABEL = { nurse: "Nurse", junior_doctor: "Jr. doctor", senior_doctor: "Sr. doctor" };

/** A value as a clinician reads it: Yes/No, a medication row, a list. */
export function formatValue(v) {
  if (v === null || v === undefined || v === "") return "(empty)";
  if (v === true) return "Yes";
  if (v === false) return "No";
  if (Array.isArray(v)) return v.map(formatValue).join(", ");
  if (typeof v === "object") {
    if ("answer" in v) {
      const a = v.answer === true ? "Yes" : v.answer === false ? "No" : "Not said";
      return v.details ? `${a}: ${v.details}` : a;
    }
    if ("drug" in v) {
      const dose = ["morning", "afternoon", "evening", "night"].map((k) => v[k] || "0").join("-");
      return `${v.drug}  ${dose}${v.duration ? `  for ${v.duration}` : ""}`;
    }
    return Object.entries(v).map(([k, x]) => `${k}: ${formatValue(x)}`).join(", ");
  }
  return String(v);
}

function when(iso) {
  if (!iso) return "";
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? "" : d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

/**
 * Two or more recordings gave different values for one field (or one drug).
 * The clinician uses one, or types a different value; either locks the field.
 */
export default function ConflictDialog({ open, conflictKey, conflict, label, busy, error, onPick, onCancel, readOnly }) {
  const [typed, setTyped] = useState("");
  useEffect(() => {
    if (open) setTyped("");
  }, [open, conflictKey]);
  if (!open || !conflict) return null;

  const candidates = conflict.candidates || [];
  const isRow = Boolean(conflict.row);
  const resolved = conflict.status === "resolved";

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 px-4"
      onMouseDown={(e) => e.target === e.currentTarget && !busy && onCancel()}
      onKeyDown={(e) => e.key === "Escape" && !busy && onCancel()}
    >
      <div className="w-full max-w-lg rounded-lg border border-[var(--border-card)] bg-[var(--surface-card)] p-5 shadow-xl">
        <h2 className="text-base font-semibold text-[var(--text-heading)]">
          {label}
          {isRow ? `: ${conflict.row}` : ""}
        </h2>
        <p className="mt-1 text-sm text-[var(--text-label)]">
          {resolved
            ? `Chosen by ${conflict.by || "a clinician"}${conflict.at ? ` at ${when(conflict.at)}` : ""}. You can change it until the note is signed.`
            : "The recordings gave different values. Use the right one, or type a different value."}
        </p>

        <ul className="mt-4 space-y-2">
          {candidates.map((c, i) => {
            const chosen = resolved && conflict.chosen === i;
            return (
              <li
                key={i}
                className={`rounded-lg border px-3 py-2 ${chosen ? "border-[var(--success)] bg-[var(--success-surface,#eefaf2)]" : "border-[var(--border-soft)]"}`}
              >
                <div className="flex items-start justify-between gap-3">
                  <div className="min-w-0">
                    <div className="text-[14px] font-semibold text-[var(--text-primary)] break-words">{formatValue(c.value)}</div>
                    <div className="mt-0.5 text-[11.5px] text-[var(--text-secondary)]">
                      {ROLE_LABEL[c.role] || c.role || "Earlier value"}
                      {c.take ? `, take ${c.take}` : ""}
                      {c.at ? `, ${when(c.at)}` : ""}
                    </div>
                    {c.quote ? (
                      <div className="mt-1 text-[12px] italic text-[var(--text-label)]">“{c.quote}”</div>
                    ) : null}
                  </div>
                  {!readOnly && (
                    <Button size="sm" disabled={busy || chosen} onClick={() => onPick(conflictKey, i, null)}>
                      {chosen ? "In use" : "Use this"}
                    </Button>
                  )}
                </div>
              </li>
            );
          })}
        </ul>

        {!readOnly && !isRow && (
          <form
            className="mt-4 flex gap-2"
            onSubmit={(e) => {
              e.preventDefault();
              if (typed.trim()) onPick(conflictKey, null, typed.trim());
            }}
          >
            <input
              type="text"
              value={typed}
              disabled={busy}
              onChange={(e) => setTyped(e.target.value)}
              placeholder="Type a different value"
              className="min-w-0 flex-1 rounded-lg border border-[var(--border-input)] bg-[var(--surface-card)] px-3 py-2 text-sm focus:border-[var(--primary)] focus:outline-none disabled:opacity-60"
            />
            <Button type="submit" size="sm" disabled={busy || !typed.trim()}>
              Use typed
            </Button>
          </form>
        )}
        {isRow && !readOnly && (
          <p className="mt-3 text-[12px] text-[var(--text-secondary)]">
            To use a different dose, close this and edit the row in the medications table.
          </p>
        )}

        {error && (
          <p className="mt-2 text-sm text-red-700" role="alert">
            {error}
          </p>
        )}
        <div className="mt-5 flex justify-end">
          <button
            type="button"
            onClick={onCancel}
            disabled={busy}
            className="rounded-md px-3 py-2 text-sm font-medium text-[var(--text-label)] hover:bg-[var(--surface-hover)] disabled:opacity-50"
          >
            Close
          </button>
        </div>
      </div>
    </div>
  );
}
