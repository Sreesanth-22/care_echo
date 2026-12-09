import { useEffect, useState } from "react";
import { listSessions } from "../api/client";
import { Icon } from "../components/ui";
import { DEPARTMENTS, departmentForSession } from "../config";

/** Landing page: pick a department, then work in its own dashboard and forms. */
export default function DepartmentsPage({ onOpenDepartment }) {
  const [counts, setCounts] = useState(null);

  useEffect(() => {
    let cancelled = false;
    listSessions()
      .then((data) => {
        if (cancelled) return;
        const today = new Date().toDateString();
        const next = {};
        for (const d of DEPARTMENTS) next[d.id] = { today: 0, total: 0 };
        for (const s of data || []) {
          const c = next[departmentForSession(s).id];
          if (!c) continue;
          c.total += 1;
          if (s.created_at && new Date(s.created_at).toDateString() === today) c.today += 1;
        }
        setCounts(next);
      })
      .catch(() => !cancelled && setCounts({}));
    return () => {
      cancelled = true;
    };
  }, []);

  return (
    <div className="min-h-screen bg-[var(--canvas)] text-[var(--text-primary)]">
      <header className="sticky top-0 z-30 bg-[var(--brand-navy)] text-white shadow-md">
        <div className="mx-auto flex max-w-7xl items-center gap-3 px-4 py-3 sm:px-6">
          <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-white/15 text-[13px] font-extrabold">CE</div>
          <div>
            <h1 className="text-[15px] font-extrabold leading-tight">Care Echo</h1>
            <p className="text-[11.5px] text-white/75">KG Hospital, Coimbatore · OPD</p>
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-7xl space-y-5 px-4 py-8 sm:px-6">
        <div>
          <h2 className="text-[20px] font-extrabold text-[var(--text-heading)]">Choose a department</h2>
          <p className="mt-1 text-[13px] text-[var(--text-secondary)]">
            Each department has its own assessment forms and consultant.
          </p>
        </div>

        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {DEPARTMENTS.map((d) => {
            const c = counts?.[d.id];
            return (
              <button
                key={d.id}
                type="button"
                onClick={() => onOpenDepartment(d)}
                className="group flex flex-col rounded-xl border border-[var(--border-soft)] bg-white p-5 text-left shadow-sm transition hover:border-[var(--primary)] hover:shadow-md focus:outline-none focus-visible:ring-2 focus-visible:ring-[var(--primary)]/40"
              >
                <div className="flex items-start justify-between gap-3">
                  <span className="flex h-11 w-11 items-center justify-center rounded-lg bg-[var(--surface-soft)] text-[15px] font-extrabold text-[var(--primary)]">
                    {d.short || d.name.slice(0, 3)}
                  </span>
                  <Icon.Chevron size={16} className="-rotate-90 text-[var(--text-tertiary)] group-hover:text-[var(--primary)]" />
                </div>
                <h3 className="mt-3 text-[17px] font-extrabold text-[var(--text-heading)]">{d.name}</h3>
                <p className="mt-0.5 text-[12.5px] text-[var(--text-secondary)]">{d.blurb}</p>
                <div className="mt-4 flex flex-wrap items-center gap-x-4 gap-y-1 border-t border-[var(--border-soft)] pt-3 text-[12px] text-[var(--text-secondary)]">
                  <span className="inline-flex items-center gap-1.5">
                    <Icon.User size={13} /> <span className="font-semibold text-[var(--text-heading)]">{d.consultant}</span>
                  </span>
                  <span className="inline-flex items-center gap-1.5">
                    <Icon.Clock size={13} />
                    {c ? `${c.today} today · ${c.total} total` : "–"}
                  </span>
                </div>
              </button>
            );
          })}
        </div>
      </main>
    </div>
  );
}
