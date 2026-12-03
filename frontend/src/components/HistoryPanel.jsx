import { useState } from "react";
import ComingSoon from "./ComingSoon";

/**
 * Read-only view of what the hospital already knows about this patient:
 * earlier CareEcho visits on one tab, documents brought in from elsewhere on
 * the other.
 *
 * Everything below is fixed sample content. The real panel reads previous
 * notes through the context service, which does not exist yet — so both tabs
 * carry a Coming Soon tag and nothing here is wired to a patient. It is here
 * so the shape of the feature can be reviewed before it is built.
 */

const VISITS = [
  {
    id: "v1",
    kind: "Initial assessment",
    when: "15 Sep 2026, 11:05",
    summary: "Chronic stable angina. Systemic hypertension.",
    fields: [
      ["Present complaints", "Chest pain on exertion for 3 weeks."],
      ["Provisional diagnosis", "Chronic stable angina. Systemic hypertension."],
      ["Investigations ordered", "ECG, ECHO, Lipid profile"],
      ["Plan", "Review after 2 weeks. Low-salt diet. Walk 30 minutes daily."],
    ],
    medicines: [
      ["TAB. ECOSPRIN 75MG", "Aspirin-75mg", "2 Week(s)", "14", "-", "1", "-", "-", "After Food", "Oral"],
      ["TAB. ATORVA 40MG", "Atorvastatin-40mg", "2 Week(s)", "14", "-", "-", "-", "1", "After Food", "Oral"],
      ["TAB. METOLAR XR 25MG", "Metoprolol Succinate-25mg", "2 Week(s)", "14", "1", "-", "-", "-", "After Food", "Oral"],
      ["TAB. SORBITRATE 5MG", "Isosorbide Dinitrate-5mg", "2 Week(s)", "10", "-", "-", "-", "-", "SOS", "Sublingual"],
      ["TAB. PAN 40MG", "Pantoprazole-40mg", "2 Week(s)", "14", "1", "-", "-", "-", "Before Food", "Oral"],
    ],
  },
  {
    id: "v2",
    kind: "Re-assessment",
    when: "18 Sep 2026, 10:50",
    summary: "Improved: No · Start metoprolol 25 mg. Review after 1 week.",
    fields: [
      ["Improved since last visit", "No"],
      ["Present complaints", "Chest pain on climbing stairs continues. No rest pain."],
      ["Findings", "BP 150/94. No fever, no breathlessness at rest."],
      ["Plan", "Start metoprolol 25 mg. Review after 1 week."],
    ],
    medicines: [
      ["TAB. ECOSPRIN 75MG", "Aspirin-75mg", "1 Week(s)", "7", "-", "1", "-", "-", "After Food", "Oral"],
      ["TAB. METOLAR XR 25MG", "Metoprolol Succinate-25mg", "1 Week(s)", "7", "1", "-", "-", "-", "After Food", "Oral"],
      ["TAB. SORBITRATE 5MG", "Isosorbide Dinitrate-5mg", "1 Week(s)", "5", "-", "-", "-", "-", "SOS", "Sublingual"],
    ],
  },
  {
    id: "v3",
    kind: "Re-assessment",
    when: "21 Sep 2026, 11:20",
    summary: "Improved: Partially · Continue medicines. Reduce salt. Review after 1 week.",
    fields: [
      ["Improved since last visit", "Partially"],
      ["Present complaints", "Chest pain less frequent. Two episodes this week."],
      ["Findings", "BP 142/88. Tolerating metoprolol."],
      ["Plan", "Continue medicines. Reduce salt. Review after 1 week."],
    ],
    medicines: [
      ["TAB. ECOSPRIN 75MG", "Aspirin-75mg", "1 Week(s)", "7", "-", "1", "-", "-", "After Food", "Oral"],
      ["TAB. ATORVA 40MG", "Atorvastatin-40mg", "1 Week(s)", "7", "-", "-", "-", "1", "After Food", "Oral"],
      ["TAB. METOLAR XR 25MG", "Metoprolol Succinate-25mg", "1 Week(s)", "7", "1", "-", "-", "-", "After Food", "Oral"],
    ],
  },
  {
    id: "v4",
    kind: "Re-assessment",
    when: "24 Sep 2026, 10:35",
    summary: "Improved: Partially · Increase atorvastatin to 80 mg. Review after 1 week.",
    fields: [
      ["Improved since last visit", "Partially"],
      ["Findings", "BP 138/86. LDL 142 mg/dL on repeat lipid profile."],
      ["Investigations ordered", "Lipid profile"],
      ["Plan", "Increase atorvastatin to 80 mg. Review after 1 week."],
    ],
    medicines: [
      ["TAB. ECOSPRIN 75MG", "Aspirin-75mg", "1 Week(s)", "7", "-", "1", "-", "-", "After Food", "Oral"],
      ["TAB. ATORVA 80MG", "Atorvastatin-80mg", "1 Week(s)", "7", "-", "-", "-", "1", "After Food", "Oral"],
      ["TAB. METOLAR XR 25MG", "Metoprolol Succinate-25mg", "1 Week(s)", "7", "1", "-", "-", "-", "After Food", "Oral"],
    ],
  },
  {
    id: "v5",
    kind: "Last visit",
    when: "27 Sep 2026, 10:15",
    summary: "Improved: Partially · Continue medicines. Review after 2 days.",
    fields: [
      ["Improved since last visit", "Partially"],
      ["Present complaints", "One episode of chest pain on exertion. Relieved by rest."],
      ["Findings", "BP 134/84. No ankle swelling."],
      ["Plan", "Continue medicines. Review after 2 days."],
    ],
    medicines: [
      ["TAB. ECOSPRIN 75MG", "Aspirin-75mg", "2 Week(s)", "14", "-", "1", "-", "-", "After Food", "Oral"],
      ["TAB. ATORVA 80MG", "Atorvastatin-80mg", "2 Week(s)", "14", "-", "-", "-", "1", "After Food", "Oral"],
      ["TAB. METOLAR XR 25MG", "Metoprolol Succinate-25mg", "2 Week(s)", "14", "1", "-", "-", "-", "After Food", "Oral"],
      ["TAB. SORBITRATE 5MG", "Isosorbide Dinitrate-5mg", "2 Week(s)", "10", "-", "-", "-", "-", "SOS", "Sublingual"],
    ],
  },
];

const OUTSIDE_DOCS = [
  {
    id: "d1",
    title: "Lipid profile",
    source: "Sri Ramakrishna Hospital",
    when: "02 Sep 2026",
    note: "Photographed at intake · 1 page",
  },
  {
    id: "d2",
    title: "ECG report",
    source: "Kovai Medical Centre",
    when: "28 Aug 2026",
    note: "Photographed at intake · 2 pages",
  },
];

const MED_COLUMNS = ["Drugs", "Duration", "Nos", "Mor", "Aft", "Eve", "Ngt", "Intake", "Route"];

function VisitDetail({ visit }) {
  return (
    <>
      <h3 className="mb-3 text-sm font-bold text-[var(--text-heading)]">
        {visit.kind} · {visit.when}
      </h3>

      <dl className="mb-6">
        {visit.fields.map(([label, value]) => (
          <div key={label} className="flex gap-6 border-b border-gray-100 py-2.5">
            <dt className="w-44 shrink-0 text-xs font-semibold text-[var(--text-label)]">{label}</dt>
            <dd className="text-xs text-[var(--text-body)]">{value}</dd>
          </div>
        ))}
      </dl>

      <h4 className="mb-2 text-[11px] font-bold uppercase tracking-[var(--ls-overline)] text-[var(--text-label)]">
        Medicines
      </h4>
      {/* Nine narrow columns do not fit a laptop at this width — the table
          scrolls inside its own box rather than widening the whole panel. */}
      <div className="overflow-x-auto rounded-md border border-gray-200">
        <table className="w-full border-collapse text-left text-[11px]">
          <thead>
            <tr className="bg-gray-50">
              {MED_COLUMNS.map((c) => (
                <th key={c} className="whitespace-nowrap px-3 py-2 font-bold uppercase tracking-wide text-[var(--text-label)]">
                  {c}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {visit.medicines.map(([brand, generic, ...rest]) => (
              <tr key={brand} className="border-t border-gray-100 align-top">
                <td className="px-3 py-2">
                  <div className="font-bold text-[var(--text-heading)]">{brand}</div>
                  <div className="text-[var(--text-label)]">{generic}</div>
                </td>
                {rest.map((cell, i) => (
                  <td key={i} className="whitespace-nowrap px-3 py-2 text-[var(--text-body)]">
                    {cell}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  );
}

function OutsideDocs() {
  return (
    <div className="grid gap-3 sm:grid-cols-2">
      {OUTSIDE_DOCS.map((doc) => (
        <div key={doc.id} className="rounded-md border border-gray-200">
          {/* Stand-in for the photograph itself — the camera capture that
              feeds this panel is not built either. */}
          <div className="flex h-36 items-center justify-center rounded-t-md bg-gray-50 text-gray-300">
            <svg width="28" height="28" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
              <path d="M23 19a2 2 0 0 1-2 2H3a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h4l2-3h6l2 3h4a2 2 0 0 1 2 2z" />
              <circle cx="12" cy="13" r="4" />
            </svg>
          </div>
          <div className="p-3">
            <div className="text-xs font-bold text-[var(--text-heading)]">{doc.title}</div>
            <div className="text-[11px] text-[var(--text-body)]">{doc.source} · {doc.when}</div>
            <div className="mt-0.5 text-[11px] text-[var(--text-label)]">{doc.note}</div>
          </div>
        </div>
      ))}
    </div>
  );
}

/**
 * The card that floats over the blurred preview. The "coming soon" status lives
 * on the tab badges, so the card says it in words instead of repeating the tag.
 */
function PreviewNotice({ title, patientName, children }) {
  return (
    <div className="absolute inset-0 flex items-center justify-center bg-white/30 px-6">
      <div className="max-w-md rounded-xl border border-gray-200 bg-white p-6 text-center shadow-[0_8px_30px_rgba(0,0,0,0.12)]">
        <div className="mx-auto mb-3 flex h-10 w-10 items-center justify-center rounded-full bg-amber-100 text-amber-700">
          <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
            <circle cx="12" cy="12" r="9" />
            <path d="M12 7v5l3 2" />
          </svg>
        </div>

        <h3 className="mb-1.5 text-sm font-bold text-[var(--text-heading)]">{title}</h3>

        <p className="text-xs leading-relaxed text-[var(--text-body)]">{children}</p>

        {/* The blurred values behind the card are invented. Say so plainly and
            name the patient, so nobody reads them as that patient's record. */}
        <p className="mt-4 border-t border-gray-100 pt-3 text-[11px] font-semibold text-[var(--text-body)]">
          Sample content only. This is not this patient's record.
        </p>
      </div>
    </div>
  );
}

export default function HistoryPanel({ open, onClose, patientName }) {
  const [tab, setTab] = useState("visits");
  const [visitId, setVisitId] = useState(VISITS[0].id);

  if (!open) return null;

  const visit = VISITS.find((v) => v.id === visitId) ?? VISITS[0];

  const tabClass = (key) =>
    tab === key
      ? "flex items-center gap-2 rounded-t-md border border-b-0 border-gray-200 bg-[var(--primary)] px-3 py-2 text-xs font-bold text-white"
      : "flex items-center gap-2 rounded-t-md border border-b-0 border-gray-200 bg-white px-3 py-2 text-xs font-semibold text-[var(--text-label)] hover:text-[var(--text-heading)]";

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-6"
      onClick={onClose}
    >
      {/* Clicks inside must not reach the backdrop's close handler. */}
      <div
        onClick={(e) => e.stopPropagation()}
        className="flex max-h-[88vh] w-full max-w-5xl flex-col overflow-hidden rounded-lg bg-white shadow-xl"
      >
        <header className="flex items-start justify-between border-b border-gray-200 px-6 py-4">
          <div>
            <h2 className="text-base font-bold text-[var(--text-heading)]">History and documents</h2>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close history"
            className="rounded-md border border-gray-200 px-2 py-1 text-sm text-[var(--text-label)] hover:bg-gray-50"
          >
            ✕
          </button>
        </header>

        <div className="flex gap-1 border-b border-gray-200 px-6 pt-3">
          <button type="button" onClick={() => setTab("visits")} className={tabClass("visits")}>
            Previous Visits
          </button>
          <button type="button" onClick={() => setTab("outside")} className={tabClass("outside")}>
            Other hospitals
          </button>
        </div>

        {/* Locked preview: the real layout renders underneath, blurred and
            inert, with the notice floating over it. Showing the shape of the
            feature says more than an empty state, and the blur stops anyone
            reading the sample values as this patient's actual record. */}
        <div className="relative flex min-h-0 flex-1 overflow-hidden">
          <div
            aria-hidden="true"
            className="pointer-events-none flex min-h-0 flex-1 select-none overflow-hidden opacity-70 blur-[2.5px]"
          >
          {tab === "visits" ? (
            <>
              {/* Newest last, matching the order a doctor reads them in. */}
              <nav className="w-72 shrink-0 overflow-y-auto border-r border-gray-200 p-3">
                {VISITS.map((v) => (
                  <button
                    key={v.id}
                    type="button"
                    onClick={() => setVisitId(v.id)}
                    className={
                      v.id === visitId
                        ? "mb-2 w-full rounded-md border-2 border-[var(--primary)] bg-[var(--primary)]/5 p-2.5 text-left"
                        : "mb-2 w-full rounded-md border border-gray-200 p-2.5 text-left hover:bg-gray-50"
                    }
                  >
                    <div className="text-[10px] font-bold uppercase tracking-wide text-[var(--text-label)]">
                      {v.kind}
                    </div>
                    <div className="text-xs font-bold text-[var(--text-heading)]">{v.when}</div>
                    <div className="mt-0.5 text-[11px] leading-snug text-[var(--text-body)]">
                      {v.summary}
                    </div>
                  </button>
                ))}
              </nav>

              <div className="min-w-0 flex-1 overflow-y-auto p-5">
                <VisitDetail visit={visit} />
              </div>
            </>
          ) : (
            <div className="min-w-0 flex-1 overflow-y-auto p-5">
              <OutsideDocs />
            </div>
          )}
          </div>

          <PreviewNotice
            patientName={patientName}
            title={tab === "visits" ? "Past visits aren't available yet" : "Outside records aren't available yet"}
          >
            {tab === "visits"
              ? "This patient's earlier CareEcho visits will appear here in date order."
              : "Reports and prescriptions from other hospitals will appear here, including ones photographed at intake."}
          </PreviewNotice>
        </div>
      </div>
    </div>
  );
}
