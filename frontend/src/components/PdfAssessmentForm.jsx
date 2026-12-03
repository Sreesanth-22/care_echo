import { useState, useRef } from "react";
import { searchFormulary } from "../api/client";

const NURSE_SECTION_IDS = new Set(["vitals", "allergy"]);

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

function DrugAutocompleteInput({
  value,
  chemicalName,
  formularyMatched,
  ambiguity,
  onChange,
  onSelectFormulary,
  onFocusField,
}) {
  const [suggestions, setSuggestions] = useState([]);
  const [open, setOpen] = useState(false);
  const timerRef = useRef(null);

  const candidates = ambiguity?.candidates || [];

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

  const dropdownList = suggestions.length > 0 ? suggestions : candidates;

  return (
    <div className="relative w-full">
      <div className="flex items-center gap-1.5">
        <input
          type="text"
          value={value || ""}
          onChange={(e) => handleInput(e.target.value)}
          onFocus={() => {
            onFocusField?.();
            if (dropdownList.length > 0) setOpen(true);
          }}
          onBlur={() => setTimeout(() => setOpen(false), 180)}
          placeholder="Type drug name or pick from formulary..."
          className={`w-full rounded border px-2 py-1 text-xs focus:outline-none focus:ring-1 ${
            ambiguity
              ? "border-amber-400 bg-amber-50/40 focus:ring-amber-500"
              : "border-gray-300 bg-white focus:border-indigo-500 focus:ring-indigo-500"
          }`}
        />
        {formularyMatched && (
          <span
            title={chemicalName || "Matched in hospital formulary"}
            className="shrink-0 rounded bg-emerald-50 border border-emerald-200 px-1.5 py-0.5 text-[10px] font-semibold text-emerald-700"
          >
            ✓ Formulary
          </span>
        )}
      </div>

      {chemicalName && (
        <div className="mt-0.5 text-[10px] text-gray-500 truncate">
          Generic: {chemicalName}
        </div>
      )}

      {/* Uncertain drug dropdown prompt */}
      {ambiguity && candidates.length > 0 && (
        <div className="mt-1 flex flex-wrap items-center gap-1.5">
          <span className="text-[10px] font-semibold text-amber-700">
            Uncertain match — select or keep typed:
          </span>
          <select
            value=""
            onChange={(e) => {
              const chosen = candidates.find((c) => c.drug_name === e.target.value);
              if (chosen) onSelectFormulary(chosen);
            }}
            className="rounded border border-amber-300 bg-amber-50 px-1.5 py-0.5 text-[11px] font-medium text-amber-900 focus:outline-none"
          >
            <option value="">Choose relevant medicine…</option>
            {candidates.map((c) => (
              <option key={c.drug_name} value={c.drug_name}>
                {c.drug_name} {c.chemical_name ? `(${c.chemical_name})` : ""}
              </option>
            ))}
          </select>
        </div>
      )}

      {/* Live autocomplete dropdown when typing manually */}
      {open && dropdownList.length > 0 && (
        <div className="absolute left-0 right-0 z-30 mt-1 max-h-44 overflow-y-auto rounded-md border border-gray-200 bg-white shadow-lg">
          {dropdownList.map((item) => (
            <button
              key={item.drug_name}
              type="button"
              onMouseDown={(e) => {
                e.preventDefault();
                onSelectFormulary(item);
                setOpen(false);
              }}
              className="flex w-full items-center justify-between px-2.5 py-1.5 text-left text-xs hover:bg-indigo-50 border-b border-gray-100 last:border-b-0"
            >
              <span className="font-semibold text-gray-900">{item.drug_name}</span>
              {item.chemical_name && (
                <span className="ml-2 text-[10px] text-gray-500 truncate max-w-[45%]">
                  {item.chemical_name}
                </span>
              )}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

export default function PdfAssessmentForm({
  template,
  uhid,
  onUhidChange,
  patientName,
  onPatientNameChange,
  values = {},
  jrValues = {},
  diffs = {},
  lockedFields = [],
  sourceMap = {},
  ambiguities = {},
  onFieldChange,
  onRevertField,
  onInspectField,
  juniorDoctorName,
  seniorDoctorName = "Dr. Sumathi S",
}) {
  const [showDiffs, setShowDiffs] = useState(true);
  const [expandedDiffKey, setExpandedDiffKey] = useState(null);

  if (!template) {
    return (
      <div className="flex h-64 items-center justify-center rounded-xl border border-gray-200 bg-white text-sm text-gray-400">
        Loading A4 assessment template…
      </div>
    );
  }

  const lockedSet = new Set(lockedFields || []);
  const diffCount = Object.keys(diffs || {}).length;
  const sections = template.sections || [];
  const nurseSections = sections.filter((s) => NURSE_SECTION_IDS.has(s.section_id || s.id));
  const doctorSections = sections.filter((s) => !NURSE_SECTION_IDS.has(s.section_id || s.id));

  const inspect = (key) => {
    onInspectField?.(key);
  };

  const renderFieldWrapper = (field, content) => {
    const key = field.key;
    const hasDiff = showDiffs && Boolean(diffs[key]);
    const hasSource = Boolean(sourceMap[key]?.length);
    const amb = ambiguities[key];
    const isLocked = lockedSet.has(key);

    return (
      <div
        key={key}
        onMouseEnter={() => inspect(key)}
        onFocus={() => inspect(key)}
        className={`rounded p-1.5 transition-colors ${
          hasDiff
            ? "bg-amber-50/70 ring-1 ring-amber-400"
            : amb
            ? "bg-orange-50/60 ring-1 ring-orange-300"
            : "hover:bg-slate-50/80"
        }`}
      >
        <div className="flex items-center justify-between gap-2 mb-1">
          <label className="text-[11px] font-semibold text-gray-700 flex items-center gap-1.5">
            <span>{field.label || key}</span>
            {isLocked && (
              <span title="Manually edited (locked from AI overwrite)" className="text-[10px] text-indigo-600 font-medium">
                (Edited)
              </span>
            )}
            {hasSource && (
              <span title="Hover or focus to highlight source in transcript" className="h-1.5 w-1.5 rounded-full bg-indigo-400 inline-block" />
            )}
          </label>

          {hasDiff && (
            <button
              type="button"
              onClick={() => {
                setExpandedDiffKey(expandedDiffKey === key ? null : key);
                inspect(key);
              }}
              className="rounded-full bg-amber-100 border border-amber-300 px-1.5 py-0.5 text-[10px] font-semibold text-amber-800 hover:bg-amber-200"
            >
              Modified by Sr.
            </button>
          )}
        </div>

        {content}

        {hasDiff && expandedDiffKey !== key && (
          <div className="mt-1 flex items-center justify-between gap-2 rounded bg-amber-100/70 px-2 py-0.5 text-[10px] text-amber-900">
            <span className="truncate">
              <strong>Jr. Doctor:</strong>{" "}
              <span className="line-through text-gray-600">{formatDiffValue(diffs[key].jr)}</span>
            </span>
            <button
              type="button"
              onClick={() => onRevertField?.(key)}
              className="shrink-0 font-semibold text-amber-900 underline hover:text-amber-700"
            >
              Revert
            </button>
          </div>
        )}

        {amb && (
          <div className="mt-1 rounded bg-orange-100/80 px-2 py-1 text-[10px] text-orange-900">
            <strong>Needs clinician check:</strong> {amb.message}
          </div>
        )}

        {hasDiff && expandedDiffKey === key && (
          <div className="mt-1.5 rounded border border-amber-300 bg-white p-2 text-[11px] shadow-xs space-y-1">
            <div className="flex items-start justify-between gap-2">
              <div>
                <span className="font-semibold text-red-700">Jr. Doctor: </span>
                <span className="line-through text-gray-600">{formatDiffValue(diffs[key].jr)}</span>
              </div>
              <button
                type="button"
                onClick={() => onRevertField?.(key)}
                className="shrink-0 rounded border border-gray-300 bg-gray-50 px-1.5 py-0.5 text-[10px] font-semibold text-gray-700 hover:bg-gray-100"
              >
                Revert to Jr.
              </button>
            </div>
            <div>
              <span className="font-semibold text-emerald-700">Sr. Doctor: </span>
              <span className="text-gray-900">{formatDiffValue(diffs[key].sr)}</span>
            </div>
          </div>
        )}
      </div>
    );
  };

  const renderFieldInput = (field) => {
    const key = field.key;
    const val = values[key];

    if (field.type === "textarea") {
      return (
        <textarea
          rows={3}
          value={val || ""}
          onChange={(e) => onFieldChange(key, e.target.value)}
          onFocus={() => inspect(key)}
          placeholder="Speak or type here…"
          className="w-full rounded border border-gray-300 bg-white px-2 py-1 text-xs text-gray-900 focus:border-indigo-500 focus:outline-none"
        />
      );
    }

    if (field.type === "boolean") {
      return (
        <div className="flex items-center gap-3">
          {[
            { label: "Yes", v: true },
            { label: "No", v: false },
          ].map((opt) => (
            <label key={opt.label} className="inline-flex items-center gap-1 text-xs cursor-pointer">
              <input
                type="radio"
                name={`bool_${key}`}
                checked={val === opt.v}
                onChange={() => onFieldChange(key, opt.v)}
                onFocus={() => inspect(key)}
                className="accent-indigo-600"
              />
              <span>{opt.label}</span>
            </label>
          ))}
        </div>
      );
    }

    if (field.type === "boolean_with_text") {
      const obj = typeof val === "object" && val !== null ? val : { answer: null, details: "" };
      return (
        <div className="flex flex-wrap items-center gap-3">
          {[
            { label: "Yes", v: true },
            { label: "No", v: false },
          ].map((opt) => (
            <label key={opt.label} className="inline-flex items-center gap-1 text-xs cursor-pointer">
              <input
                type="radio"
                name={`bwt_${key}`}
                checked={obj.answer === opt.v}
                onChange={() => onFieldChange(key, { ...obj, answer: opt.v })}
                onFocus={() => inspect(key)}
                className="accent-indigo-600"
              />
              <span>{opt.label}</span>
            </label>
          ))}
          <input
            type="text"
            value={obj.details || ""}
            onChange={(e) => onFieldChange(key, { ...obj, details: e.target.value })}
            onFocus={() => inspect(key)}
            placeholder="Specify details if Yes…"
            className="flex-1 min-w-44 rounded border border-gray-300 bg-white px-2 py-1 text-xs focus:border-indigo-500 focus:outline-none"
          />
        </div>
      );
    }

    if (field.type === "radio_group") {
      return (
        <div className="flex flex-wrap gap-2">
          {(field.options || []).map((opt) => (
            <label key={opt} className="inline-flex items-center gap-1 rounded border border-gray-200 bg-white px-2 py-0.5 text-[11px] cursor-pointer">
              <input
                type="radio"
                name={`rg_${key}`}
                checked={val === opt}
                onChange={() => onFieldChange(key, opt)}
                onFocus={() => inspect(key)}
                className="accent-indigo-600"
              />
              <span>{opt}</span>
            </label>
          ))}
        </div>
      );
    }

    if (field.type === "checkbox_group") {
      const arr = Array.isArray(val) ? val : [];
      return (
        <div className="flex flex-wrap gap-2">
          {(field.options || []).map((opt) => {
            const checked = arr.includes(opt);
            return (
              <label
                key={opt}
                className={`inline-flex items-center gap-1 rounded border px-2 py-0.5 text-[11px] cursor-pointer ${
                  checked ? "border-indigo-400 bg-indigo-50 text-indigo-800 font-semibold" : "border-gray-200 bg-white text-gray-700"
                }`}
              >
                <input
                  type="checkbox"
                  checked={checked}
                  onChange={(e) => {
                    const next = e.target.checked ? [...arr, opt] : arr.filter((x) => x !== opt);
                    onFieldChange(key, next);
                  }}
                  onFocus={() => inspect(key)}
                  className="accent-indigo-600"
                />
                <span>{opt}</span>
              </label>
            );
          })}
        </div>
      );
    }

    if (field.type === "list" && key === "medications") {
      const meds = Array.isArray(val) ? val : [];
      const medAmbs = ambiguities.medications || {};
      return (
        <div className="space-y-2">
          <div className="overflow-x-auto border border-gray-300 rounded">
            <table className="w-full text-left text-xs">
              <thead className="bg-gray-100 border-b border-gray-300 text-[10px] uppercase text-gray-600">
                <tr>
                  <th className="py-1.5 px-2">Drug & Dosage (Formulary)</th>
                  <th className="py-1.5 px-1.5 text-center w-8">M</th>
                  <th className="py-1.5 px-1.5 text-center w-8">A</th>
                  <th className="py-1.5 px-1.5 text-center w-8">E</th>
                  <th className="py-1.5 px-1.5 text-center w-8">N</th>
                  <th className="py-1.5 px-2 w-24">Duration</th>
                  <th className="py-1.5 px-1.5 w-8"></th>
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-200">
                {meds.length === 0 && (
                  <tr>
                    <td colSpan={7} className="py-2 px-2 text-center text-[11px] text-gray-400 italic">
                      No medications drafted yet.
                    </td>
                  </tr>
                )}
                {meds.map((item, idx) => {
                  const row = typeof item === "object" && item !== null ? item : { drug: String(item || "") };
                  const updateRow = (patch) => {
                    const next = meds.map((m, i) => (i === idx ? { ...(typeof m === "object" ? m : { drug: m }), ...patch } : m));
                    onFieldChange("medications", next);
                  };
                  return (
                    <tr key={idx} className="bg-white align-top">
                      <td className="p-1.5">
                        <DrugAutocompleteInput
                          value={row.drug}
                          chemicalName={row.chemical_name}
                          formularyMatched={row.formulary_matched || row.formulary_verified}
                          ambiguity={medAmbs[String(idx)]}
                          onFocusField={() => inspect("medications")}
                          onChange={(text) => updateRow({ drug: text, formulary_verified: false, formulary_matched: false })}
                          onSelectFormulary={(chosen) =>
                            updateRow({
                              drug: chosen.drug_name,
                              chemical_name: chosen.chemical_name || "",
                              formulary_matched: true,
                              formulary_verified: true,
                            })
                          }
                        />
                      </td>
                      {["morning", "afternoon", "evening", "night"].map((slot) => (
                        <td key={slot} className="p-1.5 text-center pt-2.5">
                          <input
                            type="checkbox"
                            checked={Boolean(row[slot])}
                            onChange={(e) => updateRow({ [slot]: e.target.checked })}
                            onFocus={() => inspect("medications")}
                            className="accent-indigo-600"
                          />
                        </td>
                      ))}
                      <td className="p-1.5">
                        <input
                          type="text"
                          value={row.duration || ""}
                          onChange={(e) => updateRow({ duration: e.target.value })}
                          onFocus={() => inspect("medications")}
                          placeholder="5 days"
                          className="w-full rounded border border-gray-300 px-1.5 py-1 text-xs focus:border-indigo-500 focus:outline-none"
                        />
                      </td>
                      <td className="p-1.5 text-center pt-2">
                        <button
                          type="button"
                          onClick={() => onFieldChange("medications", meds.filter((_, i) => i !== idx))}
                          className="text-red-500 hover:text-red-700 font-bold text-xs"
                          title="Remove medication"
                        >
                          ×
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
            className="rounded border border-indigo-200 bg-indigo-50 px-2.5 py-1 text-[11px] font-semibold text-indigo-700 hover:bg-indigo-100"
          >
            + Add Medication
          </button>
        </div>
      );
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
          onFocus={() => inspect(key)}
          placeholder="One item per line…"
          className="w-full rounded border border-gray-300 bg-white px-2 py-1 text-xs focus:border-indigo-500 focus:outline-none"
        />
      );
    }

    return (
      <input
        type="text"
        value={val || ""}
        onChange={(e) => onFieldChange(key, e.target.value)}
        onFocus={() => inspect(key)}
        placeholder="—"
        className="w-full rounded border border-gray-300 bg-white px-2 py-1 text-xs text-gray-900 focus:border-indigo-500 focus:outline-none"
      />
    );
  };

  const renderSectionBox = (section) => {
    const secId = section.section_id || section.id;
    const isVitals = secId === "vitals";
    return (
      <div key={secId} className="border border-gray-400 bg-white">
        <div className="border-b border-gray-400 bg-gray-100 px-3 py-1 text-[11px] font-bold uppercase tracking-wide text-gray-800">
          {section.title || secId}
        </div>
        <div className={`p-2.5 ${isVitals ? "grid grid-cols-2 sm:grid-cols-4 gap-2" : "space-y-2"}`}>
          {(section.fields || []).map((f) => renderFieldWrapper(f, renderFieldInput(f)))}
        </div>
      </div>
    );
  };

  // Initial Assessment pairs cardiac_history + clinical_notes side by side like the A4 PDF
  const historySec = doctorSections.find((s) => (s.section_id || s.id) === "cardiac_history");
  const notesSec = doctorSections.find((s) => (s.section_id || s.id) === "clinical_notes");
  const otherDoctorSections = doctorSections.filter(
    (s) => !["cardiac_history", "clinical_notes"].includes(s.section_id || s.id)
  );

  return (
    <div className="mx-auto max-w-[820px] rounded-sm border border-gray-400 bg-white shadow-md p-5 space-y-3 text-gray-900">
      {/* Hospital A4 Header */}
      <div className="border-b-2 border-gray-800 pb-2 flex flex-wrap items-end justify-between gap-2">
        <div>
          <div className="text-sm font-extrabold tracking-wide uppercase text-gray-900">
            KG Hospital, Coimbatore
          </div>
          <div className="text-xs font-bold text-indigo-800">
            {template.title || template.template_id}
          </div>
        </div>
        <div className="text-[11px] text-gray-600 text-right">
          <div>Date: {new Date().toLocaleDateString()}</div>
          <div>
            Consultant: <span className="font-semibold text-gray-900">{seniorDoctorName}</span>
            {juniorDoctorName ? ` • Jr: ${juniorDoctorName}` : ""}
          </div>
        </div>
      </div>

      {/* Patient Block */}
      <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 border border-gray-400 bg-gray-50/70 p-2.5">
        <div>
          <label className="block text-[10px] font-bold uppercase text-gray-600 mb-0.5">
            Patient UHID *
          </label>
          <input
            type="text"
            value={uhid}
            onChange={(e) => onUhidChange(e.target.value)}
            placeholder="e.g. KG-2026-001"
            className="w-full rounded border border-gray-300 bg-white px-2 py-1 text-xs font-mono font-semibold focus:border-indigo-500 focus:outline-none"
          />
        </div>
        <div>
          <label className="block text-[10px] font-bold uppercase text-gray-600 mb-0.5">
            Patient Name
          </label>
          <input
            type="text"
            value={patientName}
            onChange={(e) => onPatientNameChange(e.target.value)}
            placeholder="Patient full name"
            className="w-full rounded border border-gray-300 bg-white px-2 py-1 text-xs focus:border-indigo-500 focus:outline-none"
          />
        </div>
      </div>

      {/* SECTION 1: NURSE SECTION */}
      <div className="space-y-2">
        <div className="flex items-center justify-between bg-indigo-900 text-white px-3 py-1 text-[11px] font-bold uppercase tracking-wider">
          <span>Section 1 — Nurse Assessment (Vitals & Allergy)</span>
        </div>
        {nurseSections.map(renderSectionBox)}
      </div>

      {/* SECTION 2: DOCTOR SECTION */}
      <div className="space-y-2 pt-1">
        <div className="flex flex-wrap items-center justify-between gap-2 bg-slate-800 text-white px-3 py-1 text-[11px] font-bold uppercase tracking-wider">
          <span>Section 2 — Doctor Assessment (Jr. & Sr. Shared)</span>
          <div className="flex items-center gap-2">
            {diffCount > 0 && (
              <span className="rounded-full bg-amber-400 text-gray-900 px-2 py-0.5 text-[10px] font-bold">
                {diffCount} Jr vs Sr {diffCount === 1 ? "change" : "changes"}
              </span>
            )}
            <label className="inline-flex items-center gap-1 text-[10px] font-medium normal-case cursor-pointer">
              <input
                type="checkbox"
                checked={showDiffs}
                onChange={(e) => setShowDiffs(e.target.checked)}
                className="accent-amber-400"
              />
              <span>Show Jr vs Sr diffs</span>
            </label>
          </div>
        </div>

        {historySec && notesSec ? (
          <div className="grid grid-cols-1 md:grid-cols-2 gap-2">
            {renderSectionBox(historySec)}
            {renderSectionBox(notesSec)}
          </div>
        ) : null}

        {otherDoctorSections.map(renderSectionBox)}
      </div>
    </div>
  );
}
