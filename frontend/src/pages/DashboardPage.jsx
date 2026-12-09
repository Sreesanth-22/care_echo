import { useState, useEffect, useMemo } from "react";
import { listSessions, getNoteStatus, notePdfUrl } from "../api/client";
import { Icon } from "../components/ui";
import { DEPARTMENTS, departmentForSession, isReassessmentTemplate } from "../config";

const STATUS = {
  signed: {
    label: "Signed",
    color: "var(--success)",
    surface: "var(--success-surface)",
    border: "var(--success-border)",
    Icon: Icon.CheckCircle,
  },
  draft: {
    label: "Draft in progress",
    color: "var(--primary)",
    surface: "var(--surface-soft)",
    border: "var(--border-default)",
    Icon: Icon.Edit,
  },
  new: {
    label: "Not started",
    color: "var(--text-secondary)",
    surface: "var(--canvas)",
    border: "var(--border-soft)",
    Icon: Icon.Clock,
  },
};

// "Initial assessment" / "Reassessment" for every department's templates.
const TEMPLATE_LABEL = Object.fromEntries(
  DEPARTMENTS.flatMap((d) => [
    [d.templates.initial, "Initial assessment"],
    [d.templates.reassessment, "Reassessment"],
  ])
);

const templateLabel = (id) => TEMPLATE_LABEL[id] || (isReassessmentTemplate(id) ? "Reassessment" : id);

function statusKey(st) {
  if (st?.approved) return "signed";
  if (st?.exists) return "draft";
  return "new";
}

function StatusPill({ kind }) {
  const s = STATUS[kind];
  return (
    <span
      className="inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-[12px] font-bold"
      style={{ color: s.color, background: s.surface, borderColor: s.border }}
    >
      <s.Icon size={13} />
      {s.label}
    </span>
  );
}

function FilterChip({ active, onClick, children, count }) {
  return (
    <button
      type="button"
      onClick={onClick}
      aria-pressed={active}
      className={`inline-flex items-center gap-1.5 rounded-full border px-3 py-1.5 text-[12.5px] font-bold transition-colors ${
        active
          ? "border-[var(--primary)] bg-[var(--primary)] text-white"
          : "border-[var(--border-default)] bg-white text-[var(--text-secondary)] hover:border-[var(--primary)] hover:text-[var(--primary)]"
      }`}
    >
      {children}
      {count !== undefined && (
        <span className={`rounded-full px-1.5 text-[11px] ${active ? "bg-white/25" : "bg-[var(--canvas)]"}`}>{count}</span>
      )}
    </button>
  );
}

export default function DashboardPage({ department = DEPARTMENTS[0], onAddPatient, onOpenSession, onBackToDepartments }) {
  const [sessions, setSessions] = useState([]);
  const [statuses, setStatuses] = useState({});
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState("all");
  const [templateFilter, setTemplateFilter] = useState("all");

  const loadData = async () => {
    setLoading(true);
    setError(null);
    try {
      // Only this department's consultations.
      const data = (await listSessions() || []).filter((s) => departmentForSession(s).id === department.id);
      setSessions(data);

      // Each consultation asks for its own note, so yesterday's rows don't
      // show today's status.
      const statusMap = {};
      await Promise.all(
        data.map(async (s) => {
          try {
            statusMap[s.id] = await getNoteStatus(s.uhid, s.template_id, s.id);
          } catch {
            statusMap[s.id] = { exists: false, approved: false, nurse_done: false };
          }
        })
      );
      setStatuses(statusMap);
    } catch (e) {
      setError(e.message || "Failed to load consultations");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadData();
  }, []);

  const rows = useMemo(
    () =>
      [...sessions]
        .sort((a, b) => new Date(b.created_at || 0) - new Date(a.created_at || 0))
        .map((s) => {
          const st = statuses[s.id] || {};
          return { session: s, st, kind: statusKey(st) };
        }),
    [sessions, statuses]
  );

  const counts = useMemo(() => {
    const c = { all: rows.length, new: 0, draft: 0, signed: 0 };
    rows.forEach((r) => (c[r.kind] += 1));
    return c;
  }, [rows]);

  const filtered = rows.filter(({ session: s, kind }) => {
    if (statusFilter !== "all" && kind !== statusFilter) return false;
    if (templateFilter !== "all" && s.template_id !== templateFilter) return false;
    const q = search.trim().toLowerCase();
    if (!q) return true;
    return (
      (s.uhid || "").toLowerCase().includes(q) ||
      (s.patient_name || "").toLowerCase().includes(q) ||
      (s.department || "").toLowerCase().includes(q) ||
      (s.username || "").toLowerCase().includes(q)
    );
  });

  const today = new Date().toDateString();
  const seenToday = rows.filter((r) => r.session.created_at && new Date(r.session.created_at).toDateString() === today).length;
  const filtersActive = statusFilter !== "all" || templateFilter !== "all" || search.trim();

  const kpis = [
    { key: "all", label: "All consultations", value: counts.all, sub: `${seenToday} today`, color: "var(--text-heading)" },
    { key: "new", label: "Not started", value: counts.new, sub: "No note yet", color: STATUS.new.color },
    { key: "draft", label: "Drafts to finish", value: counts.draft, sub: "Awaiting sign-off", color: STATUS.draft.color },
    { key: "signed", label: "Signed notes", value: counts.signed, sub: "PDF ready", color: STATUS.signed.color },
  ];

  return (
    <div className="min-h-screen bg-[var(--canvas)] text-[var(--text-primary)]">
      <header className="sticky top-0 z-30 bg-[var(--brand-navy)] text-white shadow-md">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-3 px-4 py-3 sm:px-6">
          <div className="flex items-center gap-3">
            <button
              type="button"
              onClick={onBackToDepartments}
              aria-label="Back to departments"
              title="All departments"
              className="flex h-9 w-9 items-center justify-center rounded-lg bg-white/15 hover:bg-white/25"
            >
              <Icon.ArrowLeft size={16} />
            </button>
            <div>
              <h1 className="text-[15px] font-extrabold leading-tight">{department.name} OPD</h1>
              <p className="text-[11.5px] text-white/75">
                Care Echo · KG Hospital, Coimbatore · Consultant: {department.consultant}
              </p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() => onAddPatient(department.templates.initial)}
              className="inline-flex h-9 items-center gap-1.5 rounded-lg bg-white px-3.5 text-[13px] font-bold text-[var(--brand-navy)] hover:bg-[var(--surface-soft)]"
            >
              <Icon.Plus size={15} /> New initial assessment
            </button>
            <button
              type="button"
              onClick={() => onAddPatient(department.templates.reassessment)}
              className="inline-flex h-9 items-center gap-1.5 rounded-lg border border-white/40 px-3.5 text-[13px] font-bold text-white hover:bg-white/10"
            >
              <Icon.Plus size={15} /> New reassessment
            </button>
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-7xl space-y-5 px-4 py-6 sm:px-6">
        {/* KPI cards double as status filters */}
        <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
          {kpis.map((k) => {
            const active = statusFilter === k.key;
            return (
              <button
                key={k.key}
                type="button"
                onClick={() => setStatusFilter(active && k.key !== "all" ? "all" : k.key)}
                aria-pressed={active}
                className={`rounded-xl border bg-white p-4 text-left shadow-sm transition ${
                  active ? "border-[var(--primary)] ring-2 ring-[var(--primary)]/20" : "border-[var(--border-soft)] hover:border-[var(--border-default)]"
                }`}
              >
                <div className="text-[11px] font-bold uppercase tracking-wide text-[var(--text-secondary)]">{k.label}</div>
                <div className="mt-1 text-[28px] font-extrabold leading-none" style={{ color: k.color }}>
                  {loading ? "–" : k.value}
                </div>
                <div className="mt-1 text-[11.5px] text-[var(--text-tertiary)]">{k.sub}</div>
              </button>
            );
          })}
        </div>

        <div className="overflow-hidden rounded-xl border border-[var(--border-soft)] bg-white shadow-sm">
          {/* Toolbar */}
          <div className="space-y-3 border-b border-[var(--border-soft)] px-4 py-3 sm:px-5">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <h2 className="text-[15px] font-extrabold text-[var(--text-heading)]">Patient consultations</h2>
              <div className="flex flex-1 items-center justify-end gap-2">
                <div className="relative w-full max-w-sm">
                  <Icon.Search size={15} className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-[var(--text-tertiary)]" />
                  <input
                    type="search"
                    placeholder="Search UHID, name or doctor"
                    value={search}
                    onChange={(e) => setSearch(e.target.value)}
                    className="h-9 w-full rounded-lg border border-[var(--border-input)] bg-white pl-9 pr-3 text-[13px] focus:border-[var(--primary)] focus:outline-none focus:shadow-[0_0_0_3px_rgba(37,108,146,0.15)]"
                  />
                </div>
                <button
                  type="button"
                  onClick={loadData}
                  disabled={loading}
                  title="Refresh"
                  aria-label="Refresh list"
                  className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg border border-[var(--border-input)] text-[var(--text-secondary)] hover:bg-[var(--surface-soft)] disabled:opacity-50"
                >
                  {loading ? <Icon.Spinner size={15} /> : <Icon.Refresh size={15} />}
                </button>
              </div>
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <span className="text-[11px] font-bold uppercase tracking-wide text-[var(--text-tertiary)]">Status</span>
              <FilterChip active={statusFilter === "all"} onClick={() => setStatusFilter("all")} count={counts.all}>
                All
              </FilterChip>
              {["new", "draft", "signed"].map((k) => {
                const S = STATUS[k];
                return (
                  <FilterChip key={k} active={statusFilter === k} onClick={() => setStatusFilter(k)} count={counts[k]}>
                    <S.Icon size={13} /> {S.label}
                  </FilterChip>
                );
              })}
              <span className="ml-2 text-[11px] font-bold uppercase tracking-wide text-[var(--text-tertiary)]">Type</span>
              <FilterChip active={templateFilter === "all"} onClick={() => setTemplateFilter("all")}>
                All
              </FilterChip>
              {[department.templates.initial, department.templates.reassessment].map((id) => (
                <FilterChip key={id} active={templateFilter === id} onClick={() => setTemplateFilter(id)}>
                  {templateLabel(id)}
                </FilterChip>
              ))}
              {filtersActive && (
                <button
                  type="button"
                  onClick={() => {
                    setStatusFilter("all");
                    setTemplateFilter("all");
                    setSearch("");
                  }}
                  className="ml-1 text-[12px] font-bold text-[var(--primary)] underline hover:no-underline"
                >
                  Clear filters
                </button>
              )}
            </div>
          </div>

          {error && (
            <div role="alert" className="flex items-center gap-2 border-b border-[var(--danger-border)] bg-[var(--danger-surface)] px-5 py-2.5 text-[13px] font-semibold text-[var(--danger)]">
              <Icon.Alert size={15} /> {error}
            </div>
          )}

          {loading ? (
            <div className="flex h-48 items-center justify-center gap-2 text-[13px] text-[var(--text-tertiary)]">
              <Icon.Spinner size={16} /> Loading consultations…
            </div>
          ) : filtered.length === 0 ? (
            <div className="flex h-60 flex-col items-center justify-center gap-2 p-6 text-center">
              <span className="flex h-11 w-11 items-center justify-center rounded-full bg-[var(--canvas)] text-[var(--text-tertiary)]">
                <Icon.Search size={20} />
              </span>
              <p className="text-[14px] font-bold text-[var(--text-heading)]">
                {rows.length === 0 ? "No consultations yet" : "No consultations match"}
              </p>
              <p className="text-[12.5px] text-[var(--text-secondary)]">
                {rows.length === 0
                  ? "Start one with “New initial assessment” above."
                  : "Try a different search or clear the filters."}
              </p>
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full min-w-[680px] text-left">
                <thead className="bg-[var(--surface-soft)] text-[10.5px] font-bold uppercase tracking-wide text-[var(--text-secondary)]">
                  <tr>
                    <th className="px-5 py-2.5">Patient</th>
                    <th className="px-4 py-2.5">Type</th>
                    <th className="px-4 py-2.5">Date</th>
                    <th className="px-4 py-2.5">Status</th>
                    <th className="px-5 py-2.5 text-right">
                      <span className="sr-only">Actions</span>
                    </th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[var(--border-soft)]">
                  {filtered.map(({ session, st, kind }) => {
                    const pdfLink = notePdfUrl(session.uhid, session.template_id, session.patient_name, { sessionId: session.id });
                    const created = session.created_at ? new Date(session.created_at) : null;
                    const isToday = created && created.toDateString() === today;

                    return (
                      <tr
                        key={session.id}
                        onClick={(e) => {
                          // Let links and buttons work without opening the record.
                          if (e.target.closest("a,button")) return;
                          onOpenSession(session);
                        }}
                        className="cursor-pointer transition-colors hover:bg-[var(--surface-soft)]"
                      >
                        <td className="px-5 py-3">
                          <div className="text-[14px] font-bold text-[var(--text-heading)]">{session.patient_name || "Unnamed patient"}</div>
                          <div className="font-mono text-[12px] font-semibold text-[var(--text-secondary)]">{session.uhid}</div>
                        </td>
                        <td className="px-4 py-3">
                          <div className="text-[13px] font-semibold text-[var(--text-heading)]">
                            {templateLabel(session.template_id)}
                          </div>
                          <div className="text-[11.5px] text-[var(--text-tertiary)]">{session.department || department.name}</div>
                        </td>
                        <td className="whitespace-nowrap px-4 py-3 text-[12.5px] text-[var(--text-secondary)]">
                          {created ? (
                            <>
                              <div className="font-semibold text-[var(--text-heading)]">
                                {isToday ? "Today" : created.toLocaleDateString([], { day: "numeric", month: "short" })}
                              </div>
                              <div>{created.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}</div>
                            </>
                          ) : (
                            "—"
                          )}
                        </td>
                        <td className="px-4 py-3">
                          <StatusPill kind={kind} />
                          {st.nurse_done && (
                            <div className="mt-1 inline-flex items-center gap-1 text-[11.5px] font-semibold" style={{ color: "var(--role-nurse)" }}>
                              <Icon.Check size={11} /> Nurse vitals done
                            </div>
                          )}
                        </td>
                        <td className="whitespace-nowrap px-5 py-3 text-right">
                          <div className="flex items-center justify-end gap-2">
                            {st.exists && (
                              <a
                                href={pdfLink}
                                target="_blank"
                                rel="noreferrer"
                                title={kind === "signed" ? "Open the signed PDF" : "Preview the draft as PDF"}
                                className="inline-flex h-8 items-center gap-1 rounded-lg border border-[var(--border-default)] bg-white px-2.5 text-[12.5px] font-bold text-[var(--danger)] hover:bg-[var(--surface-soft)]"
                              >
                                <Icon.Pdf size={14} /> PDF
                              </a>
                            )}
                            <button
                              type="button"
                              onClick={() => onOpenSession(session)}
                              className="inline-flex h-8 items-center rounded-lg bg-[var(--primary)] px-3 text-[12.5px] font-bold text-white hover:bg-[var(--primary-dark)]"
                            >
                              {kind === "signed" ? "View" : kind === "draft" ? "Continue" : "Start"}
                            </button>
                          </div>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </div>
      </main>
    </div>
  );
}
