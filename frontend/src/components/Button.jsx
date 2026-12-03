/**
 * The one button every screen uses, so a primary action looks the same on the
 * review page, the PIN dialog and the approved dialog.
 *
 *   primary    the screen's main action (Approve, Sign & approve, Go back)
 *   success    the green "Generate Note" action on the recording screen
 *   secondary  header tools on a tinted bar (Clinical history, Transcript)
 *   outline    a quiet action inside a card (Add medication)
 *   dashed     an action that has a place in the UI but is not built yet
 *   quiet      a text-only action that sits beside another (Continue current medications)
 *
 * `icon` sits before the label. Pass a "Coming soon" pill as a child when the
 * button is disabled for that reason.
 */

const BASE =
  "inline-flex items-center justify-center gap-1.5 whitespace-nowrap rounded-lg font-bold transition-colors " +
  "focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--focus-ring)] " +
  "disabled:cursor-not-allowed";

const VARIANTS = {
  primary:
    "border border-transparent bg-[var(--action-primary-bg)] text-[var(--action-primary-fg)] hover:bg-[var(--primary-dark)] " +
    "disabled:bg-gray-300 disabled:text-gray-500 disabled:hover:bg-gray-300",
  success:
    "border border-transparent bg-[var(--success)] text-[var(--text-on-brand)] hover:bg-[var(--brand-green-deep)] " +
    "disabled:bg-gray-200 disabled:text-gray-400 disabled:hover:bg-gray-200",
  secondary:
    "border border-[var(--action-secondary-border)] bg-[var(--action-secondary-bg)] text-[var(--action-secondary-fg)] hover:bg-white " +
    "disabled:text-[var(--text-label)] disabled:hover:bg-[var(--action-secondary-bg)]",
  outline:
    "border border-[var(--border-input)] bg-white text-[var(--primary)] hover:border-[var(--primary)] hover:bg-[var(--surface-soft)]",
  dashed:
    "border border-dashed border-[#b4c7d3] bg-transparent font-semibold text-[var(--text-label)]",
  quiet:
    "border border-transparent bg-transparent font-semibold text-[var(--text-label)] " +
    "hover:text-[var(--text-heading)] disabled:hover:text-[var(--text-label)]",
};

const SIZES = {
  sm: "h-[34px] px-3 text-[13px]",
  md: "h-10 px-5 text-sm",
  lg: "h-[42px] px-[22px] text-[15px]",
};

export default function Button({
  variant = "primary",
  size = variant === "primary" ? "lg" : "sm",
  icon,
  type = "button",
  className = "",
  children,
  ...rest
}) {
  return (
    <button
      type={type}
      className={`${BASE} ${VARIANTS[variant]} ${SIZES[size]} ${icon ? "pl-2.5" : ""} ${className}`}
      {...rest}
    >
      {icon}
      {children}
    </button>
  );
}

/** Icons the shared buttons use. Kept here so a screen imports one place. */
export function PlusIcon() {
  return (
    <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M5 12h14" />
      <path d="M12 5v14" />
    </svg>
  );
}

export function HistoryIcon() {
  return (
    <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="var(--text-tertiary)" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8" />
      <path d="M3 3v5h5" />
      <path d="M12 7v5l4 2" />
    </svg>
  );
}

export function TranscriptIcon() {
  return (
    <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" />
      <path d="M14 2v6h6M8 13h8M8 17h5" />
    </svg>
  );
}
