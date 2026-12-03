import { useState, useEffect, useRef } from "react";
import Button from "./Button";

/**
 * The down arrow beside a generate button. It opens a box to paste a transcript
 * and generate from that text — no recording and no speech-to-text; the text
 * goes straight to the note generator and is the only transcript used.
 *
 * Joined to the button on its left, so the two read as one split button. The
 * wrapper must be `relative` — the box opens upward from its left edge:
 *
 *   <div className="relative flex">
 *     <Button className="flex-1 rounded-r-none">Generate Note</Button>
 *     <PasteTranscript onSubmit={...} />
 *   </div>
 *
 * `onSubmit(text)` may be async. It returns true when the note was generated,
 * which closes the box; anything else keeps the pasted text so nothing is lost.
 */

/** Pasted text as transcript lines, the shape the recorder produces. Matches
 *  the server's split: one line per non-blank row, same text in both halves. */
export function linesFromText(text) {
  return text
    .split(/\r?\n/)
    .map((row) => row.trim())
    .filter(Boolean)
    .map((row) => ({ original: row, translated: row }));
}

function ChevronIcon() {
  return (
    <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="m6 9 6 6 6-6" />
    </svg>
  );
}

export default function PasteTranscript({ onSubmit, disabled = false, disabledReason, busy = false }) {
  const [open, setOpen] = useState(false);
  const [text, setText] = useState("");
  const rootRef = useRef(null);

  // Recording starts, or a generate begins: close rather than leave a box open
  // over a screen that has moved on.
  useEffect(() => {
    if (disabled) setOpen(false);
  }, [disabled]);

  useEffect(() => {
    if (!open) return;
    const onKey = (e) => e.key === "Escape" && setOpen(false);
    const onDown = (e) => {
      if (rootRef.current && !rootRef.current.contains(e.target)) setOpen(false);
    };
    document.addEventListener("keydown", onKey);
    document.addEventListener("mousedown", onDown);
    return () => {
      document.removeEventListener("keydown", onKey);
      document.removeEventListener("mousedown", onDown);
    };
  }, [open]);

  const submit = async () => {
    const ok = await onSubmit(text);
    if (ok) {
      setOpen(false);
      setText("");
    }
  };

  const canSubmit = text.trim().length > 0 && !busy && !disabled;

  return (
    // Not `relative`: the box positions against the split button around it, so it
    // can open from that row's left edge instead of from the arrow's.
    <div ref={rootRef} className="inline-flex">
      <Button
        variant="outline"
        size="sm"
        className="rounded-l-none border-l-0 px-2.5 text-[var(--success)] opacity-0 focus-visible:opacity-100 disabled:cursor-not-allowed disabled:bg-gray-50 disabled:text-gray-300 disabled:hover:border-[var(--border-input)] disabled:hover:bg-gray-50"
        onClick={() => setOpen((v) => !v)}
        disabled={disabled}
        aria-label="Paste a transcript instead of recording"
        aria-expanded={open}
        title={disabled ? disabledReason : "Paste a transcript instead of recording"}
      >
        <ChevronIcon />
      </Button>

      {open && (
        <div className="absolute bottom-full left-0 z-40 mb-2 w-[min(440px,90vw)] rounded-[var(--radius-card)] border border-[var(--border-card)] bg-[var(--surface-card)] p-3 shadow-lg">
          <label htmlFor="paste-transcript" className="mb-1 block text-sm font-semibold text-[var(--text-label)]">
            Paste a transcript
          </label>
          <p className="mb-2 text-xs text-[var(--text-tertiary)]">
            Goes straight to the note generator, with no speech-to-text. One line per sentence.
          </p>
          <textarea
            id="paste-transcript"
            autoFocus
            rows={8}
            value={text}
            onChange={(e) => setText(e.target.value)}
            placeholder="Paste the conversation here…"
            className="w-full rounded-lg border border-[var(--border-input)] bg-[var(--surface-card)] px-3 py-2 text-sm placeholder:text-[var(--text-placeholder)] focus:border-[var(--primary)] focus:outline-none"
          />
          <div className="mt-2 flex justify-end gap-2">
            <Button variant="outline" onClick={() => setOpen(false)}>Cancel</Button>
            <Button variant="success" onClick={submit} disabled={!canSubmit}>
              {busy ? "Generating…" : "Generate"}
            </Button>
          </div>
        </div>
      )}
    </div>
  );
}
