import { useState, useRef, useLayoutEffect, useCallback } from "react";
import { createPortal } from "react-dom";
import { searchFormulary } from "../api/client";
import { medRowResolved } from "../services/review";
import { Icon, RoleBadge } from "./ui";
import TermChips from "./TermChips";

const NURSE_SECTION_IDS = new Set(["vitals", "allergy"]);
const DOSE_SLOTS = [
  { key: "morning", short: "M", label: "Morning" },
  { key: "afternoon", short: "A", label: "Afternoon" },
  { key: "evening", short: "E", label: "Evening" },
  { key: "night", short: "N", label: "Night" },
];

const INPUT =
  "w-full rounded-md border border-[var(--border-input)] bg-white px-2.5 py-1.5 text-[13.5px] text-[var(--text-heading)] " +
  "placeholder:text-[var(--text-placeholder)] focus:border-[var(--primary)] focus:outline-none focus:shadow-[0_0_0_3px_rgba(37,108,146,0.15)]";

// Same rule the PDF uses (backend/services/pdf_service.py, _vitals_block):
// height above 30 is taken as cm, otherwise metres. Keep the two in step.
// The bands come from the template's BMI options ("<18" for Neurology, "<18.5"
// for Nephrology, ">24.5" for both).
function calculateBmi(height, weight, options = ["<18", ">24.5"]) {
  const h = parseFloat(height);
  const w = parseFloat(weight);
  if (!(h > 0) || !(w > 0)) return null;
  const m = h > 30 ? h / 100 : h;
  const bmi = w / (m * m);
  if (!Number.isFinite(bmi)) return null;
  const low = options.find((o) => o.trim().startsWith("<"));
  const high = options.find((o) => o.trim().startsWith(">"));
  const limit = (o) => parseFloat(o.replace(/[<>\s]/g, ""));
  const band = low && bmi < limit(low) ? low : high && bmi > limit(high) ? high : null;
  return { value: bmi, band };
}

/** "Nurse: Kayal R" style chip for the role strip. */
function RoleName({ role, label, name }) {
  return (
    <span className="inline-flex items-center gap-1.5 whitespace-nowrap">
      <RoleBadge role={role} />
      <span className="text-[var(--text-secondary)]">{label}:</span>
      <span className={name ? "font-semibold text-[var(--text-heading)]" : "italic text-[var(--text-tertiary)]"}>{name || "Not set"}</span>
    </span>
  );
}

function formatDiffValue(val) {
  if (val === null || val === undefined || val === "") return "—";
  if (typeof val === "boolean") return val ? "Yes" : "No";
  if (Array.isArray(val)) {
    return val
      .map((item) => (typeof item === "object" ? item.drug || item.name || JSON.stringify(item) : String(item)))
      .join(", ");
  }
  if (typeof val === "object") {
    return Object.entries(val)
      .filter(([, v]) => v !== null && v !== undefined && v !== "")
      .map(([k, v]) => `${k}: ${v}`)
      .join(", ");
  }
  return String(val);
}

function isEmptyValue(v) {
  if (v === null || v === undefined || v === "") return true;
  if (Array.isArray(v)) return v.length === 0;
  if (typeof v === "object") return Object.values(v).every((x) => x === null || x === undefined || x === "");
  return false;
}

/** Yes / No as two large buttons instead of tiny radios. */
function YesNo({ value, onChange, onFocus, name }) {
  return (
    <div role="radiogroup" aria-label={name} className="inline-flex shrink-0 overflow-hidden rounded-md border border-[var(--border-input)] bg-white">
      {[
        { label: "Yes", v: true },
        { label: "No", v: false },
      ].map((opt, i) => {
        const on = value === opt.v;
        return (
          <button
            key={opt.label}
            type="button"
            role="radio"
            aria-checked={on}
            onClick={() => onChange(on ? null : opt.v)}
            onFocus={onFocus}
            title={on ? "Click again to clear" : undefined}
            className={`min-w-[52px] px-3 py-1.5 text-[13px] font-bold transition-colors ${i === 0 ? "" : "border-l border-[var(--border-input)]"} ${
              on
                ? opt.v
                  ? "bg-[var(--primary)] text-white"
                  : "bg-[var(--text-secondary)] text-white"
                : "text-[var(--text-secondary)] hover:bg-[var(--surface-soft)]"
            }`}
          >
            {opt.label}
          </button>
        );
      })}
    </div>
  );
}

function Chip({ checked, onClick, onFocus, children, multi = false }) {
  return (
    <button
      type="button"
      role={multi ? "checkbox" : "radio"}
      aria-checked={checked}
      onClick={onClick}
      onFocus={onFocus}
      className={`inline-flex items-center gap-1 rounded-full border px-3 py-1 text-[12.5px] font-semibold transition-colors ${
        checked
          ? "border-[var(--primary)] bg-[var(--primary)] text-white"
          : "border-[var(--border-input)] bg-white text-[var(--text-primary)] hover:border-[var(--primary)] hover:bg-[var(--surface-soft)]"
      }`}
    >
      {checked && multi && <Icon.Check size={12} />}
      {children}
    </button>
  );
}

// The list is drawn on document.body, not inside the medication table: the
// table scrolls sideways and its section clips overflow, which used to hide
// the list. It opens below the box when there is room, otherwise above.
const LIST_MAX = 260;   // px, tallest the list gets
const LIST_MIN = 120;   // px, below this it flips to the roomier side
const LIST_GAP = 4;
const VIEW_PAD = 8;

function placeList(anchor) {
  const r = anchor.getBoundingClientRect();
  const below = window.innerHeight - r.bottom - LIST_GAP - VIEW_PAD;
  const above = r.top - LIST_GAP - VIEW_PAD;
  const up = below < Math.min(LIST_MAX, LIST_MIN * 2) && above > below;
  const room = Math.max(LIST_MIN, Math.min(LIST_MAX, up ? above : below));
  const width = Math.min(Math.max(r.width, 260), window.innerWidth - 2 * VIEW_PAD);
  return {
    position: "fixed",
    left: Math.max(VIEW_PAD, Math.min(r.left, window.innerWidth - width - VIEW_PAD)),
    width,
    maxHeight: room,
    ...(up ? { bottom: window.innerHeight - r.top + LIST_GAP } : { top: r.bottom + LIST_GAP }),
  };
}

function DrugAutocompleteInput({ value, onChange, onSelectFormulary, onFocusField, flagged }) {
  const [suggestions, setSuggestions] = useState([]);
  const [open, setOpen] = useState(false);
  const [listStyle, setListStyle] = useState(null);
  const timerRef = useRef(null);
  const inputRef = useRef(null);
  const showList = open && suggestions.length > 0;

  const reposition = useCallback(() => {
    if (inputRef.current) setListStyle(placeList(inputRef.current));
  }, []);

  // Follow the box while the page or the table scrolls, or the window resizes.
  useLayoutEffect(() => {
    if (!showList) return undefined;
    reposition();
    window.addEventListener("scroll", reposition, true);
    window.addEventListener("resize", reposition);
    return () => {
      window.removeEventListener("scroll", reposition, true);
      window.removeEventListener("resize", reposition);
    };
  }, [showList, reposition]);

  const handleInput = (text) => {
    onChange(text);
    clearTimeout(timerRef.current);
    if (text.trim().length >= 2) {
      timerRef.current = setTimeout(async () => {
        const res = await searchFormulary(text.trim(), 8);
        setSuggestions(res?.results || []);
        setOpen(true);
      }, 220);
    } else {
      setSuggestions([]);
      setOpen(false);
    }
  };

  return (
    <div className="relative w-full">
      <input
        ref={inputRef}
        type="text"
        value={value || ""}
        onChange={(e) => handleInput(e.target.value)}
        onFocus={() => {
          onFocusField?.();
          if (suggestions.length > 0) setOpen(true);
        }}
        onBlur={() => setTimeout(() => setOpen(false), 180)}
        placeholder="Drug name and strength"
        className={`${INPUT} font-semibold ${flagged ? "border-[var(--warning-border-strong)] bg-[var(--warning-surface-soft)]" : ""}`}
      />

      {showList && listStyle && createPortal(
        <div
          style={listStyle}
          role="listbox"
          className="z-40 overflow-y-auto rounded-lg border border-[var(--border-soft)] bg-white shadow-lg"
          onMouseDown={(e) => e.preventDefault()}
        >
          <div className="border-b border-[var(--border-soft)] px-3 py-1.5 text-[10.5px] font-bold uppercase tracking-wide text-[var(--text-tertiary)]">
            Hospital formulary
          </div>
          {suggestions.map((item) => (
            <button
              key={`${item.kind || "brand"}:${item.drug_name}`}
              type="button"
              onMouseDown={(e) => {
                e.preventDefault();
                onSelectFormulary(item);
                setOpen(false);
              }}
              className="flex w-full items-center justify-between gap-2 border-b border-[var(--border-soft)] px-3 py-2 text-left text-[13px] last:border-b-0 hover:bg-[var(--surface-soft)]"
            >
              <span className="font-bold text-[var(--text-heading)]">
                {item.drug_name}
                {item.kind === "generic" ? <span className="ml-1 font-semibold text-[var(--text-tertiary)]">(generic)</span> : null}
              </span>
              {item.chemical_name && (
                <span className="max-w-[50%] truncate text-[11.5px] text-[var(--text-secondary)]">{item.chemical_name}</span>
              )}
            </button>
          ))}
        </div>,
        document.body
      )}
    </div>
  );
}

function MedicationsTable({ meds, medAmbs, onFieldChange, inspect }) {
  const updateRow = (idx, patch) => {
    const next = meds.map((m, i) => (i === idx ? { ...(typeof m === "object" ? m : { drug: m }), ...patch } : m));
    onFieldChange("medications", next);
  };

  return (
    <div className="space-y-2">
      <div className="overflow-x-auto rounded-lg border border-[var(--border-default)]">
        <table className="w-full min-w-[560px] text-left">
          <thead className="bg-[var(--canvas)] text-[10.5px] font-bold uppercase tracking-wide text-[var(--text-secondary)]">
            <tr>
              <th className="px-3 py-2">Drug</th>
              <th className="px-2 py-2 text-center" title="Morning · Afternoon · Evening · Night">
                Dose times
              </th>
              <th className="w-28 px-2 py-2">Duration</th>
              <th className="w-10 px-2 py-2">
                <span className="sr-only">Remove</span>
              </th>
            </tr>
          </thead>
          <tbody className="divide-y divide-[var(--border-soft)]">
            {meds.length === 0 && (
              <tr>
                <td colSpan={4} className="px-3 py-5 text-center text-[12.5px] text-[var(--text-tertiary)]">
                  No medications yet. They appear here when the doctor prescribes, or add one below.
                </td>
              </tr>
            )}
            {meds.map((item, idx) => {
              const row = typeof item === "object" && item !== null ? item : { drug: String(item || "") };
              const amb = medAmbs[String(idx)];
              const matched = Boolean(row.formulary_matched || row.formulary_verified);
              const flagged = Boolean(amb) && !medRowResolved(row);
              const candidates = amb?.candidates || [];
              const hasDrug = Boolean((row.drug || "").trim());

              return (
                <tr
                  key={idx}
                  id={`med-row-${idx}`}
                  className={`align-top ${flagged ? "bg-[var(--warning-surface-soft)]" : "bg-white"}`}
                  style={flagged ? { boxShadow: "inset var(--status-border-width) 0 0 var(--warning-border-strong)" } : undefined}
                >
                  <td className="px-3 py-2">
                    <DrugAutocompleteInput
                      value={row.drug}
                      flagged={flagged}
                      onFocusField={() => inspect("medications")}
                      onChange={(text) =>
                        updateRow(idx, {
                          drug: text,
                          chemical_name: "",
                          intent: undefined,
                          formulary_verified: false,
                          formulary_matched: false,
                          confirmed: false,
                        })
                      }
                      onSelectFormulary={(chosen) =>
                        updateRow(idx, {
                          drug: chosen.drug_name,
                          chemical_name: chosen.chemical_name || "",
                          intent: chosen.kind || "brand",
                          formulary_matched: true,
                          formulary_verified: true,
                        })
                      }
                    />

                    <div className="mt-1 flex flex-wrap items-center gap-1.5 text-[11.5px]">
                      {matched ? (
                        <span
                          className="inline-flex items-center gap-1 rounded-full border border-[var(--success-border)] bg-[var(--success-surface)] px-2 py-0.5 font-bold text-[var(--success)]"
                          title="Matched in the hospital formulary"
                        >
                          <Icon.Check size={11} /> Formulary
                        </span>
                      ) : row.confirmed ? (
                        <span className="inline-flex items-center gap-1 rounded-full border border-[var(--border-default)] bg-[var(--canvas)] px-2 py-0.5 font-bold text-[var(--text-secondary)]">
                          <Icon.Lock size={10} /> Kept as typed
                        </span>
                      ) : hasDrug && !flagged ? (
                        <span className="font-semibold text-[var(--text-tertiary)]">Not matched to formulary</span>
                      ) : null}
                      {row.chemical_name && (
                        <span className="truncate text-[var(--text-secondary)]">
                          Generic: <span className="font-semibold">{row.chemical_name}</span>
                        </span>
                      )}
                    </div>

                    {flagged && (
                      <div className="mt-2 rounded-md border border-[var(--warning-border)] bg-white p-2">
                        <div className="mb-1.5 flex items-center gap-1.5 text-[11.5px] font-bold text-[var(--warning-dark)]">
                          <Icon.Alert size={12} />
                          {candidates.length > 0 ? "Did you mean:" : amb.message || "Check this drug name"}
                        </div>
                        <div className="flex flex-wrap gap-1.5">
                          {candidates.map((c) => (
                            <button
                              key={`${c.kind || "brand"}:${c.drug_name}`}
                              type="button"
                              onClick={() =>
                                updateRow(idx, {
                                  drug: c.drug_name,
                                  chemical_name: c.chemical_name || "",
                                  intent: c.kind || "brand",
                                  formulary_matched: true,
                                  formulary_verified: true,
                                })
                              }
                              title={c.chemical_name || undefined}
                              className="rounded-full border border-[var(--primary)] bg-[var(--surface-soft)] px-2.5 py-1 text-[12px] font-bold text-[var(--primary)] hover:bg-[var(--primary)] hover:text-white"
                            >
                              {c.drug_name}
                              {c.kind === "generic" ? " (generic)" : c.chemical_name ? ` · ${c.chemical_name}` : ""}
                            </button>
                          ))}
                          <button
                            type="button"
                            onClick={() => updateRow(idx, { confirmed: true })}
                            disabled={!hasDrug}
                            className="rounded-full border border-[var(--border-default)] bg-white px-2.5 py-1 text-[12px] font-semibold text-[var(--text-secondary)] hover:bg-[var(--canvas)] disabled:opacity-50"
                          >
                            Keep “{(row.drug || "").trim() || "…"}” as typed
                          </button>
                        </div>
                      </div>
                    )}
                  </td>
                  <td className="px-2 py-2">
                    <div className="flex justify-center gap-1">
                      {DOSE_SLOTS.map((slot) => {
                        const on = Boolean(row[slot.key]);
                        return (
                          <button
                            key={slot.key}
                            type="button"
                            role="checkbox"
                            aria-checked={on}
                            aria-label={slot.label}
                            title={slot.label}
                            onClick={() => updateRow(idx, { [slot.key]: !on })}
                            onFocus={() => inspect("medications")}
                            className={`h-9 w-9 rounded-md border text-[13px] font-extrabold transition-colors ${
                              on
                                ? "border-[var(--primary)] bg-[var(--primary)] text-white"
                                : "border-[var(--border-input)] bg-white text-[var(--text-tertiary)] hover:border-[var(--primary)]"
                            }`}
                          >
                            {slot.short}
                          </button>
                        );
                      })}
                    </div>
                  </td>
                  <td className="px-2 py-2">
                    <input
                      type="text"
                      value={row.duration || ""}
                      onChange={(e) => updateRow(idx, { duration: e.target.value })}
                      onFocus={() => inspect("medications")}
                      placeholder="5 days"
                      className={INPUT}
                    />
                  </td>
                  <td className="px-2 py-2 text-center">
                    <button
                      type="button"
                      onClick={() => onFieldChange("medications", meds.filter((_, i) => i !== idx))}
                      className="flex h-9 w-9 items-center justify-center rounded-md text-[var(--text-tertiary)] hover:bg-[var(--danger-surface)] hover:text-[var(--danger)]"
                      title="Remove medication"
                      aria-label={`Remove ${row.drug || "medication"}`}
                    >
                      <Icon.X size={15} />
                    </button>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <button
        type="button"
        onClick={() =>
          onFieldChange("medications", [
            ...meds,
            { drug: "", morning: false, afternoon: false, evening: false, night: false, duration: "" },
          ])
        }
        className="inline-flex items-center gap-1.5 rounded-md border border-dashed border-[var(--primary)] bg-white px-3 py-1.5 text-[12.5px] font-bold text-[var(--primary)] hover:bg-[var(--surface-soft)]"
      >
        <Icon.Plus size={13} /> Add medication
      </button>
    </div>
  );
}

export default function PdfAssessmentForm({
  template,
  uhid,
  onUhidChange,
  onUhidCommit,
  patientName,
  onPatientNameChange,
  values = {},
  diffs = {},
  lockedFields = [],
  sourceMap = {},
  ambiguities = {},
  termChips = {},
  onPickTerm,
  conflicts = {},
  onOpenConflict,
  onFieldChange,
  onRevertField,
  onInspectField,
  onShowSource,
  roleNames = {},
  juniorDoctorName,
  seniorDoctorName = "",
  showDiffs = true,
  onShowDiffsChange,
  readOnlyIdentity = false,
  readOnly = false,
}) {
  if (!template) {
    return (
      <div className="flex h-64 items-center justify-center gap-2 rounded-xl border border-[var(--border-soft)] bg-white text-[13px] text-[var(--text-tertiary)]">
        <Icon.Spinner size={16} /> Loading assessment form…
      </div>
    );
  }

  const lockedSet = new Set(lockedFields || []);
  // Honour template `show_when` (e.g. admission reason only when Admission = YES).
  const asYesNo = (v) => (v === true || v === "YES" ? "YES" : v === false || v === "NO" ? "NO" : null);
  const isFieldVisible = (f) => !f.show_when || asYesNo(values[f.show_when.field]) === f.show_when.equals;
  const diffCount = Object.keys(diffs || {}).length;
  const sections = template.sections || [];
  const nurseSections = sections.filter((s) => NURSE_SECTION_IDS.has(s.section_id || s.id));
  const doctorSections = sections.filter((s) => !NURSE_SECTION_IDS.has(s.section_id || s.id));

  const inspect = (key) => onInspectField?.(key);
  const names = {
    nurse: roleNames.nurse || "",
    junior_doctor: roleNames.junior_doctor || juniorDoctorName || "",
    senior_doctor: roleNames.senior_doctor || seniorDoctorName || template.consultant || "",
  };

  const renderFieldWrapper = (field, content, { inline = false } = {}) => {
    const key = field.key;
    const val = values[key];
    const hasDiff = showDiffs && Boolean(diffs[key]);
    const sourceCount = sourceMap[key]?.length || 0;
    const amb = ambiguities[key];
    const isLocked = lockedSet.has(key);
    const isMeds = key === "medications";
    // Medications carry per-row flags in the table; only the model's own note
    // on the whole list shows at field level.
    // Recordings that disagree on this field (or on a drug in it).
    const fieldConflicts = Object.entries(conflicts || {}).filter(
      ([ck, c]) => !ck.startsWith("_") && c && (c.field || ck) === key
    );
    const openConflictsHere = fieldConflicts.filter(([, c]) => c.status === "open");
    const fieldReview =
      openConflictsHere.length > 0 || (amb && amb.message && !isLocked && (!isMeds || amb.origin === "ai"));
    const aiFilled = !isLocked && !isEmptyValue(val);

    const accent = fieldReview
      ? "var(--warning-border-strong)"
      : hasDiff
      ? "var(--role-senior)"
      : aiFilled
      ? "var(--source-ai)"
      : "transparent";
    const bg = fieldReview ? "var(--warning-surface-soft)" : hasDiff ? "var(--role-senior-surface)" : aiFilled ? "var(--source-ai-surface)" : "transparent";

    const meta = (
      <div className="flex shrink-0 flex-wrap items-center gap-1">
        {fieldConflicts.map(([ck, c]) =>
          c.status === "open" ? (
            <button
              key={ck}
              type="button"
              onClick={() => onOpenConflict?.(ck)}
              title="The recordings gave different values. Tap to pick one."
              className="inline-flex items-center gap-1 rounded-full bg-[var(--warning-border-strong)] px-2 py-0.5 text-[10.5px] font-extrabold text-[var(--warning-dark)] hover:brightness-95"
            >
              <Icon.Alert size={10} /> {c.row ? `${c.row}: ` : ""}
              {(c.candidates || []).length} versions
            </button>
          ) : (
            <button
              key={ck}
              type="button"
              onClick={() => onOpenConflict?.(ck)}
              title="See the versions the recordings gave"
              className="inline-flex items-center gap-1 rounded-full border border-[var(--border-default)] bg-white px-1.5 py-0.5 text-[10.5px] font-bold text-[var(--text-secondary)]"
            >
              {c.row ? `${c.row}: ` : ""}Chosen by {c.by || "clinician"}
            </button>
          )
        )}
        {fieldReview && openConflictsHere.length === 0 && (
          <span className="inline-flex items-center gap-1 rounded-full bg-[var(--warning-border-strong)] px-2 py-0.5 text-[10.5px] font-extrabold text-[var(--warning-dark)]">
            <Icon.Alert size={10} /> Needs review
          </span>
        )}
        {hasDiff && (
          <span className="inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[10.5px] font-bold text-white" style={{ background: "var(--role-senior)" }}>
            Changed by Sr.
          </span>
        )}
        {isLocked ? (
          <span
            title="Edited by a clinician. The AI will not overwrite this field."
            className="inline-flex items-center gap-1 rounded-full border border-[var(--border-default)] bg-white px-1.5 py-0.5 text-[10.5px] font-bold text-[var(--text-secondary)]"
          >
            <Icon.Lock size={10} /> Edited
          </span>
        ) : aiFilled ? (
          <span
            title="Filled in by the AI from the conversation"
            className="inline-flex items-center gap-1 rounded-full px-1.5 py-0.5 text-[10.5px] font-bold text-[var(--source-ai)]"
          >
            <Icon.Sparkle size={10} /> AI
          </span>
        ) : null}
        {sourceCount > 0 && (
          <button
            type="button"
            onClick={() => onShowSource?.(key)}
            title="Show where this was said in the transcript"
            className="inline-flex items-center gap-1 rounded-full border border-[var(--source-highlight-border)] bg-white px-1.5 py-0.5 text-[10.5px] font-bold text-[var(--source-highlight-border)] hover:bg-[var(--source-highlight)]"
          >
            <Icon.Link size={10} /> {sourceCount}
          </button>
        )}
      </div>
    );

    return (
      <div
        key={key}
        id={`field-${key}`}
        onMouseEnter={() => inspect(key)}
        onFocus={() => inspect(key)}
        className="rounded-md px-2.5 py-2 transition-colors"
        style={{ background: bg, boxShadow: `inset var(--status-border-width) 0 0 ${accent}` }}
      >
        {inline ? (
          <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1.5">
            <div className="flex min-w-0 flex-wrap items-center gap-1.5">
              <label className="text-[13px] font-semibold text-[var(--text-heading)]">{field.label || key}</label>
              {meta}
            </div>
            {content}
          </div>
        ) : (
          <>
            <div className="mb-1.5 flex flex-wrap items-center justify-between gap-1.5">
              <label className="text-[12px] font-bold text-[var(--text-heading)]">{field.label || key}</label>
              {meta}
            </div>
            {content}
          </>
        )}

        {!readOnly && <TermChips field={key} chips={termChips[key]} onPick={onPickTerm} />}

        {hasDiff && (
          <div className="mt-1.5 flex items-center justify-between gap-2 rounded-md border border-[var(--role-senior-border)] bg-white px-2.5 py-1 text-[12px]">
            <span className="min-w-0 truncate">
              <span className="font-bold" style={{ color: "var(--role-junior)" }}>
                Jr. wrote:
              </span>{" "}
              <span className="text-[var(--text-secondary)] line-through">{formatDiffValue(diffs[key].jr)}</span>
            </span>
            {!readOnly && (
              <button
                type="button"
                onClick={() => onRevertField?.(key)}
                className="inline-flex shrink-0 items-center gap-1 rounded px-1.5 py-0.5 font-bold text-[var(--role-senior)] hover:bg-[var(--role-senior-surface)]"
              >
                <Icon.Undo size={12} /> Revert to Jr.
              </button>
            )}
          </div>
        )}

        {fieldReview && (
          <div className="mt-1.5 rounded-md border border-[var(--warning-border)] bg-white px-2.5 py-2 text-[12px] text-[var(--warning-dark)]">
            <div className="font-semibold">{amb.message}</div>
            {amb.quote && <div className="mt-0.5 text-[var(--text-secondary)]">“{amb.quote}”</div>}
            <div className="mt-1.5 flex flex-wrap gap-1.5">
              <button
                type="button"
                onClick={() => onFieldChange(key, values[key] ?? null)}
                className="inline-flex items-center gap-1 rounded-md bg-[var(--warning)] px-2.5 py-1 text-[12px] font-bold text-white hover:bg-[var(--warning-dark)]"
              >
                <Icon.Check size={12} /> {isMeds ? "Confirm list" : "Confirm as is"}
              </button>
              {sourceCount > 0 && (
                <button
                  type="button"
                  onClick={() => onShowSource?.(key)}
                  className="inline-flex items-center gap-1 rounded-md border border-[var(--border-default)] bg-white px-2.5 py-1 text-[12px] font-semibold text-[var(--text-secondary)] hover:bg-[var(--canvas)]"
                >
                  <Icon.Link size={12} /> Show in transcript
                </button>
              )}
            </div>
          </div>
        )}
      </div>
    );
  };

  const renderFieldInput = (field) => {
    const key = field.key;
    const val = values[key];
    const focus = () => inspect(key);

    if (field.type === "textarea") {
      return (
        <textarea
          rows={Math.min(12, Math.max(3, String(val || "").split("\n").length + 1))}
          value={val || ""}
          onChange={(e) => onFieldChange(key, e.target.value)}
          onFocus={focus}
          placeholder="Speak or type here, one point per line…"
          className={`${INPUT} min-h-[76px] resize-y leading-relaxed`}
        />
      );
    }

    if (field.type === "boolean") {
      const b = val === true || val === "YES" ? true : val === false || val === "NO" ? false : null;
      return <YesNo name={field.label} value={b} onChange={(v) => onFieldChange(key, v)} onFocus={focus} />;
    }

    if (field.type === "boolean_with_text") {
      const rawObj = typeof val === "object" && val !== null ? val : {};
      const asBool = (a) => (a === true || a === "YES" ? true : a === false || a === "NO" ? false : null);
      // Older drafts stored the text under "text"; the form and PDF use "details".
      const obj = { answer: asBool(rawObj.answer), details: rawObj.details ?? rawObj.text ?? "" };
      const compact = field.detail_label === "Duration";
      return (
        <div className={`flex items-center gap-2 ${compact ? "flex-nowrap" : "flex-wrap"}`}>
          <YesNo name={field.label} value={obj.answer} onChange={(v) => onFieldChange(key, { ...obj, answer: v })} onFocus={focus} />
          <input
            type="text"
            value={obj.details || ""}
            onChange={(e) => onFieldChange(key, { ...obj, details: e.target.value })}
            onFocus={focus}
            placeholder={field.detail_label || (obj.answer === true ? "Which drug, what reaction?" : "Details if Yes")}
            aria-label={`${field.label} ${field.detail_label || "details"}`}
            className={compact ? `${INPUT.replace("w-full ", "")} w-36 flex-none` : `${INPUT} min-w-44 flex-1`}
          />
        </div>
      );
    }

    if (field.type === "radio_group" && key === "bmi") {
      const calc = calculateBmi(values.height, values.weight, field.options);
      // An option someone picked wins; otherwise show what the PDF will tick.
      const shown = val || calc?.band || null;
      return (
        <div className="flex flex-wrap items-center gap-1.5">
          <div role="radiogroup" className="flex flex-wrap gap-1.5">
            {(field.options || []).map((opt) => (
              <Chip key={opt} checked={shown === opt} onFocus={focus} onClick={() => onFieldChange(key, val === opt ? null : opt)}>
                {opt}
              </Chip>
            ))}
          </div>
          {calc && (
            <span className="text-[12px] text-[var(--text-secondary)]" title="Worked out from height and weight, same as the PDF">
              BMI <span className="font-bold text-[var(--text-heading)]">{calc.value.toFixed(1)}</span> (calculated
              {calc.band ? "" : ", normal range"})
            </span>
          )}
        </div>
      );
    }

    if (field.type === "radio_group") {
      return (
        <div role="radiogroup" className="flex flex-wrap gap-1.5">
          {(field.options || []).map((opt) => (
            <Chip key={opt} checked={val === opt} onFocus={focus} onClick={() => onFieldChange(key, val === opt ? null : opt)}>
              {opt}
            </Chip>
          ))}
        </div>
      );
    }

    if (field.type === "checkbox_group") {
      const arr = Array.isArray(val) ? val : [];
      return (
        <div className="flex flex-wrap gap-1.5">
          {(field.options || []).map((opt) => {
            const checked = arr.includes(opt);
            return (
              <Chip
                key={opt}
                multi
                checked={checked}
                onFocus={focus}
                onClick={() => onFieldChange(key, checked ? arr.filter((x) => x !== opt) : [...arr, opt])}
              >
                {opt}
              </Chip>
            );
          })}
        </div>
      );
    }

    if (field.type === "list" && key === "medications") {
      const meds = Array.isArray(val) ? val : [];
      const medAmbs = ambiguities.medications?.rows ?? ambiguities.medications ?? {};
      return <MedicationsTable meds={meds} medAmbs={medAmbs} onFieldChange={onFieldChange} inspect={inspect} />;
    }

    if (field.type === "list") {
      const items = Array.isArray(val) ? val : [];
      const textVal = items
        .map((x) => (typeof x === "object" ? x.name || x.test || JSON.stringify(x) : String(x)))
        .join("\n");
      return (
        <textarea
          rows={2}
          value={textVal}
          onChange={(e) =>
            onFieldChange(
              key,
              e.target.value
                .split("\n")
                .map((s) => s.trim())
                .filter(Boolean)
            )
          }
          onFocus={focus}
          placeholder="One item per line…"
          className={`${INPUT} resize-y leading-relaxed`}
        />
      );
    }

    return (
      <input
        type="text"
        value={val || ""}
        onChange={(e) => onFieldChange(key, e.target.value)}
        onFocus={focus}
        placeholder="—"
        className={INPUT}
      />
    );
  };

  const renderSectionBox = (section, { narrow = false } = {}) => {
    const secId = section.section_id || section.id;
    const isVitals = secId === "vitals";
    const fields = (section.fields || []).filter(isFieldVisible);
    // Yes / No / Duration table (Nephrology symptoms): one compact row per symptom, two columns.
    if (section.layout === "symptom_table") {
      return (
        <section key={secId} className="overflow-hidden rounded-lg border border-[var(--border-soft)] bg-white">
          <h3 className="flex items-center justify-between border-b border-[var(--border-soft)] bg-[var(--surface-soft)] px-3 py-1.5 text-[11.5px] font-extrabold uppercase tracking-wide text-[var(--text-secondary)]">
            <span>{section.title || secId}</span>
            <span className="font-bold normal-case tracking-normal text-[var(--text-tertiary)]">Yes / No · Duration</span>
          </h3>
          <div className="space-y-0.5 p-2">
            {fields.map((f) =>
              renderFieldWrapper(
                f,
                <fieldset disabled={readOnly} className="contents">
                  {renderFieldInput(f)}
                </fieldset>,
                { inline: true }
              )
            )}
          </div>
        </section>
      );
    }
    const allBoolean = fields.length > 1 && fields.every((f) => f.type === "boolean" || (f.type === "text" && /specify|other/i.test(f.key)));
    return (
      <section key={secId} className="overflow-hidden rounded-lg border border-[var(--border-soft)] bg-white">
        <h3 className="border-b border-[var(--border-soft)] bg-[var(--surface-soft)] px-3 py-1.5 text-[11.5px] font-extrabold uppercase tracking-wide text-[var(--text-secondary)]">
          {section.title || secId}
        </h3>
        <div
          className={`p-2 ${
            isVitals ? "grid grid-cols-2 gap-1.5 sm:grid-cols-4" : allBoolean && !narrow ? "grid grid-cols-1 gap-1 sm:grid-cols-2" : allBoolean ? "space-y-1" : "space-y-1.5"
          }`}
        >
          {fields.map((f) => {
            const inline = f.type === "boolean";
            const wide = allBoolean && !narrow && f.type !== "boolean";
            const node = renderFieldWrapper(
              f,
              <fieldset disabled={readOnly} className="contents">
                {renderFieldInput(f)}
              </fieldset>,
              { inline }
            );
            return wide ? (
              <div key={f.key} className="sm:col-span-2">
                {node}
              </div>
            ) : (
              node
            );
          })}
        </div>
      </section>
    );
  };

  // Initial Assessment pairs the Yes / No history (Neurology "cardiac_history",
  // Orthopedics "past_history") with clinical_notes side by side like the A4 PDF
  const HISTORY_IDS = ["cardiac_history", "past_history"];
  const historySec = doctorSections.find((s) => HISTORY_IDS.includes(s.section_id || s.id));
  const notesSec = doctorSections.find((s) => (s.section_id || s.id) === "clinical_notes");
  const paired = new Set(historySec && notesSec ? [historySec.section_id || historySec.id, "clinical_notes"] : []);
  const otherDoctorSections = doctorSections.filter((s) => !paired.has(s.section_id || s.id));

  const uhidMissing = !uhid.trim();

  return (
    <div className="mx-auto max-w-[880px] space-y-4 rounded-xl border border-[var(--border-soft)] bg-white p-4 shadow-sm sm:p-5">
      {/* Hospital header */}
      <div className="flex flex-wrap items-end justify-between gap-2 border-b-2 border-[var(--text-heading)] pb-2">
        <div>
          <div className="text-[13px] font-extrabold uppercase tracking-wide text-[var(--text-heading)]">KG Hospital, Coimbatore</div>
          <div className="text-[13px] font-bold text-[var(--primary)]">
            {template.title || template.display_name || template.template_id}
          </div>
        </div>
        <div className="text-right text-[11.5px] text-[var(--text-secondary)]">
          <div>Date: {new Date().toLocaleDateString()}</div>
          <div>
            Consultant: <span className="font-semibold text-[var(--text-heading)]">{names.senior_doctor || "—"}</span>
          </div>
        </div>
      </div>

      {/* Who is on this note, by role */}
      <div className="flex flex-wrap items-center gap-x-5 gap-y-1.5 rounded-md border border-[var(--border-soft)] px-3 py-2 text-[12px]" aria-label="Care team">
        <RoleName role="nurse" label="Nurse" name={names.nurse} />
        <RoleName role="junior_doctor" label="Jr. Doctor" name={names.junior_doctor} />
        <RoleName role="senior_doctor" label="Sr. Doctor (Consultant)" name={names.senior_doctor} />
      </div>

      {/* Patient block */}
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
        <div>
          <label htmlFor="patient-uhid" className="mb-1 block text-[11px] font-bold uppercase tracking-wide text-[var(--text-secondary)]">
            Patient UHID <span className="text-[var(--danger)]">*</span>
          </label>
          <input
            id="patient-uhid"
            type="text"
            value={uhid}
            readOnly={readOnly || readOnlyIdentity}
            disabled={readOnly}
            onChange={(e) => onUhidChange(e.target.value)}
            onBlur={() => onUhidCommit?.()}
            onKeyDown={(e) => {
              if (e.key === "Enter") e.currentTarget.blur();
            }}
            placeholder="e.g. KG-2026-001"
            className={`${INPUT} font-mono font-bold ${uhidMissing ? "border-[var(--warning-border-strong)] bg-[var(--warning-surface-soft)]" : ""} ${
              readOnly || readOnlyIdentity ? "bg-[var(--canvas)]" : ""
            }`}
          />
          {uhidMissing && (
            <p className="mt-1 text-[11.5px] font-semibold text-[var(--warning)]">Required before you can record or save.</p>
          )}
        </div>
        <div>
          <label htmlFor="patient-name" className="mb-1 block text-[11px] font-bold uppercase tracking-wide text-[var(--text-secondary)]">
            Patient name
          </label>
          <input
            id="patient-name"
            type="text"
            value={patientName}
            readOnly={readOnly}
            disabled={readOnly}
            onChange={(e) => onPatientNameChange(e.target.value)}
            placeholder="Patient full name"
            className={`${INPUT} ${readOnly ? "bg-[var(--canvas)]" : ""}`}
          />
        </div>
      </div>

      {/* Legend */}
      <div className="flex flex-wrap items-center gap-x-4 gap-y-1 rounded-md bg-[var(--canvas)] px-3 py-1.5 text-[11px] font-semibold text-[var(--text-secondary)]">
        <span className="inline-flex items-center gap-1.5">
          <span className="h-3 w-1 rounded-full bg-[var(--source-ai)]" /> AI filled
        </span>
        <span className="inline-flex items-center gap-1.5">
          <Icon.Lock size={11} /> Edited (AI won’t overwrite)
        </span>
        <span className="inline-flex items-center gap-1.5">
          <span className="h-3 w-1 rounded-full bg-[var(--warning-border-strong)]" /> Needs review
        </span>
        <span className="inline-flex items-center gap-1.5">
          <span className="h-3 w-1 rounded-full" style={{ background: "var(--role-senior)" }} /> Changed by Sr.
        </span>
        <span className="inline-flex items-center gap-1.5 text-[var(--source-highlight-border)]">
          <Icon.Link size={11} /> Show source
        </span>
      </div>

      {/* Section 1: vitals & allergy (nurse, Jr. or Sr. doctor) */}
      <div className="space-y-2">
        <div className="flex items-center gap-2 rounded-md px-3 py-1.5" style={{ background: "var(--role-nurse-surface)" }}>
          <RoleBadge role="nurse" />
          <span className="text-[12px] font-extrabold uppercase tracking-wide" style={{ color: "var(--role-nurse)" }}>
            {nurseSections.some((s) => (s.section_id || s.id) === "allergy") ? <>Vitals &amp; allergy</> : "Vitals"}
          </span>
          {names.nurse && <span className="text-[12px] font-semibold text-[var(--text-secondary)]">· {names.nurse}</span>}
        </div>
        {nurseSections.map(renderSectionBox)}
      </div>

      {/* Section 2: doctor */}
      <div className="space-y-2">
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-md px-3 py-1.5" style={{ background: "var(--role-senior-surface)" }}>
          <div className="flex items-center gap-2">
            <RoleBadge role="junior_doctor" />
            <RoleBadge role="senior_doctor" className="-ml-1.5 ring-2 ring-white" />
            <span className="text-[12px] font-extrabold uppercase tracking-wide" style={{ color: "var(--role-senior)" }}>
              Doctor assessment
            </span>
            <span className="text-[12px] font-semibold text-[var(--text-secondary)]">
              · {[names.junior_doctor && `Jr: ${names.junior_doctor}`, names.senior_doctor && `Sr: ${names.senior_doctor}`].filter(Boolean).join(" · ")}
            </span>
          </div>
          <div className="flex items-center gap-2">
            {diffCount > 0 && (
              <span className="rounded-full px-2 py-0.5 text-[11px] font-bold text-white" style={{ background: "var(--role-senior)" }}>
                {diffCount} {diffCount === 1 ? "change" : "changes"} by Sr.
              </span>
            )}
            <label className="inline-flex cursor-pointer items-center gap-1.5 text-[11.5px] font-semibold text-[var(--text-secondary)]">
              <input
                type="checkbox"
                checked={showDiffs}
                onChange={(e) => onShowDiffsChange?.(e.target.checked)}
                className="h-3.5 w-3.5 accent-[var(--role-senior)]"
              />
              Show Jr vs Sr changes
            </label>
          </div>
        </div>

        {historySec && notesSec ? (
          <div className="grid grid-cols-1 gap-2 xl:grid-cols-2">
            {renderSectionBox(historySec, { narrow: true })}
            {renderSectionBox(notesSec)}
          </div>
        ) : null}

        {otherDoctorSections.map(renderSectionBox)}
      </div>
    </div>
  );
}
