import React from "react";
import Button from "./Button";

/**
 * Security Dialog to prevent accidental navigation away from an unsaved clinical draft.
 * Prompts the clinician to either save and exit, discard changes, or stay on the page.
 */
export default function UnsavedDraftDialog({
  open,
  saving = false,
  onSaveAndExit,
  onDiscardAndExit,
  onCancel,
}) {
  if (!open) return null;

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 backdrop-blur-sm px-4"
      onMouseDown={(e) => e.target === e.currentTarget && !saving && onCancel()}
    >
      <div
        role="dialog"
        aria-modal="true"
        onKeyDown={(e) => e.key === "Escape" && !saving && onCancel()}
        className="w-full max-w-md rounded-xl border border-amber-200 bg-white p-6 shadow-2xl animate-fadeIn"
      >
        <div className="flex items-start gap-4">
          <div className="flex h-12 w-12 shrink-0 items-center justify-center rounded-full bg-amber-100 text-amber-600">
            <svg
              className="h-6 w-6"
              fill="none"
              viewBox="0 0 24 24"
              stroke="currentColor"
              strokeWidth="2"
            >
              <path
                strokeLinecap="round"
                strokeLinejoin="round"
                d="M12 9v2m0 4h.01m-6.938 4h13.856c1.54 0 2.502-1.667 1.732-3L13.732 4c-.77-1.333-2.694-1.333-3.464 0L3.34 16c-.77 1.333.192 3 1.732 3z"
              />
            </svg>
          </div>
          <div className="flex-1">
            <h3 className="text-base font-semibold text-gray-900">
              Unsaved Clinical Draft
            </h3>
            <p className="mt-1 text-sm text-gray-600">
              You have unsaved clinical entries, recordings, or synthesized medical notes in this consultation. Navigating away without saving will discard these changes.
            </p>
          </div>
        </div>

        <div className="mt-6 flex flex-col gap-2 sm:flex-row sm:justify-end">
          <Button
            variant="secondary"
            size="sm"
            onClick={onCancel}
            disabled={saving}
          >
            Stay on Page
          </Button>

          <button
            type="button"
            onClick={onDiscardAndExit}
            disabled={saving}
            className="rounded-lg border border-red-200 bg-white px-3 py-1.5 text-xs font-semibold text-red-600 hover:bg-red-50 hover:border-red-300 transition disabled:opacity-50"
          >
            Discard Changes
          </button>

          <Button
            variant="primary"
            size="sm"
            onClick={onSaveAndExit}
            disabled={saving}
            className="bg-indigo-600 hover:bg-indigo-700 font-semibold"
          >
            {saving ? "Saving Draft…" : "Save Draft & Exit"}
          </Button>
        </div>
      </div>
    </div>
  );
}
