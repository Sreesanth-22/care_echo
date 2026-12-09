import { useState } from "react";
import { Icon } from "./ui";

/**
 * Medical terms (from the department's list) found in a field (correction layer). The text above is never
 * changed; the chips only say what each phrase was read as.
 *
 *   green  a known term, or a term a clinician picked for this visit
 *   amber  unclear: tap to pick the closest term or keep the words as said
 *   grey   kept as said
 */

const CATEGORY = { symptom: "Symptom", sign: "Finding", diagnosis: "Diagnosis", test: "Test" };

function uniqueChips(chips) {
  const seen = new Set();
  return (chips || []).filter((c) => {
    const id = `${c.key}|${c.status}|${c.term_id || ""}|${c.negated ? 1 : 0}`;
    if (seen.has(id)) return false;
    seen.add(id);
    return true;
  });
}

export default function TermChips({ field, chips, onPick, disabled = false }) {
  const [open, setOpen] = useState(null);
  const [busy, setBusy] = useState(false);
  const list = uniqueChips(chips);
  if (list.length === 0) return null;

  const pick = async (chip, termId, keep) => {
    setBusy(true);
    try {
      await onPick?.(field, chip.key, termId, keep);
      setOpen(null);
    } finally {
      setBusy(false);
    }
  };

  const openChip = list.find((c) => `${c.key}|${c.status}` === open);
  const picked = (c) => c.status === "confirmed" || c.status === "kept";

  return (
    <div className="mt-1.5">
    <div className="flex flex-wrap items-center gap-1.5 text-[11.5px]" aria-label="Medical terms found">
      {list.map((chip) => {
        const id = `${chip.key}|${chip.status}`;
        const unclear = chip.status === "ambiguous";
        const isOpen = open === id;
        const label =
          chip.status === "kept"
            ? `“${chip.span}” as said`
            : unclear
            ? `“${chip.span}”?`
            : chip.negated
            ? `No ${/^[A-Z0-9]{2}/.test(chip.term) ? chip.term : chip.term.charAt(0).toLowerCase() + chip.term.slice(1)}`
            : chip.term;
        const tone = unclear
          ? "border-[var(--warning-border-strong)] bg-[var(--warning-surface)] text-[var(--warning-dark)]"
          : chip.status === "kept"
          ? "border-[var(--border-default)] bg-[var(--canvas)] text-[var(--text-secondary)]"
          : "border-[var(--success-border)] bg-[var(--success-surface)] text-[var(--success)]";
        const clickable = !disabled && (unclear || picked(chip));

        return (
          <span key={id}>
            <button
              type="button"
              disabled={!clickable}
              onClick={() => setOpen(isOpen ? null : id)}
              title={
                unclear
                  ? "Unclear term: tap to pick the closest match"
                  : picked(chip)
                  ? `Picked by a clinician. Tap to change.`
                  : `${CATEGORY[chip.category] || "Term"} recognised in “${chip.span}”`
              }
              aria-expanded={clickable ? isOpen : undefined}
              className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 font-bold ${tone} ${
                clickable ? "cursor-pointer hover:brightness-95" : "cursor-default"
              } ${isOpen ? "ring-2 ring-[var(--warning-border-strong)]" : ""}`}
            >
              {unclear ? <Icon.Alert size={11} /> : chip.status === "kept" ? <Icon.Lock size={10} /> : <Icon.Check size={11} />}
              {label}
              {clickable && <Icon.Chevron size={11} />}
            </button>

          </span>
        );
      })}
    </div>

    {openChip && (
      <div className="mt-1.5 rounded-md border border-[var(--warning-border)] bg-white p-2 text-[11.5px]">
        <div className="mb-1.5 font-bold text-[var(--warning-dark)]">“{openChip.span}” means:</div>
        <div className="flex flex-wrap gap-1.5">
          {(openChip.candidates || []).map((c) => (
            <button
              key={c.term_id}
              type="button"
              disabled={busy}
              onClick={() => pick(openChip, c.term_id, false)}
              title={CATEGORY[c.category] || ""}
              className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-1 text-[12px] font-semibold hover:bg-[var(--success-surface)] ${
                openChip.term_id === c.term_id
                  ? "border-[var(--success-border)] bg-[var(--success-surface)] text-[var(--success)]"
                  : "border-[var(--border-default)] bg-white text-[var(--text-heading)]"
              }`}
            >
              {c.term}
              <span className="text-[10.5px] font-medium text-[var(--text-tertiary)]">{CATEGORY[c.category] || ""}</span>
            </button>
          ))}
          <button
            type="button"
            disabled={busy}
            onClick={() => pick(openChip, null, true)}
            className="inline-flex items-center gap-1 rounded-full border border-[var(--border-default)] bg-[var(--canvas)] px-2.5 py-1 text-[12px] font-semibold text-[var(--text-secondary)] hover:bg-white"
          >
            <Icon.Lock size={10} /> Keep as said
          </button>
          {picked(openChip) && (
            <button
              type="button"
              disabled={busy}
              onClick={() => pick(openChip, null, false)}
              className="inline-flex items-center gap-1 rounded-full px-2 py-1 text-[12px] font-semibold text-[var(--text-secondary)] hover:bg-[var(--canvas)]"
            >
              <Icon.Undo size={11} /> Undo my pick
            </button>
          )}
        </div>
      </div>
    )}
    </div>
  );
}
