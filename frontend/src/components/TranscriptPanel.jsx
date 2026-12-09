import { useState, useEffect, useRef } from "react";
import useAudioCapture from "../hooks/useAudioCapture";
import useTranscriptStream from "../hooks/useTranscriptStream";
import { batchTranscribe, sessionAudioUrl } from "../api/client";
import { THRESHOLD } from "../services/audioQuality";
import { RoleBadge, Icon } from "./ui";
import { ROLES } from "./roles";
import TakesList from "./TakesList";

// Tamil script block. A line with Tamil and no separate English never reached
// the form-filling model as English; the server also sets translation_failed.
const TAMIL_RE = /[\u0B80-\u0BFF]/;
function translationMissing(seg) {
  if (seg.translation_failed) return true;
  const orig = (seg.original || "").trim();
  const trans = (seg.translated || "").trim();
  return TAMIL_RE.test(orig) && (!trans || trans === orig);
}

function formatDuration(sec) {
  const m = Math.floor(sec / 60);
  const s = sec % 60;
  return `${m.toString().padStart(2, "0")}:${s.toString().padStart(2, "0")}`;
}

const CEILING = 0.25; // RMS that fills the meter (matches MicButton)
const LOUD = 0.3;

/** Horizontal live input meter. Colour says whether the mic level is usable. */
function LevelMeter({ rms = 0, live }) {
  const level = live ? Math.min(1, Math.sqrt(rms / CEILING)) : 0;
  const quiet = live && rms < THRESHOLD.QUIET;
  const loud = live && rms > LOUD;
  const color = !live
    ? "var(--text-tertiary)"
    : quiet
    ? "var(--warning-border-strong)"
    : loud
    ? "var(--danger-border-strong)"
    : "var(--success)";
  const label = !live ? "Paused" : quiet ? "Low" : loud ? "Loud" : "Good";
  return (
    <div className="flex items-center gap-2" aria-label={`Microphone level: ${label}`}>
      <Icon.Wave size={14} className="shrink-0 text-[var(--text-tertiary)]" />
      <div className="relative h-2 flex-1 overflow-hidden rounded-full bg-[var(--border-soft)]">
        <div
          className="absolute inset-y-0 left-0 rounded-full"
          style={{ width: `${Math.max(live ? 4 : 0, level * 100)}%`, background: color, transition: "width 90ms linear" }}
        />
      </div>
      <span className="w-9 text-right text-[11px] font-bold" style={{ color }}>
        {label}
      </span>
    </div>
  );
}

/**
 * One role's capture panel: large record controls, live mic level and timer,
 * and the verbatim transcript (English translations stay in background state
 * for draft generation and drug correction).
 *
 * All three role panels stay mounted even when their tab is hidden, so a
 * recording keeps running while someone looks at another role's transcript.
 */
export default function TranscriptPanel({
  role = "senior_doctor",
  active = true,
  sessionId,
  onEnsureSession,
  canRecord = true,
  blockedBy = null,
  segments = [],
  onSegmentsChange,
  onRecordingStateChange,
  onCaptureStateChange,
  onStopComplete,
  highlightedSegmentIds = [],
  hasAudio = false,
  readOnly = false,
}) {
  const meta = ROLES[role];
  const [micError, setMicError] = useState(null);
  const [localAudioUrl, setLocalAudioUrl] = useState(null);
  const [isFinalizing, setIsFinalizing] = useState(false);
  const [starting, setStarting] = useState(false);
  const segmentRefs = useRef({});
  const lastLiveCountRef = useRef(0);
  const scrollRef = useRef(null);
  const stickToBottomRef = useRef(true);

  const {
    transcript,
    partial,
    isConnected,
    wsFailed,
    reconnectInfo,
    getTakeBase,
    getTakeId,
    errorMessage: streamError,
    connect,
    sendAudio,
    disconnect,
    setPaused: setWsPaused,
  } = useTranscriptStream();

  const {
    isRecording,
    isPaused,
    start,
    stop,
    pause,
    resume,
    getRecordedBlob,
    clearRecording,
    rmsLevel,
    recordingDuration,
  } = useAudioCapture((buffer) => {
    sendAudio(buffer);
  });

  useEffect(() => clearRecording, [clearRecording]);

  useEffect(() => {
    onRecordingStateChange?.(role, isRecording && !isPaused);
  }, [role, isRecording, isPaused, onRecordingStateChange]);

  useEffect(() => {
    onCaptureStateChange?.(role, { isRecording, isPaused, isFinalizing });
  }, [role, isRecording, isPaused, isFinalizing, onCaptureStateChange]);

  // Sync live stream lines into parent segments with stable segment_id
  useEffect(() => {
    if (!transcript || transcript.length === 0) return;
    if (transcript.length === lastLiveCountRef.current) return;
    lastLiveCountRef.current = transcript.length;

    const normalized = transcript.map((line, idx) => ({
      segment_id: line.segment_id || `${role}_${idx}`,
      speaker: line.speaker || "",
      original: line.original || "",
      translated: line.translated || "",
      translation_failed: Boolean(line.translation_failed),
    }));
    onSegmentsChange?.(role, normalized);
  }, [transcript, role, onSegmentsChange]);

  // Follow the conversation while it is being spoken, unless the reader has
  // scrolled up to look at something earlier.
  useEffect(() => {
    const el = scrollRef.current;
    if (!el || !stickToBottomRef.current) return;
    el.scrollTop = el.scrollHeight;
  }, [segments.length, partial?.original]);

  // Scroll to the first highlighted segment when a field asks for its source
  useEffect(() => {
    if (!highlightedSegmentIds || highlightedSegmentIds.length === 0) return;
    const matchId = highlightedSegmentIds.find((id) => segmentRefs.current[id]);
    if (matchId && segmentRefs.current[matchId]) {
      stickToBottomRef.current = false;
      segmentRefs.current[matchId].scrollIntoView({ behavior: "smooth", block: "nearest" });
    }
  }, [highlightedSegmentIds, active]);

  const handleScroll = () => {
    const el = scrollRef.current;
    if (!el) return;
    stickToBottomRef.current = el.scrollHeight - el.scrollTop - el.clientHeight < 40;
  };

  const handleStart = async () => {
    setMicError(null);
    if (isRecording || starting) return;
    setStarting(true);
    try {
      let sid = sessionId;
      if (!sid && onEnsureSession) {
        sid = await onEnsureSession();
      }
      if (!sid) {
        setMicError("Enter the patient's UHID first, then start recording.");
        return;
      }
      try {
        lastLiveCountRef.current = 0;
        stickToBottomRef.current = true;
        connect(sid, role);
        await start();
      } catch (err) {
        setMicError(err.message || "Microphone access failed");
        disconnect();
      }
    } finally {
      setStarting(false);
    }
  };

  const handleStop = async () => {
    if (!isRecording) return;
    stop();
    disconnect();
    const blob = getRecordedBlob();
    if (blob && blob.size > 0) {
      setLocalAudioUrl(URL.createObjectURL(blob));
      if (sessionId) {
        setIsFinalizing(true);
        try {
          const res = await batchTranscribe(sessionId, blob, role, role, role.toUpperCase(), getTakeBase(), getTakeId());
          if (Array.isArray(res?.transcript) && res.transcript.length > 0) {
            const withIds = res.transcript.map((line, idx) => ({
              segment_id: line.segment_id || `${role}_${idx}`,
              speaker: line.speaker || "",
              original: line.original || "",
              translated: line.translated || "",
              translation_failed: Boolean(line.translation_failed),
            }));
            onSegmentsChange?.(role, withIds);
            onStopComplete?.(role, withIds);
            return;
          }
        } catch (err) {
          console.warn(`Batch transcribe fallback (${role}):`, err);
        } finally {
          setIsFinalizing(false);
        }
      }
    }
    onStopComplete?.(role, segments);
  };

  const handlePauseResume = () => {
    if (isPaused) {
      resume();
      setWsPaused(false);
    } else {
      pause();
      setWsPaused(true);
    }
  };

  const highlightSet = new Set(highlightedSegmentIds || []);
  const visibleSegments = segments.filter((s) => (s.original || "").trim());
  const linkedHere = visibleSegments.filter((s, idx) => highlightSet.has(s.segment_id || `${role}_${idx}`)).length;
  const blocked = Boolean(blockedBy) && !isRecording;
  const error = micError || streamError;

  return (
    <div className={`${active ? "flex" : "hidden"} min-h-0 flex-1 flex-col`} role="tabpanel" aria-label={`${meta.label} capture`}>
      {/* ── Record controls ─────────────────────────────── */}
      <div
        className="border-b border-[var(--border-soft)] px-4 pb-4 pt-3"
        style={{ background: `linear-gradient(180deg, ${meta.surface}, var(--surface))` }}
      >
        <div className="mb-3 flex items-center justify-between gap-2">
          <div className="flex min-w-0 items-center gap-2">
            <RoleBadge role={role} size="lg" />
            <div className="min-w-0">
              <div className="text-[14px] font-bold leading-tight text-[var(--text-heading)]">{meta.label}</div>
              <div className="truncate text-[11px] text-[var(--text-secondary)]">{meta.hint}</div>
            </div>
          </div>

          {isRecording ? (
            <span
              className="inline-flex shrink-0 items-center gap-1.5 rounded-full px-2.5 py-1 text-[12px] font-bold tabular-nums"
              style={{
                background: isPaused ? "var(--canvas)" : "var(--recording-surface)",
                color: isPaused ? "var(--text-secondary)" : "var(--recording)",
              }}
            >
              <span
                className={`h-2 w-2 rounded-full ${isPaused ? "" : "rec-pulse"}`}
                style={{ background: isPaused ? "var(--text-tertiary)" : "var(--recording)" }}
              />
              {isPaused ? "Paused" : "REC"} {formatDuration(recordingDuration)}
            </span>
          ) : isFinalizing ? (
            <span className="inline-flex shrink-0 items-center gap-1.5 rounded-full bg-[var(--surface-soft)] px-2.5 py-1 text-[11px] font-bold text-[var(--primary)]">
              <Icon.Spinner size={12} /> Finalising transcript
            </span>
          ) : null}
        </div>

        {!isRecording ? (
          <>
            <button
              type="button"
              onClick={handleStart}
              disabled={readOnly || blocked || starting || isFinalizing}
              className="flex h-12 w-full items-center justify-center gap-2 rounded-xl text-[15px] font-bold text-white shadow-sm transition hover:brightness-110 focus-visible:outline-2 focus-visible:outline-offset-2 disabled:cursor-not-allowed disabled:opacity-45 disabled:hover:brightness-100"
              style={{ background: meta.color, outlineColor: meta.color }}
            >
              {starting ? <Icon.Spinner size={18} /> : <Icon.Mic size={19} />}
              {starting ? "Connecting…" : `Start recording ${meta.label}`}
            </button>
            <p className="mt-2 text-center text-[11px] text-[var(--text-secondary)]">
              {readOnly
                ? "This note is signed and locked."
                : blocked
                ? `${ROLES[blockedBy]?.label || "Another role"} is recording. Stop it before starting here.`
                : !canRecord
                ? "Enter the patient's UHID in the form to start."
                : "Tamil and English are both understood. The form fills in as you talk."}
            </p>
          </>
        ) : (
          <>
            <div className="grid grid-cols-[1fr_1.4fr] gap-2">
              <button
                type="button"
                onClick={handlePauseResume}
                className="flex h-12 items-center justify-center gap-2 rounded-xl border border-[var(--border-default)] bg-white text-[14px] font-bold text-[var(--text-heading)] hover:bg-[var(--surface-soft)]"
              >
                {isPaused ? <Icon.Play size={16} /> : <Icon.Pause size={17} />}
                {isPaused ? "Resume" : "Pause"}
              </button>
              <button
                type="button"
                onClick={handleStop}
                className="flex h-12 items-center justify-center gap-2 rounded-xl text-[14px] font-bold text-white shadow-sm hover:brightness-110"
                style={{ background: "var(--recording)" }}
              >
                <Icon.Stop size={16} />
                Stop &amp; update form
              </button>
            </div>
            <div className="mt-3">
              <LevelMeter rms={rmsLevel} live={!isPaused} />
            </div>
            {!isConnected && !isPaused && (
              <p className="mt-1.5 text-[11px] font-semibold text-[var(--warning)]">
                {reconnectInfo
                  ? `Live captions reconnecting (attempt ${reconnectInfo.attempt} of ${reconnectInfo.of})… audio is still being recorded.`
                  : wsFailed
                  ? "Live captions offline, still retrying. Audio is still being recorded and nothing is lost."
                  : "Connecting live captions… audio is still being recorded."}
              </p>
            )}
          </>
        )}

        {error && (
          <div
            role="alert"
            className="mt-3 flex items-start gap-2 rounded-lg border border-[var(--danger-border)] bg-[var(--danger-surface)] px-3 py-2 text-[12px] font-semibold text-[var(--danger)]"
          >
            <Icon.Alert size={14} className="mt-0.5 shrink-0" />
            <span>{error}</span>
          </div>
        )}
      </div>

      {/* ── Transcript ──────────────────────────────────── */}
      <div className="flex items-center justify-between gap-2 border-b border-[var(--border-soft)] bg-white px-4 py-2">
        <span className="text-[11px] font-bold uppercase tracking-wide text-[var(--text-secondary)]">
          Verbatim transcript
          <span className="ml-1.5 font-semibold normal-case tracking-normal text-[var(--text-tertiary)]">
            {visibleSegments.length} {visibleSegments.length === 1 ? "line" : "lines"}
          </span>
        </span>
        {linkedHere > 0 && (
          <span className="inline-flex items-center gap-1 rounded-full bg-[var(--source-highlight)] px-2 py-0.5 text-[11px] font-bold text-[var(--source-highlight-border)]">
            <Icon.Link size={11} /> {linkedHere} linked
          </span>
        )}
      </div>

      <div
        ref={scrollRef}
        onScroll={handleScroll}
        className="min-h-[140px] flex-1 space-y-2 overflow-y-auto bg-[var(--surface-soft)] px-3 py-3"
      >
        {visibleSegments.length === 0 && !partial?.original ? (
          <div className="flex h-full flex-col items-center justify-center gap-2 py-6 text-center">
            <span
              className="flex h-10 w-10 items-center justify-center rounded-full"
              style={{ background: meta.surface, color: meta.color }}
            >
              <Icon.Mic size={18} />
            </span>
            <p className="max-w-[16rem] text-[12px] text-[var(--text-secondary)]">
              Nothing recorded for {meta.label} yet. Words appear here as they are spoken.
            </p>
          </div>
        ) : (
          segments.map((seg, idx) => {
            const segId = seg.segment_id || `${role}_${idx}`;
            const isHighlighted = highlightSet.has(segId);
            const text = (seg.original || "").trim();
            if (!text) return null;
            return (
              <div
                key={segId}
                ref={(el) => {
                  if (el) segmentRefs.current[segId] = el;
                  else delete segmentRefs.current[segId];
                }}
                data-segment-id={segId}
                className={`rounded-lg border px-3 py-2 text-[13.5px] leading-relaxed transition-colors ${
                  isHighlighted
                    ? "border-[var(--source-highlight-border)] bg-[var(--source-highlight)] text-[var(--text-heading)] shadow-sm"
                    : "border-[var(--border-soft)] bg-white text-[var(--text-primary)]"
                }`}
                style={isHighlighted ? { borderLeftWidth: "var(--status-border-width)" } : undefined}
              >
                {seg.speaker && (
                  <span className="mr-1.5 inline-block rounded bg-[var(--canvas)] px-1.5 py-0.5 align-[1px] text-[10px] font-bold uppercase tracking-wide text-[var(--text-secondary)]">
                    {seg.speaker}
                  </span>
                )}
                <span>{text}</span>
                {translationMissing(seg) && (
                  <span
                    className="ml-1.5 inline-block rounded px-1.5 py-0.5 align-[1px] text-[10px] font-semibold"
                    style={{ background: "var(--warning-surface)", color: "var(--warning-dark)" }}
                    title="This line could not be translated to English, so the form may have missed what was said. Check it against the form."
                  >
                    Not translated
                  </span>
                )}
              </div>
            );
          })
        )}

        {partial?.original && (
          <div
            className="rounded-lg border border-dashed px-3 py-2 text-[13.5px] italic leading-relaxed"
            style={{ borderColor: meta.border, background: meta.surface, color: meta.color }}
          >
            {partial.original}
            <span className="rec-pulse ml-0.5 not-italic">▍</span>
          </div>
        )}
      </div>

      {!isRecording && !isFinalizing && (
        <TakesList sessionId={sessionId} role={role} refreshKey={`${segments.length}`} />
      )}

      {(localAudioUrl || (hasAudio && sessionId)) && (
        <div className="flex items-center gap-2 border-t border-[var(--border-soft)] bg-white px-3 py-2">
          <span className="text-[11px] font-bold text-[var(--text-secondary)]">Audio</span>
          <audio
            controls
            preload="none"
            src={localAudioUrl || sessionAudioUrl(sessionId, role)}
            className="h-7 w-full"
          />
        </div>
      )}
    </div>
  );
}
