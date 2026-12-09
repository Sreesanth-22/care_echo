import { useEffect, useState } from "react";
import { listTakes, takeAudioUrl } from "../api/client";

const SOURCE_LABEL = { live: "Live", batch: "Re-transcribed", edited: "Edited", legacy: "Earlier" };
const STATUS_LABEL = { recording: "Not stopped", finished: "Finished", no_speech: "No speech" };

function clock(iso) {
  if (!iso) return "";
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? "" : d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

function length(sec) {
  if (!sec && sec !== 0) return "";
  const m = Math.floor(sec / 60);
  const s = Math.round(sec % 60);
  return m ? `${m} min ${s} s` : `${s} s`;
}

/** One take: its versions (pick one to read) and its audio files. */
function Take({ take, defaultOpen }) {
  const [open, setOpen] = useState(defaultOpen);
  const versions = take.versions || [];
  const [vIdx, setVIdx] = useState(versions.length - 1);
  useEffect(() => setVIdx(versions.length - 1), [versions.length]);
  const version = versions[vIdx];
  const lines = Array.isArray(version?.lines) ? version.lines : [];

  return (
    <li className="rounded-lg border border-[var(--border-soft)] bg-white">
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        className="flex w-full items-center justify-between gap-2 px-3 py-2 text-left"
        aria-expanded={open}
      >
        <span className="text-[12.5px] font-bold text-[var(--text-heading)]">
          Take {take.take_no}
          <span className="ml-1.5 font-semibold text-[var(--text-secondary)]">
            {[clock(take.started_at), length(take.duration_s), STATUS_LABEL[take.status] || take.status]
              .filter(Boolean)
              .join(" · ")}
          </span>
        </span>
        <span className="text-[11px] text-[var(--text-tertiary)]">{open ? "Hide" : "Show"}</span>
      </button>
      {open && (
        <div className="border-t border-[var(--border-soft)] px-3 py-2">
          {versions.length > 0 ? (
            <>
              <div className="mb-2 flex flex-wrap gap-1" role="tablist" aria-label="Transcript version">
                {versions.map((v, i) => (
                  <button
                    key={v.version_no}
                    type="button"
                    role="tab"
                    aria-selected={i === vIdx}
                    onClick={() => setVIdx(i)}
                    className={`rounded-full px-2 py-0.5 text-[11px] font-bold ${
                      i === vIdx
                        ? "bg-[var(--primary)] text-white"
                        : "border border-[var(--border-default)] bg-white text-[var(--text-secondary)]"
                    }`}
                  >
                    {SOURCE_LABEL[v.source] || v.source} {v.version_no}
                  </button>
                ))}
              </div>
              <div className="max-h-40 space-y-1 overflow-y-auto text-[12.5px] leading-relaxed text-[var(--text-primary)]">
                {lines.length === 0 ? (
                  <p className="text-[var(--text-tertiary)]">No words in this version.</p>
                ) : (
                  lines.map((l, i) => <p key={i}>{(l?.original || l?.translated || "").trim()}</p>)
                )}
              </div>
            </>
          ) : (
            <p className="text-[12px] text-[var(--text-tertiary)]">No transcript saved for this take yet.</p>
          )}
          {(take.audio || []).length > 0 && (
            <div className="mt-2 space-y-1">
              {take.audio.map((a) =>
                a.playable ? (
                  <div key={a.n} className="flex items-center gap-2">
                    <span className="w-16 shrink-0 text-[10.5px] font-bold text-[var(--text-secondary)]">
                      {a.kind === "full" ? "Full" : a.kind === "legacy" ? "Audio" : `Part ${a.n + 1}`}
                    </span>
                    <audio controls preload="none" src={takeAudioUrl(take.id, a.n)} className="h-7 w-full" />
                  </div>
                ) : (
                  <p key={a.n} className="text-[10.5px] text-[var(--text-tertiary)]">
                    Part {a.n + 1}: saved as raw audio (not playable here)
                  </p>
                )
              )}
            </div>
          )}
        </div>
      )}
    </li>
  );
}

/**
 * Every recording (take) of this role in this consultation, newest open, older
 * ones collapsed but never hidden. Each keeps all its transcript versions.
 */
export default function TakesList({ sessionId, role, refreshKey }) {
  const [takes, setTakes] = useState([]);
  const [expanded, setExpanded] = useState(false);

  useEffect(() => {
    if (!sessionId) return;
    let cancelled = false;
    listTakes(sessionId, role)
      .then((res) => !cancelled && setTakes(res.takes || []))
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [sessionId, role, refreshKey]);

  if (!takes.length) return null;
  return (
    <div className="border-t border-[var(--border-soft)] bg-[var(--surface-soft)] px-3 py-2">
      <button
        type="button"
        onClick={() => setExpanded((e) => !e)}
        className="flex w-full items-center justify-between text-[11px] font-bold uppercase tracking-wide text-[var(--text-secondary)]"
        aria-expanded={expanded}
      >
        <span>
          Recordings <span className="font-semibold normal-case tracking-normal text-[var(--text-tertiary)]">{takes.length}</span>
        </span>
        <span className="normal-case tracking-normal text-[var(--text-tertiary)]">{expanded ? "Hide" : "Show"}</span>
      </button>
      {expanded && (
        <ul className="mt-2 max-h-72 space-y-2 overflow-y-auto">
          {takes.map((t, i) => (
            <Take key={t.id} take={t} defaultOpen={i === takes.length - 1} />
          ))}
        </ul>
      )}
    </div>
  );
}
