import { useState, useEffect, useRef } from "react";
import useAudioCapture from "../hooks/useAudioCapture";
import useTranscriptStream from "../hooks/useTranscriptStream";
import { batchTranscribe, sessionAudioUrl } from "../api/client";
import MicButton from "./MicButton";
import MicMeter from "./MicMeter";

function formatDuration(sec) {
  const m = Math.floor(sec / 60);
  const s = sec % 60;
  return `${m.toString().padStart(2, "0")}:${s.toString().padStart(2, "0")}`;
}

/**
 * Displays ONLY verbatim transcript segments for a single role
 * (nurse | junior_doctor | senior_doctor) while keeping English translations
 * in background state for continuous draft generation & drug correction.
 */
export default function TranscriptPanel({
  role = "senior_doctor",
  title,
  badgeColor = "indigo",
  sessionId,
  onEnsureSession,
  segments = [],
  onSegmentsChange,
  onRecordingStateChange,
  onStopComplete,
  highlightedSegmentIds = [],
  hasAudio = false,
}) {
  const [micError, setMicError] = useState(null);
  const [localAudioUrl, setLocalAudioUrl] = useState(null);
  const [isFinalizing, setIsFinalizing] = useState(false);
  const segmentRefs = useRef({});
  const lastLiveCountRef = useRef(0);

  const {
    transcript,
    partial,
    isConnected,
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
    }));
    onSegmentsChange?.(role, normalized);
  }, [transcript, role, onSegmentsChange]);

  // Auto-scroll to first highlighted segment when user focuses a field/diff
  useEffect(() => {
    if (!highlightedSegmentIds || highlightedSegmentIds.length === 0) return;
    const matchId = highlightedSegmentIds.find((id) => segmentRefs.current[id]);
    if (matchId && segmentRefs.current[matchId]) {
      segmentRefs.current[matchId].scrollIntoView({ behavior: "smooth", block: "nearest" });
    }
  }, [highlightedSegmentIds]);

  const handleToggleRecord = async () => {
    setMicError(null);
    if (!isRecording) {
      let sid = sessionId;
      if (!sid && onEnsureSession) {
        sid = await onEnsureSession();
      }
      if (!sid) {
        setMicError("Enter UHID first to start recording.");
        return;
      }
      try {
        lastLiveCountRef.current = 0;
        connect(sid, role);
        await start();
      } catch (err) {
        setMicError(err.message || "Microphone access failed");
        disconnect();
      }
    } else {
      stop();
      disconnect();
      const blob = getRecordedBlob();
      if (blob && blob.size > 0) {
        setLocalAudioUrl(URL.createObjectURL(blob));
        if (sessionId) {
          setIsFinalizing(true);
          try {
            const res = await batchTranscribe(sessionId, blob, role, role, role.toUpperCase());
            if (Array.isArray(res?.transcript) && res.transcript.length > 0) {
              const withIds = res.transcript.map((line, idx) => ({
                segment_id: line.segment_id || `${role}_${idx}`,
                speaker: line.speaker || "",
                original: line.original || "",
                translated: line.translated || "",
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
    }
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

  const colorMap = {
    indigo: "border-indigo-200 bg-indigo-50/70 text-indigo-800",
    amber: "border-amber-200 bg-amber-50/70 text-amber-800",
    emerald: "border-emerald-200 bg-emerald-50/70 text-emerald-800",
  };

  const highlightSet = new Set(highlightedSegmentIds || []);

  return (
    <div className="flex flex-col rounded-xl border border-gray-200 bg-white shadow-2xs overflow-hidden">
      {/* Panel Header */}
      <div className={`flex items-center justify-between gap-2 border-b px-3 py-2 ${colorMap[badgeColor] || colorMap.indigo}`}>
        <div className="flex items-center gap-2 min-w-0">
          <span className="text-xs font-bold truncate">{title}</span>
          {isRecording && (
            <span className="inline-flex items-center gap-1 rounded-full bg-red-100 px-2 py-0.5 text-[10px] font-semibold text-red-700">
              <span className="h-1.5 w-1.5 rounded-full bg-red-600 animate-pulse" />
              {isPaused ? "Paused" : formatDuration(recordingDuration)}
            </span>
          )}
          {isFinalizing && (
            <span className="text-[10px] font-medium text-gray-600">Syncing…</span>
          )}
        </div>

        <div className="flex items-center gap-1.5 shrink-0">
          {isRecording && (
            <>
              <MicMeter level={rmsLevel} isRecording={isRecording && !isPaused} />
              <button
                type="button"
                onClick={handlePauseResume}
                className="rounded border border-gray-300 bg-white px-2 py-1 text-[11px] font-semibold text-gray-700 hover:bg-gray-50"
              >
                {isPaused ? "Resume" : "Pause"}
              </button>
            </>
          )}
          <MicButton
            isRecording={isRecording}
            isConnected={isConnected}
            onClick={handleToggleRecord}
            size="sm"
          />
        </div>
      </div>

      {/* Errors */}
      {(micError || streamError) && (
        <div className="bg-red-50 border-b border-red-200 px-3 py-1.5 text-[11px] text-red-700">
          {micError || streamError}
        </div>
      )}

      {/* Verbatim Transcript Body (English translation stays in background) */}
      <div className="max-h-56 min-h-24 overflow-y-auto p-2.5 space-y-1.5 bg-gray-50/40">
        {segments.length === 0 && !partial?.original ? (
          <p className="text-[11px] text-gray-400 italic py-4 text-center">
            No verbatim transcript yet. Click Mic to record {title.toLowerCase()}.
          </p>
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
                }}
                data-segment-id={segId}
                className={`rounded-lg px-2.5 py-1.5 text-xs leading-relaxed transition-all ${
                  isHighlighted
                    ? "bg-amber-100 border-2 border-amber-500 shadow-xs text-gray-900 font-medium"
                    : "bg-white border border-gray-200/80 text-gray-800"
                }`}
              >
                {seg.speaker && (
                  <span className="mr-1.5 inline-block rounded bg-gray-100 px-1.5 py-0.5 text-[10px] font-semibold text-gray-600">
                    {seg.speaker}
                  </span>
                )}
                <span>{text}</span>
              </div>
            );
          })
        )}

        {partial?.original && (
          <div className="rounded-lg border border-dashed border-indigo-300 bg-indigo-50/50 px-2.5 py-1.5 text-xs text-indigo-800 italic">
            {partial.original}
          </div>
        )}
      </div>

      {/* Audio Playback Footer if recorded */}
      {(localAudioUrl || (hasAudio && sessionId)) && (
        <div className="border-t border-gray-100 bg-white px-2.5 py-1.5 flex items-center gap-2">
          <span className="text-[10px] font-semibold text-gray-500">Audio:</span>
          <audio
            controls
            preload="none"
            src={localAudioUrl || sessionAudioUrl(sessionId, role)}
            className="h-6 w-full"
          />
        </div>
      )}
    </div>
  );
}
