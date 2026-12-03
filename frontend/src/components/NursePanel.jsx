/**
 * Shown on both the recording and review screens. Unapproved nurse data is
 * displayed but badged — a human can judge it, whereas the LLM never sees it
 * (note_router gates the prompt on nurse approval).
 *
 * Each reading is a large value with its name underneath and its unit beside
 * it, straight on the band, so the vitals the nurse carried forward are read at
 * a glance rather than hunted for in a line of text.
 */

function displayValue(value) {
  if (value == null || value === "") return "—";
  if (Array.isArray(value)) return value.join(" · ");

  if (typeof value === "object") {
    const answer = value.answer ?? "—";
    const extra = value.date || value.text;
    return extra ? `${answer} (${extra})` : answer;
  }

  return String(value);
}

// "Temp (°F)" -> name "Temp", unit "°F". A label without brackets has no unit.
function splitLabel(label) {
  const match = /^(.*?)\s*\((.*)\)$/.exec(label ?? "");
  return match ? { name: match[1], unit: match[2] } : { name: label, unit: "" };
}

// An allergy the patient has is the one reading a doctor must not miss.
const isAlert = (item) => item.value?.answer === "YES";

// What the tile prints. An allergy reads as the allergen itself ("Erythromycin"),
// not "YES (Erythromycin)" — the tile's name already says what it is — and a
// denied one reads "None".
function tileText(item) {
  const answer = item.value?.answer;
  if (answer === "YES") return item.value.text || "Yes";
  if (answer === "NO") return "None";
  return displayValue(item.value);
}

function Tile({ item }) {
  const { name, unit } = splitLabel(item.label);
  const text = tileText(item);
  const empty = text === "—";
  const alert = isAlert(item);

  // No box: the reading sits straight on the band, the name underneath it. An
  // allergy the patient has is the one reading a doctor must not miss, so it is
  // set in amber, and it wraps onto a second line rather than being cut off.
  return (
    <div
      className="min-w-0 px-1"
      title={`${name}: ${text}${unit && !empty ? ` ${unit}` : ""}`}
    >
      <div className="flex items-baseline gap-1">
        <span
          className={
            "min-w-0 font-bold " +
            (alert ? "line-clamp-2 break-words text-base leading-5 text-amber-700" : "truncate text-xl leading-7 ") +
            (empty ? "text-[var(--text-tertiary)]" : alert ? "" : "text-[var(--text-heading)]")
          }
        >
          {text}
        </span>
        {unit && !empty && (
          <span className="shrink-0 text-[11px] font-medium text-[var(--text-tertiary)]">{unit}</span>
        )}
      </div>
      <div
        className={
          "truncate text-[11px] font-bold uppercase leading-4 tracking-wide " +
          (alert ? "text-amber-700" : "text-[var(--text-label)]")
        }
      >
        {name}
      </div>
    </div>
  );
}


// Every reading the nurse owns, in form order, whether or not she recorded it.
// The server only sends the ones with a value, so the rest are filled in here
// from the template and show as a dash — the doctor sees what is missing, not a
// shorter row.
function nurseItems(template, data) {
  const recorded = new Map((data.items ?? []).map((item) => [item.key, item.value]));
  return template.sections
    .flatMap((section) => section.fields)
    .filter((field) => field.roles?.includes("NURSE"))
    .map((field) => ({ key: field.key, label: field.label, value: recorded.get(field.key) }));
}

export default function NursePanel({ data, template, flush = false }) {
  // `data` is null for the nurse herself (she is the one filling it in) and until
  // the lookup returns; it is present, with `captured: false`, once the server
  // has answered for a patient she has not seen yet.
  if (!data || !template) return null;

  // `flush` renders it as an edge-to-edge band (recording screen, directly
  // under the top bar); the default is a card inside a padded column.
  const shell = flush
    ? "border-b border-[var(--border-card)] bg-[var(--surface-nested)] px-6 py-2"
    : "mb-4 rounded-lg border border-[var(--border-card)] bg-[var(--surface-nested)] p-[var(--pad-card)]";

  return (
    <section className={shell}>
      <div className="flex items-stretch gap-3">
        <div className="flex w-[74px] shrink-0 flex-col justify-center">
          <span className="text-[11px] font-bold uppercase leading-4 tracking-wide text-[var(--primary)]">
            Nurse vitals
          </span>
          {data.captured && !data.approved && (
            <span className="mt-0.5 w-fit rounded bg-amber-100 px-1.5 text-[10px] font-semibold leading-4 text-amber-900">
              Unapproved
            </span>
          )}
        </div>

        {/* As many tiles per row as fit: the cardiology form has eight readings
            (seven vitals and allergy), the SOAP form seven. */}
        <dl
          className="grid min-w-0 flex-1 gap-x-3 gap-y-1"
          style={{ gridTemplateColumns: "repeat(auto-fit, minmax(84px, 1fr))" }}
        >
          {nurseItems(template, data).map((item) => (
            <Tile key={item.key} item={item} />
          ))}
        </dl>
      </div>
    </section>
  );
}
