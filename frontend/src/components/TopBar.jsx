/**
 * Session context as the app bar: who is being seen, by whom, against which
 * template. Everything here comes from the EMR launch URL (App.jsx parses
 * uhid/name/username/role/dept/template off the query string), so it is
 * read-only — a session's template_id is fixed at creation.
 *
 * Navy, at --app-bar-height: the PISTHA chrome treatment, so the bar and the
 * page below it are unmistakably different surfaces.
 */

// "SENIOR_DOCTOR" -> "Senior Doctor"
function prettyRole(role) {
  return (role ?? "")
    .split("_")
    .filter(Boolean)
    .map((w) => w[0].toUpperCase() + w.slice(1).toLowerCase())
    .join(" ");
}

function TemplateIcon() {
  return (
    <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" className="shrink-0">
      <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" />
      <path d="M14 2v6h6M8 13h8M8 17h5" />
    </svg>
  );
}

function Divider() {
  return <span className="h-7 w-px shrink-0 bg-white/15" />;
}

export default function TopBar({ session, patientName, templateName }) {
  if (!session) return null;

  return (
    <header
      className="flex items-center gap-4 px-6"
      style={{
        height: "var(--app-bar-height)",
        background: "var(--bg-app-bar)",
        color: "var(--text-on-brand)",
      }}
    >
      <h1 className="flex items-baseline gap-2 tracking-tight">
        <span className="text-lg font-bold">Pistha.ai</span>
        <span className="text-sm font-semibold text-white/70">CareEcho</span>
      </h1>

      <Divider />

      <div className="flex min-w-0 flex-col justify-center">
        {patientName ? (
          <>
            <span className="truncate text-base font-bold leading-tight">{patientName}</span>
            <span className="font-mono text-xs leading-tight text-white/60">{session.uhid ?? "—"}</span>
          </>
        ) : (
          <span className="font-mono text-base font-bold">{session.uhid ?? "—"}</span>
        )}
      </div>

      {/* Hidden until the template resolves, rather than flashing the id. */}
      {templateName && (
        <>
          <Divider />
          <span className="flex min-w-0 items-center gap-1.5 text-xs font-semibold text-white/75">
            <TemplateIcon />
            <span className="truncate">{templateName}</span>
          </span>
        </>
      )}

      <span className="ml-auto flex items-center gap-4">
        <Divider />
        <span className="flex flex-col items-end">
          <span className="truncate text-base font-bold leading-tight">{session.username ?? "—"}</span>
          <span className="text-xs font-medium leading-tight text-white/60">
            {[prettyRole(session.role), session.department].filter(Boolean).join(" · ") || "—"}
          </span>
        </span>
      </span>
    </header>
  );
}
