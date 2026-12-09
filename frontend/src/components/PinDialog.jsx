import { useEffect, useRef, useState } from "react";
import Button from "./Button";

/**
 * Asks the senior doctor for their PIN before the note is signed.
 *
 * The PIN is verified on the server — this dialog is the prompt, not the check.
 * It never reports whether the PIN was wrong on its own; it shows whatever the
 * server said, so the browser is never the authority on who may sign.
 */
export default function PinDialog({
  open,
  busy,
  error,
  onSubmit,
  onCancel,
  title = "Sign this note",
  message = "Enter your 4-digit PIN to sign and approve.",
  submitLabel = "Sign & approve",
  busyLabel = "Signing…",
  // Ask for a reason too (reopening a signed note): onSubmit(pin, reason).
  askReason = false,
}) {
  const [pin, setPin] = useState("");
  const [reason, setReason] = useState("");
  const inputRef = useRef(null);

  useEffect(() => {
    if (open) {
      setPin("");
      setReason("");
      // A signing dialog that needs a click before it accepts typing is a
      // dialog people fight with.
      requestAnimationFrame(() => inputRef.current?.focus());
    }
  }, [open]);

  if (!open) return null;

  const ready = pin.length === 4 && !busy && (!askReason || reason.trim().length > 0);

  const submit = (e) => {
    e.preventDefault();
    if (ready) onSubmit(pin, reason.trim());
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 px-4"
      onMouseDown={(e) => e.target === e.currentTarget && !busy && onCancel()}
    >
      <form
        onSubmit={submit}
        onKeyDown={(e) => e.key === "Escape" && !busy && onCancel()}
        className="w-full max-w-sm rounded-lg border border-[var(--border-card)] bg-[var(--surface-card)] p-5 shadow-xl"
      >
        <h2 className="text-base font-semibold text-[var(--text-heading)]">{title}</h2>
        <p className="mt-1 text-sm text-[var(--text-label)]">{message}</p>

        {askReason && (
          <label className="mt-4 block text-[12px] font-semibold text-[var(--text-label)]">
            Reason
            <input
              type="text"
              value={reason}
              disabled={busy}
              maxLength={200}
              onChange={(e) => setReason(e.target.value)}
              placeholder="e.g. BP value corrected"
              className="mt-1 w-full rounded-lg border border-[var(--border-input)] bg-[var(--surface-card)] px-3 py-2 text-sm font-normal focus:border-[var(--primary)] focus:outline-none disabled:opacity-60"
            />
          </label>
        )}

        <input
          ref={inputRef}
          type="password"
          inputMode="numeric"
          autoComplete="off"
          maxLength={4}
          value={pin}
          disabled={busy}
          // Digits only, so the field cannot hold something the server will
          // reject for a reason the doctor cannot see.
          onChange={(e) => setPin(e.target.value.replace(/\D/g, "").slice(0, 4))}
          className="mt-4 w-full rounded-lg border border-[var(--border-input)] bg-[var(--surface-card)] px-3 py-2 text-center text-2xl tracking-[0.5em] placeholder:text-[var(--text-placeholder)] focus:border-[var(--primary)] focus:outline-none focus:shadow-[0_0_0_3px_rgba(37,108,146,0.15)] disabled:opacity-60"
          placeholder="••••"
          aria-label="4-digit PIN"
        />

        {error && (
          <p className="mt-2 text-sm text-red-700" role="alert">
            {error}
          </p>
        )}

        <div className="mt-5 flex justify-end gap-2">
          <button
            type="button"
            onClick={onCancel}
            disabled={busy}
            className="rounded-md px-3 py-2 text-sm font-medium text-[var(--text-label)] hover:bg-[var(--surface-hover)] disabled:opacity-50"
          >
            Cancel
          </button>
          <Button type="submit" size="md" disabled={!ready}>
            {busy ? busyLabel : submitLabel}
          </Button>
        </div>
      </form>
    </div>
  );
}
