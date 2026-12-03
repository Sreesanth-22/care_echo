/**
 * Shown over the review screen the moment a note is approved. It replaces the
 * old separate "completed" screen: the note stays visible behind it, so the
 * doctor can dismiss the dialog and keep reading rather than being thrown to
 * a dead end.
 */

import Button from "./Button";

function CheckIcon() {
  return (
    <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="3" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M20 6 9 17l-5-5" />
    </svg>
  );
}

function PdfIcon() {
  return (
    <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" />
      <path d="M14 2v6h6M9 15h6M9 11h3" />
    </svg>
  );
}

export default function ApprovedDialog({ open, patientName, uhid, isNurse = false, pdfUrl, onGoBack, onClose }) {
  if (!open) return null;

  const who = patientName || uhid || "this patient";

  // The nurse and the doctor have finished different jobs. Hers ends with a
  // hand-off — what she recorded is about to appear on someone else's screen —
  // so say that, rather than "note approved", which sounds like the visit is
  // closed when the patient hasn't been seen yet.
  const title = isNurse ? "Vitals carried forward to Doctor" : "Note approved";

  return (
    <>
      <div className="fixed inset-0 z-40 bg-gray-900/25" onClick={onClose} />

      <div
        role="dialog"
        aria-modal="true"
        aria-label={title}
        className="fixed left-1/2 top-1/2 z-50 w-[min(92vw,26rem)] -translate-x-1/2 -translate-y-1/2 rounded-lg bg-[var(--surface-card)] p-6 text-center shadow-lg"
      >
        <span
          className="mx-auto mb-4 flex h-12 w-12 items-center justify-center rounded-full"
          style={{ background: "var(--success-surface)", color: "var(--success)" }}
        >
          <CheckIcon />
        </span>

        <h2 className="text-lg font-bold text-[var(--text-heading)]">{title}</h2>

        {isNurse ? (
          <>
            <p className="mt-2 text-sm text-[var(--text-secondary)]">
              What you recorded for{" "}
              <span className="font-bold text-[var(--text-heading)]">{who}</span> is approved and
              waiting for the doctor.
            </p>
          </>
        ) : (
          <p className="mt-2 text-sm text-[var(--text-secondary)]">
            The consultation note for{" "}
            <span className="font-bold text-[var(--text-heading)]">{who}</span> has been saved
            to the visit record.
          </p>
        )}

        <div className="mt-6 flex flex-col items-center gap-2">
          <div className="flex items-center gap-2">
            <Button onClick={onGoBack}>Go back</Button>

            {/* Same link as the patient card. Doctor only: a nurse's hand-off
                is not a signed note, and the card shows no PDF for it either. */}
            {pdfUrl && !isNurse && (
              <a
                href={pdfUrl}
                target="_blank"
                rel="noopener noreferrer"
                title={`Open the approved note for ${who} as a PDF`}
                className="inline-flex items-center gap-1.5 rounded-lg border border-[var(--border-default)] px-4 py-2 text-sm font-semibold text-[var(--danger)] hover:bg-[var(--surface-hover)]"
              >
                <PdfIcon />
                View PDF
              </a>
            )}
          </div>

          <button
            onClick={onClose}
            className="text-xs font-semibold text-[var(--text-secondary)] underline hover:text-[var(--text-heading)]"
          >
            Stay on this note
          </button>
        </div>
      </div>
    </>
  );
}
