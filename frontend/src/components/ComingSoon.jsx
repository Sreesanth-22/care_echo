/**
 * Marks a control that has a home in the UI but no behaviour yet. Lets a demo
 * audience see where a feature will land without clicking into a dead end.
 *
 * Sentence case at 10.5px: the old 8.5px all-caps tag was unreadable on a
 * dimmed button. Full-contrast amber, so it survives a disabled parent.
 */
export default function ComingSoon() {
  return (
    <span className="inline-flex shrink-0 items-center rounded-full border border-[var(--warning-border)] bg-[var(--warning-surface)] px-2 py-[3px] text-[10.5px] font-bold leading-none tracking-[0.2px] text-[var(--warning-dark)]">
      Coming soon
    </span>
  );
}
