/**
 * Renders one template field as an editable control.
 *
 * Value shapes come from backend response_parser._coerce:
 *   text, textarea      -> string | null
 *   list, checkbox_group -> string[]
 *   boolean             -> "YES" | "NO" | null
 *   boolean_with_date   -> { answer, date }
 *   boolean_with_text   -> { answer, text }
 *   radio_group         -> string | null
 *
 * A new field type is a new case in the switch — nothing else changes.
 */

import { useState, useRef } from "react";
import Button, { PlusIcon } from "./Button";

// --radius-input / --border-input, straight from the system. No text colour
// here: the textarea's highlight overlay reuses this class and sets its own.
const inputClass =
  "w-full rounded-lg border border-[var(--border-input)] bg-[var(--surface-card)] px-3 py-2 text-sm " +
  "placeholder:text-[var(--text-placeholder)] " +
  "focus:border-[var(--primary)] focus:outline-none focus:shadow-[0_0_0_3px_rgba(37,108,146,0.15)]";

// Single-line controls share one height, so a row of them lines up.
const lineClass = `${inputClass} h-10 py-0`;


function TextField({ value, onChange }) {
  return (
    <input
      type="text"
      className={lineClass}
      value={value ?? ""}
      onChange={(e) => onChange(e.target.value)}
    />
  );
}


const escapeRe = (t) => t.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");

// Splits text into runs, marking the ones that are a flagged or corrected drug
// name. Same boundary rule as the backend sweep, so what gets highlighted is
// exactly what a click would replace.
function markRuns(text, marks) {
  const valid = (marks ?? []).filter((m) => m.span && m.span.trim());
  if (!valid.length || !text) return [{ text }];

  const alts = valid.map((m) => m.span.trim().split(/\s+/).map(escapeRe).join("\\s+"));
  const re = new RegExp(`(?<![A-Za-z0-9])(${alts.join("|")})(?![A-Za-z0-9])`, "gi");
  const norm = (t) => t.toLowerCase().replace(/\s+/g, " ").trim();

  const runs = [];
  let last = 0;
  for (const hit of text.matchAll(re)) {
    if (hit.index > last) runs.push({ text: text.slice(last, hit.index) });
    const found = valid.find((v) => norm(v.span) === norm(hit[0]));
    runs.push({ text: hit[0], kind: found?.kind ?? "flag" });
    last = hit.index + hit[0].length;
  }
  if (last < text.length) runs.push({ text: text.slice(last) });
  return runs;
}

function TextAreaField({ value, onChange, marks }) {
  const backdrop = useRef(null);
  const text = value ?? "";
  const runs = markRuns(text, marks);

  // Nothing to point at — plain textarea, no overlay to keep in sync.
  if (runs.length < 2) {
    return (
      <textarea
        rows={3}
        className={inputClass}
        value={text}
        onChange={(e) => onChange(e.target.value)}
      />
    );
  }

  // A textarea cannot style part of its own value, so an identically laid out
  // div sits behind it carrying only the highlight rectangles. The textarea is
  // transparent-backgrounded and draws the real, editable text on top.
  return (
    <div className="relative">
      <div
        ref={backdrop}
        aria-hidden="true"
        className={`${inputClass} pointer-events-none absolute inset-0 overflow-hidden whitespace-pre-wrap break-words text-transparent`}
      >
        {runs.map((run, i) =>
          run.kind ? (
            <mark
              key={i}
              className={
                run.kind === "fixed"
                  ? "rounded bg-emerald-200/70 text-transparent"
                  : "rounded bg-amber-200/80 text-transparent"
              }
            >
              {run.text}
            </mark>
          ) : (
            <span key={i}>{run.text}</span>
          )
        )}
      </div>
      <textarea
        rows={3}
        className={`${inputClass} relative bg-transparent`}
        value={text}
        onChange={(e) => onChange(e.target.value)}
        onScroll={(e) => {
          if (backdrop.current) backdrop.current.scrollTop = e.target.scrollTop;
        }}
      />
    </div>
  );
}


function RemoveButton({ label, onClick }) {
  return (
    <button
      type="button"
      aria-label={label}
      title={label}
      onClick={onClick}
      className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg text-[var(--text-tertiary)] hover:bg-[var(--border-soft)] hover:text-[var(--text-body)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--focus-ring)]"
    >
      <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
        <path d="M18 6 6 18" />
        <path d="m6 6 12 12" />
      </svg>
    </button>
  );
}

/**
 * Card around an editable list: column labels on top, rows in the middle, the
 * add action at the foot. `columns` is [{ key, label, className }]; the labels
 * line up with the inputs below because both rows use the same gap.
 */
function ListCard({ columns, addLabel, onAdd, extraAction, children }) {
  return (
    <div className="overflow-hidden rounded-[var(--radius-card)] border border-[var(--border-card)] bg-[var(--surface-card)] shadow-[var(--shadow-resting)]">
      <div className="flex gap-2 border-b border-[var(--border-card)] bg-[var(--surface-nested)] px-4 py-2.5 text-xs font-bold uppercase tracking-[var(--ls-overline)] text-[var(--text-label)]">
        {columns.map((c) => (
          <span key={c.key} className={c.className}>{c.label}</span>
        ))}
        <span aria-hidden="true" className="w-9 shrink-0" />
      </div>

      <div className="space-y-2.5 p-4">{children}</div>

      <div className="flex flex-wrap items-center gap-x-3 gap-y-2 border-t border-[var(--border-card)] px-4 py-3">
        <Button variant="outline" icon={<PlusIcon />} onClick={onAdd}>{addLabel}</Button>
        {extraAction && (
          <>
            <span aria-hidden="true" className="h-4 w-px bg-[var(--border-default)]" />
            {extraAction}
          </>
        )}
      </div>
    </div>
  );
}

function ListField({ field, value, onChange }) {
  const items = value?.length ? value : [""];

  return (
    <ListCard
      columns={[{ key: "line", label: field.line_format ?? field.label, className: "flex-1" }]}
      addLabel="Add test"
      onAdd={() => onChange([...items, ""])}
    >
      {items.map((item, i) => (
        <div key={i} className="flex items-center gap-2">
          <input
            type="text"
            className={`${lineClass} min-w-0 flex-1`}
            aria-label={field.line_format ?? field.label}
            placeholder={field.line_example ?? field.line_format ?? field.label}
            value={item}
            onChange={(e) => onChange(items.map((it, j) => (j === i ? e.target.value : it)))}
          />
          <RemoveButton label="Remove test" onClick={() => onChange(items.filter((_, j) => j !== i))} />
        </div>
      ))}
    </ListCard>
  );
}

// A flag's span and a change's `to` are the bare drug name, while the cell also
// carries the dose ("Amlodipine 5mg"), so the note is matched on the leading
// name rather than the whole cell.
// The template labels the drug column "Drug with dosage"; on screen the column
// head reads shorter. Anything not listed shows the template's own label.
const COLUMN_LABELS = { drug: "Drug and dose" };

const leads = (cell, name) =>
  typeof cell === "string" && typeof name === "string" &&
  cell.toLowerCase().startsWith(name.toLowerCase());

function MedicationListField({ field, value, onChange, flags = [], changes = [], onKeep, onResolve, onRevert, extraAction }) {
  const blank = {
    drug: "",
    morning: false,
    afternoon: false,
    evening: false,
    night: false,
    duration: "",
  };

  const rawRows = value?.length ? value : [blank];
  const rows = rawRows.map((r) => {
    if (typeof r !== "object" || r === null) {
      return { ...blank, drug: String(r || "") };
    }
    const freq = String(r.frequency || "").toUpperCase();
    return {
      drug: r.drug ?? "",
      morning: Boolean(r.morning) || (r.morning === undefined && /OD|BD|TID|QID|\bM\b/.test(freq)),
      afternoon: Boolean(r.afternoon) || (r.afternoon === undefined && /TID|QID|\bA\b/.test(freq)),
      evening: Boolean(r.evening) || (r.evening === undefined && /\bE\b/.test(freq)),
      night: Boolean(r.night) || (r.night === undefined && /BD|TID|QID|HS|\bN\b/.test(freq)),
      duration: r.duration ?? "",
    };
  });

  const update = (i, subKey, val) =>
    onChange(rows.map((row, j) => (j === i ? { ...row, [subKey]: val } : row)));

  const columns = [
    { key: "drug", label: "Drug with dosage", className: "min-w-0 flex-1" },
    { key: "timing", label: "Time (Morning / Afternoon / Evening / Night)", className: "flex-none" },
    { key: "duration", label: "Duration", className: "w-28 sm:w-36 flex-none" },
  ];

  return (
    <ListCard columns={columns} addLabel="Add medication" onAdd={() => onChange([...rows, blank])} extraAction={extraAction}>
      {rows.map((row, i) => {
        const rowValue = row.drug;
        const rowFlags = flags.filter((f) => leads(rowValue, f.span));
        const rowChanges = changes.filter((c) => leads(rowValue, c.to));

        return (
          <div key={i} className="space-y-1">
            <div className="flex flex-wrap sm:flex-nowrap items-center gap-2">
              {/* Drug with dosage */}
              <div className="min-w-0 flex-1 w-full sm:w-auto">
                <input
                  type="text"
                  className={lineClass}
                  aria-label="Drug with dosage"
                  placeholder="e.g. Aspirin 75mg"
                  value={row.drug}
                  onChange={(e) => update(i, "drug", e.target.value)}
                />
              </div>

              {/* Timing checkboxes: Morning, Afternoon, Evening, Night */}
              <div className="flex items-center gap-2 sm:gap-3 rounded-lg border border-gray-200 bg-gray-50/80 px-2.5 py-1.5 shadow-2xs">
                <label className="flex items-center gap-1 text-xs font-semibold text-gray-700 cursor-pointer select-none hover:text-indigo-600 transition">
                  <input
                    type="checkbox"
                    checked={Boolean(row.morning)}
                    onChange={(e) => update(i, "morning", e.target.checked)}
                    className="h-3.5 w-3.5 rounded border-gray-300 text-indigo-600 focus:ring-indigo-500 cursor-pointer"
                  />
                  <span>Morning</span>
                </label>
                <label className="flex items-center gap-1 text-xs font-semibold text-gray-700 cursor-pointer select-none hover:text-indigo-600 transition">
                  <input
                    type="checkbox"
                    checked={Boolean(row.afternoon)}
                    onChange={(e) => update(i, "afternoon", e.target.checked)}
                    className="h-3.5 w-3.5 rounded border-gray-300 text-indigo-600 focus:ring-indigo-500 cursor-pointer"
                  />
                  <span>Afternoon</span>
                </label>
                <label className="flex items-center gap-1 text-xs font-semibold text-gray-700 cursor-pointer select-none hover:text-indigo-600 transition">
                  <input
                    type="checkbox"
                    checked={Boolean(row.evening)}
                    onChange={(e) => update(i, "evening", e.target.checked)}
                    className="h-3.5 w-3.5 rounded border-gray-300 text-indigo-600 focus:ring-indigo-500 cursor-pointer"
                  />
                  <span>Evening</span>
                </label>
                <label className="flex items-center gap-1 text-xs font-semibold text-gray-700 cursor-pointer select-none hover:text-indigo-600 transition">
                  <input
                    type="checkbox"
                    checked={Boolean(row.night)}
                    onChange={(e) => update(i, "night", e.target.checked)}
                    className="h-3.5 w-3.5 rounded border-gray-300 text-indigo-600 focus:ring-indigo-500 cursor-pointer"
                  />
                  <span>Night</span>
                </label>
              </div>

              {/* Duration field */}
              <div className="w-28 sm:w-36 flex-none">
                <input
                  type="text"
                  className={lineClass}
                  aria-label="Duration"
                  placeholder="e.g. 5 days"
                  value={row.duration}
                  onChange={(e) => update(i, "duration", e.target.value)}
                />
              </div>

              <RemoveButton label="Remove medication" onClick={() => onChange(rows.filter((_, j) => j !== i))} />
            </div>

            <FieldNotes
              flags={rowFlags}
              changes={rowChanges}
              onPickCandidate={(flag, candidate) => onResolve(flag.span, candidate)}
              onKeep={onKeep}
              onRevert={onRevert}
            />
          </div>
        );
      })}
    </ListCard>
  );
}

function ObjectListField({ field, value, onChange, flags = [], changes = [], onKeep, onResolve, onRevert, extraAction }) {
  const subs = field.item_fields ?? [];
  const blank = Object.fromEntries(subs.map((s) => [s.key, ""]));
  const rows = value?.length ? value : [blank];
  const vocabKey = subs.find((s) => s.vocab_domain)?.key;

  const update = (i, subKey, text) =>
    onChange(rows.map((row, j) => (j === i ? { ...row, [subKey]: text } : row)));

  // The frequency is a couple of letters ("OD", "BD"), so it gets a fixed
  // column and the drug takes the rest of the card.
  const widthOf = (sub) => (sub.key === "frequency" ? "w-[150px] flex-none" : "min-w-0 flex-1");
  const columns = subs.map((sub) => ({
    key: sub.key,
    label: COLUMN_LABELS[sub.key] ?? sub.label,
    className: widthOf(sub),
  }));

  return (
    <ListCard columns={columns} addLabel="Add medication" onAdd={() => onChange([...rows, blank])} extraAction={extraAction}>
      {rows.map((row, i) => {
        const rowValue = vocabKey ? row[vocabKey] : null;
        const rowFlags = vocabKey ? flags.filter((f) => leads(rowValue, f.span)) : [];
        const rowChanges = vocabKey ? changes.filter((c) => leads(rowValue, c.to)) : [];

        return (
          <div key={i}>
            <div className="flex items-center gap-2">
              {subs.map((sub) => (
                <div key={sub.key} className={widthOf(sub)}>
                  <input
                    type="text"
                    className={lineClass}
                    aria-label={sub.label}
                    placeholder={sub.example ?? sub.label}
                    value={row[sub.key] ?? ""}
                    onChange={(e) => update(i, sub.key, e.target.value)}
                  />
                </div>
              ))}
              <RemoveButton label="Remove medication" onClick={() => onChange(rows.filter((_, j) => j !== i))} />
            </div>
            <FieldNotes
              flags={rowFlags}
              changes={rowChanges}
              onPickCandidate={(flag, candidate) => onResolve(flag.span, candidate)}
              onKeep={onKeep}
              onRevert={onRevert}
            />
          </div>
        );
      })}
    </ListCard>
  );
}

// A filled green Yes, a filled dark No, and neither filled for a question nobody
// answered. With bare radios, "No" and "never asked" looked alike on a form full
// of history items. Double-click (or Delete) clears an answer back to
// unanswered. Value is "YES" | "NO" | null, as before.
const ANSWERS = [
  { value: "YES", label: "Yes", on: "bg-emerald-600 text-white" },
  { value: "NO", label: "No", on: "bg-slate-700 text-white" },
];

export function BooleanField({ label, value, onChange, compact = false }) {
  const current = value ?? null;

  return (
    <div
      role="radiogroup"
      aria-label={label}
      className="inline-flex overflow-hidden rounded-lg border border-[var(--border-input)] bg-[var(--surface-card)]"
    >
      {ANSWERS.map((answer, i) => {
        const selected = current === answer.value;
        return (
          <button
            key={answer.label}
            type="button"
            role="radio"
            aria-checked={selected}
            onClick={() => onChange(answer.value)}
            onDoubleClick={() => onChange(null)}
            onKeyDown={(e) => {
              if (e.key === "Delete" || e.key === "Backspace") onChange(null);
            }}
            title={selected ? "Double-click to clear" : undefined}
            className={
              (compact ? "h-7 px-2.5 " : "h-9 px-3 ") +
              "text-xs font-semibold focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-[var(--focus-ring)] " +
              (i > 0 ? "border-l border-[var(--border-input)] " : "") +
              (selected ? answer.on : "text-[var(--text-tertiary)] hover:bg-[var(--border-soft)]")
            }
          >
            {answer.label}
          </button>
        );
      })}
    </div>
  );
}


function BooleanWithField({ field, value, onChange, extraKey }) {
  const answer = value?.answer ?? null;
  const extra = value?.[extraKey] ?? "";
  const label = extraKey === "date" ? field.date_label : field.text_label;

  return (
    <div className="space-y-2">
      <BooleanField
        label={field.label}
        value={answer}
        onChange={(a) => onChange({ answer: a, [extraKey]: extra })}
      />
      {answer === "YES" && (
        <div>
          {label && <span className="mb-1 block text-xs text-gray-500">{label}</span>}
          <input
            type="text"
            className={lineClass}
            placeholder={extraKey === "date" ? "e.g. 5 years" : undefined}
            value={extra}
            onChange={(e) => onChange({ answer, [extraKey]: e.target.value })}
          />
        </div>
      )}
    </div>
  );
}


function CheckboxGroupField({ field, value, onChange }) {
  const selected = value ?? [];

  const toggle = (option) =>
    onChange(
      selected.includes(option)
        ? selected.filter((s) => s !== option)
        : [...selected, option]
    );

  return (
    <div className="flex flex-wrap gap-3">
      {(field.options ?? []).map((option) => (
        <label key={option} className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={selected.includes(option)} onChange={() => toggle(option)} />
          {option}
        </label>
      ))}
    </div>
  );
}


function RadioGroupField({ field, value, onChange }) {
  return (
    <div className="flex flex-wrap gap-3">
      {(field.options ?? []).map((option) => (
        <label key={option} className="flex items-center gap-2 text-sm">
          <input type="radio" checked={value === option} onChange={() => onChange(option)} />
          {option}
        </label>
      ))}
    </div>
  );
}


function FieldNotes({ flags, changes, onPickCandidate, onKeep, onRevert }) {
  if (!flags.length && !changes.length) return null;

  // Three outcomes, three weights. An exact match is reassurance, so it stays
  // quiet; a name that matched nothing is the one worth catching the eye.
  const ambiguous = flags.filter((f) => f.type === "AMBIGUOUS_MATCH");
  const exact = flags.filter((f) => f.type === "EXACT_MATCH");
  const missing = flags.filter((f) => f.type === "NO_MATCH");

  return (
    <div className="mt-1 space-y-1 pl-0.5">
      {/* Candidates are chips, not links: they look pressable, they cost one
          slim line instead of a banner, and "Keep" is an explicit way out —
          without it the only exit from a flag is retyping the name. */}
      {ambiguous.map((flag, i) => (
        <div key={i} className="flex flex-wrap items-center gap-1.5 text-xs">
          <span className="text-gray-500">Did you mean</span>
          {flag.candidates.map((candidate) => (
            <button
              key={candidate}
              type="button"
              onClick={() => onPickCandidate(flag, candidate)}
              className="rounded-full border border-amber-300 bg-amber-50 px-2.5 py-0.5 text-amber-900 hover:bg-amber-100"
            >
              {candidate}
            </button>
          ))}
          <button
            type="button"
            onClick={() => onKeep?.(flag)}
            className="rounded-full border border-gray-200 px-2.5 py-0.5 text-gray-500 hover:bg-gray-50"
          >
            Keep “{flag.span}”
          </button>
        </div>
      ))}

      {missing.map((flag, i) => (
        <div key={i} className="flex flex-wrap items-center gap-1.5 text-xs">
          <span className="text-amber-700 font-medium">
            Unclear drug match: “{flag.span}” is not in the formulary — select or verify spelling
          </span>
          <button
            type="button"
            onClick={() => onKeep?.(flag)}
            className="rounded-full border border-gray-200 px-2.5 py-0.5 text-gray-500 hover:bg-gray-50"
          >
            Keep as is
          </button>
        </div>
      ))}

      {changes.map((change, i) => (
        <div key={i} className="flex items-center gap-2 text-xs text-emerald-700">
          <span>✓ corrected from “{change.from}”</span>
          {onRevert && (
            <button
              type="button"
              onClick={() => onRevert(change)}
              className="underline hover:text-emerald-900"
            >
              Undo
            </button>
          )}
        </div>
      ))}

      {exact.map((flag, i) => (
        <div key={i} className="text-xs text-emerald-700">
          ✓ matches “{flag.canonical}” in the drug list
        </div>
      ))}
    </div>
  );
}


// `listActions` is an extra action shown beside "Add …" under an object list.
export default function FieldRenderer({ field, value, onChange, flags = [], changes = [], onResolve, onRevert, hideLabel = false, alignLabel = false, listActions, updated = false }) {
  // "Keep as heard" has to hide the flag, and flags come from the note as
  // read-only props — so the dismissal lives here, per field.
  const [kept, setKept] = useState([]);
  const liveFlags = flags.filter((f) => !kept.includes(f.span));
  const keep = (flag) => setKept((prev) => [...prev, flag.span]);

  // Resolving and reverting are both owned by ReviewPage: the same
  // mistranscription can sit in several fields, and one click has to settle all
  // of them — including fields this component cannot see. Reverting in
  // particular must replace the name inside the value ("continue Amlodipine."),
  // never the value itself.
  const pickCandidate = (flag, candidate) => onResolve(flag.span, candidate);

  // Amber for a name still in question, green for one already corrected.
  const marks = [
    ...liveFlags.map((f) => ({ span: f.span, kind: "flag" })),
    ...changes.map((c) => ({ span: c.to, kind: "fixed" })),
  ];

  const control = () => {
    switch (field.type) {
      case "text":
        return <TextField value={value} onChange={onChange} />;
      case "textarea":
        return <TextAreaField value={value} onChange={onChange} marks={marks} />;
      case "list":
        if (field.key === "medications") {
          return (
            <MedicationListField
              field={field}
              value={value}
              onChange={onChange}
              flags={liveFlags}
              changes={changes}
              onKeep={keep}
              onResolve={onResolve}
              onRevert={onRevert}
              extraAction={listActions}
            />
          );
        }
        return field.item_fields
          ? <ObjectListField field={field} value={value} onChange={onChange} flags={liveFlags} changes={changes} onKeep={keep} onResolve={onResolve} onRevert={onRevert} extraAction={listActions} />
          : <ListField field={field} value={value} onChange={onChange} />;
      case "boolean":
        return <BooleanField label={field.label} value={value} onChange={onChange} />;
      case "boolean_with_date":
        return <BooleanWithField field={field} value={value} onChange={onChange} extraKey="date" />;
      case "boolean_with_text":
        return <BooleanWithField field={field} value={value} onChange={onChange} extraKey="text" />;
      case "checkbox_group":
        return <CheckboxGroupField field={field} value={value} onChange={onChange} />;
      case "radio_group":
        return <RadioGroupField field={field} value={value} onChange={onChange} />;
      default:
        return <div className="text-sm text-red-600">Unknown field type: {field.type}</div>;
    }
  };

  const perRowNotes = field.type === "list" && field.item_fields;

  return (
    // `updated`: the senior doctor's recording just changed this field. The
    // edge and chip stay until the field is edited or the note is approved.
    <div className={updated ? "relative mb-3 rounded-md border-l-4 border-[var(--primary)] bg-[var(--surface-soft)] pl-2" : "mb-3"}>
      {updated && (
        <span className="absolute right-1 top-0 rounded bg-[var(--primary)] px-1.5 py-px text-[10px] font-bold uppercase tracking-wide text-white">
          Updated
        </span>
      )}
      {!hideLabel && (
        <label
          className={`mb-1 block text-sm font-semibold text-[var(--text-label)] ${alignLabel ? "h-10 overflow-hidden" : ""}`}
        >
          {field.label}
        </label>
      )}
      {control()}
      {!perRowNotes && (
        <FieldNotes
          flags={liveFlags}
          changes={changes}
          onPickCandidate={pickCandidate}
          onKeep={keep}
          onRevert={onRevert}
        />
      )}
    </div>
  );
}