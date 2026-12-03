import { BooleanField } from "./FieldRenderer";

/**
 * A run of yes/no questions in two equal boxes: not stated on the left, answered
 * (Yes, then No) on the right. Answering a question moves it across, so what is
 * still unanswered is always in one place instead of scattered among a grid of
 * radios. Inside each box the questions sit two to a row, so all nine fit
 * without scrolling.
 *
 * Fixed height: a box scrolls inside itself only in the worst case (several
 * answered rows each showing a "Since" field), so changing an answer never makes
 * the page taller or shorter.
 *
 * Handles `boolean` ("YES" | "NO" | null) and `boolean_with_date`
 * ({ answer, date }) fields; anything else in the section is not shown.
 */

const answerOf = (field, value) =>
  field.type === "boolean_with_date" ? value?.answer ?? null : value ?? null;

function Row({ field, value, onChange, updated }) {
  const withDate = field.type === "boolean_with_date";
  const answer = answerOf(field, value);
  const date = value?.date ?? "";

  const setAnswer = (a) => onChange(withDate ? { answer: a, date } : a);

  return (
    <div
      className={
        "flex min-h-9 min-w-0 flex-wrap items-center gap-x-2 gap-y-1 rounded-md px-2 py-1 " +
        (updated ? "border-l-4 border-[var(--primary)] bg-[var(--surface-soft)]" : "border-l-4 border-transparent")
      }
    >
      <span className="min-w-0 flex-1 truncate text-sm font-medium text-[var(--text-body)]" title={field.label}>
        {field.label}
      </span>

      <BooleanField compact label={field.label} value={answer} onChange={setAnswer} />

      {/* On its own line under the label: the cell is half a box wide, which has
          no room for a field beside the label and the Yes/No switch. */}
      {withDate && answer === "YES" && (
        <input
          type="text"
          aria-label={`${field.label} — ${field.date_label ?? "since"}`}
          placeholder={field.date_label ? `${field.date_label}: e.g. 5 years` : "e.g. 5 years"}
          value={date}
          onChange={(e) => onChange({ answer, date: e.target.value })}
          className="h-7 w-full basis-full rounded-md border border-[var(--border-input)] bg-[var(--surface-card)] px-2 text-xs placeholder:text-[var(--text-placeholder)] focus:border-[var(--primary)] focus:outline-none"
        />
      )}
    </div>
  );
}

export default function AnswerBoard({ fields, section, values = {}, onChange, updatedKeys = new Set() }) {
  const allFields = fields || section?.fields || [];
  const withAnswer = (answer) => (allFields || []).filter((f) => answerOf(f, values?.[f.key]) === answer);

  // Unanswered on the left; everything answered on the right, Yes ones first and
  // then No. The segmented control on each row says which it is, so the boxes
  // carry no headings.
  const boxes = [
    { key: "open", rows: withAnswer(null) },
    { key: "answered", rows: [...withAnswer("YES"), ...withAnswer("NO")] },
  ];

  return (
    <div className="grid grid-cols-2 gap-2.5">
      {boxes.map((box) => (
        <div
          key={box.key}
          className="grid h-[256px] grid-cols-2 content-start gap-x-1.5 gap-y-0.5 overflow-y-auto p-1.5"
        >
          {box.rows.map((field) => (
            <Row
              key={field.key}
              field={field}
              value={values?.[field.key]}
              onChange={(v) => onChange?.(field.key, v)}
              updated={Boolean(updatedKeys?.has?.(field.key))}
            />
          ))}
        </div>
      ))}
    </div>
  );
}
