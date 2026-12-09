/**
 * "Needs review" items: everything the AI was unsure about that a clinician
 * has to confirm before the note can be signed.
 *
 * The server clears a field's ambiguity on its next draft cycle once the field
 * is locked (edited or confirmed), so the client treats a locked field as
 * resolved straight away instead of waiting for that cycle.
 *
 *   field ambiguity      resolved when the field is locked
 *   medications (AI)     the model's own note on the list; resolved when the
 *                        list is locked (any edit, or "Confirm list")
 *   medication row       an uncertain formulary match; resolved when the row
 *                        is matched to the formulary or kept as typed
 *   unclear term         a phrase the term matcher could not place (amber chip);
 *                        resolved when a term is picked or it is kept as said
 *   different versions   two recordings gave different values for a field;
 *                        resolved when a clinician picks one (or edits the field)
 */

/** Open conflicts: {key: conflict}, without bookkeeping keys. */
export function openConflicts(conflicts) {
  const out = {};
  for (const [k, c] of Object.entries(conflicts || {})) {
    if (!k.startsWith("_") && c && c.status === "open") out[k] = c;
  }
  return out;
}

export function medRowResolved(row) {
  if (!row || typeof row !== "object") return false;
  return Boolean(row.formulary_matched || row.formulary_verified || row.confirmed);
}

export function computeReviewItems({ template, values = {}, ambiguities = {}, lockedFields = [], termChips = {}, conflicts = {} }) {
  const locked = new Set(lockedFields || []);
  const items = [];
  if (!template) return items;

  // Template order, so "next item" walks down the form.
  const asYesNo = (v) => (v === true || v === "YES" ? "YES" : v === false || v === "NO" ? "NO" : null);
  const visible = (f) => !f.show_when || asYesNo(values[f.show_when.field]) === f.show_when.equals;
  const fields = (template.sections || []).flatMap((s) => (s.fields || []).filter(visible));

  // Different recordings disagree: a clinician picks. The server refuses to sign until then.
  const open = openConflicts(conflicts);
  const allFields = (template.sections || []).flatMap((s) => s.fields || []);
  for (const f of allFields) {
    for (const [ckey, c] of Object.entries(open)) {
      if ((c.field || ckey) !== f.key) continue;
      const n = (c.candidates || []).length;
      items.push({
        id: `conflict:${ckey}`,
        fieldKey: f.key,
        kind: "conflict",
        conflictKey: ckey,
        label: f.label,
        message: c.row
          ? `${c.row}: ${n} different versions from the recordings. Pick one.`
          : `${n} different values from the recordings. Pick one.`,
      });
    }
  }

  for (const f of fields) {
    const amb = ambiguities?.[f.key];
    if (!amb) continue;

    if (f.key === "medications") {
      if (amb.origin === "ai" && amb.message && !locked.has("medications")) {
        items.push({ id: "medications", fieldKey: "medications", kind: "medications", message: amb.message });
      }
      const rows = amb.rows || {};
      const meds = Array.isArray(values.medications) ? values.medications : [];
      Object.keys(rows)
        .sort((a, b) => Number(a) - Number(b))
        .forEach((idx) => {
          const row = meds[Number(idx)];
          if (row === undefined || medRowResolved(row)) return;
          items.push({
            id: `medications:${idx}`,
            fieldKey: "medications",
            kind: "med_row",
            rowIndex: Number(idx),
            message: rows[idx]?.message || "Uncertain formulary match",
          });
        });
      continue;
    }

    if (!locked.has(f.key) && amb.message) {
      items.push({ id: f.key, fieldKey: f.key, kind: "field", label: f.label, message: amb.message });
    }
  }

  // Unclear terms. The server also refuses to sign while any are open.
  for (const f of fields) {
    const seen = new Set();
    for (const chip of termChips?.[f.key] || []) {
      if (chip.status !== "ambiguous" || seen.has(chip.key)) continue;
      seen.add(chip.key);
      items.push({
        id: `term:${f.key}:${chip.key}`,
        fieldKey: f.key,
        kind: "term",
        label: f.label,
        message: `Unclear term “${chip.span}”: pick the closest match or keep as said`,
      });
    }
  }
  return items;
}

/** Bring a field into view and draw the eye to it. */
export function focusReviewItem(item) {
  if (!item) return;
  const id = item.kind === "med_row" ? `med-row-${item.rowIndex}` : `field-${item.fieldKey}`;
  const el = document.getElementById(id) || document.getElementById(`field-${item.fieldKey}`);
  if (!el) return;
  el.scrollIntoView({ behavior: "smooth", block: "center" });
  el.classList.remove("field-flash");
  // Restart the animation even if this same field was flashed a moment ago.
  void el.offsetWidth;
  el.classList.add("field-flash");
  const input = el.querySelector("input:not([type=checkbox]):not([type=radio]), textarea");
  if (input) setTimeout(() => input.focus({ preventScroll: true }), 350);
}
