import { useState, useEffect, useRef } from "react";
import useAudioCapture from "../hooks/useAudioCapture";
import useTranscriptStream from "../hooks/useTranscriptStream";
import { sessionAudioUrl, batchTranscribe, retranscribeStoredAudio } from "../api/client";
import MicButton from "./MicButton";
import MicMeter from "./MicMeter";

function formatDuration(sec) {
  const m = Math.floor(sec / 60);
  const s = sec % 60;
  return `${m.toString().padStart(2, "0")}:${s.toString().padStart(2, "0")}`;
}

export default function AudioSectionRecorder({
  type = "senior_doctor", // "nurse", "junior_doctor", or "senior_doctor"
  sessionId,
  onEnsureSession = null,
  originalTranscript = "",
  englishTranslation = "",
  editableTranscript = "",
  onTranscriptChange,
  onEnglishTranslationChange,
  onTranscribeComplete,
  onAudioCaptured,
  existingAudio = false,
  language = "ta-en_code_mixed",
  onLanguageChange,
  audioQuality = "clean",
  onAudioQualityChange,
}) {
  const [micError, setMicError] = useState(null);
  const [localAudioUrl, setLocalAudioUrl] = useState(null);
  const [transcriptTab, setTranscriptTab] = useState("editable"); // "editable", "verbatim", "english"
  const [isRetranscribing, setIsRetranscribing] = useState(false);
  const [retranscribeError, setRetranscribeError] = useState(null);
  const [retranscribeSuccess, setRetranscribeSuccess] = useState(false);

  const {
    transcript,
    setTranscript,
    partial,
    isConnected,
    wsFailed,
    errorMessage: streamError,
    reconnectInfo,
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
    audioWarning,
    rmsLevel,
    recordingDuration,
    hasRecording,
  } = useAudioCapture((buffer) => {
    sendAudio(buffer);
  });

  useEffect(() => clearRecording, [clearRecording]);

  // Sync committed transcript lines to parent state
  useEffect(() => {
    if (transcript && transcript.length > 0) {
      const formatSpeaker = (l, text) => {
        if (!text) return "";
        if (l.speaker && !/^Speaker\s+\S+:/i.test(text)) {
          return `Speaker ${l.speaker}: ${text}`;
        }
        return text;
      };
      const verbatim = transcript
        .map((l) => formatSpeaker(l, (l.original || l.translated || "").trim()))
        .filter(Boolean)
        .join("\n");
      const translated = transcript
        .map((l) => formatSpeaker(l, (l.translated || l.original || "").trim()))
        .filter(Boolean)
        .join("\n");

      onTranscribeComplete?.(transcript, verbatim, verbatim, translated, translated);
    }
  }, [transcript]);

  const handleStart = async () => {
    setMicError(null);
    try {
      let activeSessionId = sessionId;
      if (!activeSessionId && onEnsureSession) {
        const ensured = await onEnsureSession();
        if (ensured?.id) {
          activeSessionId = String(ensured.id);
        }
      }

      if (!activeSessionId) {
        setMicError("UHID is required to start recording. Please enter patient UHID first.");
        return;
      }

      setTranscript([]);
      connect(activeSessionId, type);
      await start();
    } catch (e) {
      console.error("Microphone access failed:", e);
      setMicError(
        e?.name === "NotAllowedError"
          ? "Microphone access blocked. Please allow mic in browser settings."
          : "No microphone detected. Check connections."
      );
    }
  };

  const handleMicClick = () => {
    if (!isRecording) return handleStart();
    if (isPaused) {
      resume();
      setWsPaused(false);
    } else {
      pause();
      setWsPaused(true);
    }
  };

  // On stop: close mic, disconnect WebSocket (backend auto-finalizes and saves audio + transcript)
  const handleStop = () => {
    stop();
    disconnect();
    setTimeout(() => {
      const blob = getRecordedBlob();
      if (blob && blob.size > 0) {
        const url = URL.createObjectURL(blob);
        setLocalAudioUrl(url);
        onAudioCaptured?.(blob);
      }
    }, 200);
  };

  const audioPlayerSrc = localAudioUrl || (existingAudio && sessionId ? sessionAudioUrl(sessionId, type) : null);

  const handleRetranscribe = async () => {
    setRetranscribeError(null);
    let activeSessionId = sessionId;
    if (!activeSessionId && onEnsureSession) {
      activeSessionId = await onEnsureSession();
    }
    if (!activeSessionId) {
      setRetranscribeError("Session ID is required to re-transcribe audio.");
      return;
    }

    setIsRetranscribing(true);
    setRetranscribeSuccess(false);
    try {
      const recordedBlob = getRecordedBlob();
      let res;
      if (recordedBlob && recordedBlob.size > 0) {
        res = await batchTranscribe(activeSessionId, recordedBlob, type);
      } else {
        res = await retranscribeStoredAudio(activeSessionId, type);
      }
      const lines = res?.transcript || [];
      setTranscript(lines);
      if (lines.length === 0) {
        onTranscribeComplete?.([], res?.verbatim_text || "", res?.verbatim_text || "", res?.english_text || "", res?.english_text || "");
      }
      setRetranscribeSuccess(true);
      setTimeout(() => setRetranscribeSuccess(false), 3500);
    } catch (e) {
      console.error("Re-transcription failed:", e);
      setRetranscribeError(e?.message || "Failed to re-transcribe audio.");
    } finally {
      setIsRetranscribing(false);
    }
  };

  const getSectionTitle = () => {
    if (type === "nurse") return "Nurse Vitals Recording";
    if (type === "junior_doctor" || type === "junior") return "Jr. Doctor Consultation Recording";
    return "Sr. Doctor Consultation Recording";
  };

  return (
    <div className="rounded-xl border border-gray-200 bg-white p-4 shadow-sm space-y-4">
      {/* Recording Control Bar */}
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-gray-100 pb-3">
        <div className="flex items-center gap-3">
          <div className="flex items-center gap-1.5">
            <MicMeter side="left" rms={rmsLevel} isRecording={isRecording} isPaused={isPaused} />
            <MicButton
              compact
              isRecording={isRecording}
              isPaused={isPaused}
              rms={rmsLevel}
              onToggle={handleMicClick}
            />
            <MicMeter side="right" rms={rmsLevel} isRecording={isRecording} isPaused={isPaused} />
          </div>

          <div>
            <div className="flex items-center gap-2">
              <span className="text-xs font-bold text-gray-900">
                {getSectionTitle()}
              </span>
              <span className="rounded bg-gray-100 px-1.5 py-0.5 text-[10px] font-mono text-gray-600">
                Real-Time Soniox
              </span>
              {isConnected && isRecording && (
                <span className="flex items-center gap-1 rounded bg-emerald-50 px-1.5 py-0.5 text-[10px] font-bold text-emerald-700 border border-emerald-200 animate-pulse">
                  <span className="h-1.5 w-1.5 rounded-full bg-emerald-500" />
                  Live Transcribing
                </span>
              )}
              {/* Corpus Tag Selectors */}
              <select
                value={language}
                onChange={(e) => onLanguageChange?.(e.target.value)}
                className="rounded border border-gray-200 bg-gray-50 px-1.5 py-0.5 text-[10px] font-semibold text-gray-700"
                title="Spoken Language Tag"
              >
                <option value="ta-en_code_mixed">Tamil-English (Code-Mixed)</option>
                <option value="ta">Tamil (Pure)</option>
                <option value="en">English (Clinical)</option>
              </select>
              <select
                value={audioQuality}
                onChange={(e) => onAudioQualityChange?.(e.target.value)}
                className="rounded border border-gray-200 bg-gray-50 px-1.5 py-0.5 text-[10px] font-semibold text-gray-700"
                title="Audio Quality Tag"
              >
                <option value="clean">Clean Audio</option>
                <option value="noisy">Hospital Ambient</option>
                <option value="reverberant">Echo / Low Volume</option>
              </select>
            </div>
            <p className="text-xs text-gray-500">
              {isRecording
                ? `Recording in progress... (${formatDuration(recordingDuration)}) — auto-saves to DB on Stop`
                : hasRecording || existingAudio
                ? `Recording saved (${formatDuration(recordingDuration)}) • Press mic to re-record`
                : "Click microphone to start live recording"}
            </p>
          </div>
        </div>

        {/* Right Action buttons */}
        <div className="flex items-center gap-2">
          {isRecording && (
            <button
              onClick={handleStop}
              className="flex items-center gap-1.5 rounded-lg bg-red-600 px-3 py-1.5 text-xs font-semibold text-white shadow hover:bg-red-700 active:scale-95 transition"
              title="Stop recording and save"
            >
              <span className="h-2 w-2 rounded-sm bg-white" />
              Stop & Save
            </button>
          )}

          {!isRecording && (hasRecording || existingAudio) && (
            <span className="text-[11px] text-emerald-700 bg-emerald-50 border border-emerald-200 rounded px-2 py-0.5 font-medium">
              ✓ Auto-saved in DB
            </span>
          )}
        </div>
      </div>

      {/* Real-time streaming status banner */}
      {reconnectInfo && (
        <div className="rounded-lg bg-amber-50 p-2 text-xs text-amber-800 border border-amber-200">
          Reconnecting to transcription stream (attempt {reconnectInfo.attempt} of {reconnectInfo.of})…
        </div>
      )}
      {streamError && (
        <div className="rounded-lg bg-red-50 p-2.5 text-xs text-red-700 border border-red-200">
          <span className="font-semibold">Stream Error: </span> {streamError}
        </div>
      )}
      {micError && <p className="text-xs text-red-600">{micError}</p>}
      {audioWarning && <p className="text-xs text-amber-700 font-medium">{audioWarning.message}</p>}

      {/* Live partial feedback during recording */}
      {isRecording && (
        <div className="flex items-center gap-2 rounded-lg bg-indigo-50/90 px-3 py-2 text-xs text-indigo-900 border border-indigo-200 animate-fadeIn">
          <span className="flex h-2.5 w-2.5 relative shrink-0">
            <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-red-400 opacity-75"></span>
            <span className="relative inline-flex rounded-full h-2.5 w-2.5 bg-red-600"></span>
          </span>
          <span className="font-bold text-[11px] uppercase tracking-wider text-indigo-800 shrink-0">
            {partial?.translated || partial?.original ? "Live Recognizing:" : "Microphone Active:"}
          </span>
          <span className="font-mono text-gray-800 italic truncate flex-1">
            {partial?.translated || partial?.original || "Listening for speech…"}
          </span>
        </div>
      )}

      {/* Playback preview if recorded or existing */}
      {audioPlayerSrc && (
        <div className="flex flex-wrap items-center justify-between gap-3 bg-gray-50 rounded-lg p-2 border border-gray-100">
          <div className="flex items-center gap-3 flex-1 min-w-[220px]">
            <span className="text-[11px] font-medium text-gray-600 shrink-0">Audio Preview:</span>
            <audio controls src={audioPlayerSrc} className="h-7 flex-1 max-w-sm" />
          </div>
          {!isRecording && (
            <div className="flex items-center gap-2">
              {retranscribeSuccess && (
                <span className="text-[11px] font-semibold text-emerald-700">✓ Re-transcribed</span>
              )}
              <button
                type="button"
                onClick={handleRetranscribe}
                disabled={isRetranscribing}
                className="flex items-center gap-1.5 rounded-lg border border-indigo-200 bg-indigo-50 px-2.5 py-1 text-xs font-semibold text-indigo-700 hover:bg-indigo-100 transition disabled:opacity-50"
                title="Re-run speech-to-text and English translation on this saved audio"
              >
                {isRetranscribing ? "Re-transcribing…" : "🔄 Re-transcribe Audio"}
              </button>
            </div>
          )}
        </div>
      )}
      {retranscribeError && (
        <div className="rounded-lg bg-red-50 p-2 text-xs text-red-700 border border-red-200">
          <span className="font-semibold">Re-transcription Error: </span> {retranscribeError}
        </div>
      )}

      {/* TRANSCRIPTION & TRANSLATION SUITE (Editable, Verbatim, English Translation) */}
      <div className="space-y-2 pt-1">
        {/* View Switcher Tabs */}
        <div className="flex items-center justify-between border-b border-gray-200 pb-1.5">
          <div className="flex items-center gap-1.5">
            <button
              type="button"
              onClick={() => setTranscriptTab("editable")}
              className={`rounded-md px-2.5 py-1 text-xs font-bold transition ${
                transcriptTab === "editable"
                  ? "bg-indigo-600 text-white shadow-sm"
                  : "text-gray-600 hover:bg-gray-100"
              }`}
            >
              ✏️ Editable Transcript
            </button>
            <button
              type="button"
              onClick={() => setTranscriptTab("english")}
              className={`rounded-md px-2.5 py-1 text-xs font-bold transition ${
                transcriptTab === "english"
                  ? "bg-emerald-700 text-white shadow-sm"
                  : "text-gray-600 hover:bg-gray-100"
              }`}
            >
              🌐 English Translation
            </button>
            <button
              type="button"
              onClick={() => setTranscriptTab("verbatim")}
              className={`rounded-md px-2.5 py-1 text-xs font-bold transition ${
                transcriptTab === "verbatim"
                  ? "bg-gray-800 text-white shadow-sm"
                  : "text-gray-600 hover:bg-gray-100"
              }`}
            >
              🗣️ Verbatim Tamil-English
            </button>
          </div>

          <div className="flex items-center gap-2">
            {originalTranscript && transcriptTab === "editable" && (
              <button
                type="button"
                onClick={() => onTranscriptChange?.(originalTranscript)}
                className="text-[11px] text-indigo-600 hover:text-indigo-800 underline font-medium"
              >
                Reset to Original
              </button>
            )}
          </div>
        </div>

        {/* Tab 1: Normalized & Editable */}
        {transcriptTab === "editable" && (
          <div className="space-y-1">
            <div className="flex items-center justify-between text-[11px] text-gray-500">
              <span>Primary transcript for LLM clinical notes. You can edit medical terms here:</span>
            </div>
            <textarea
              value={editableTranscript || ""}
              onChange={(e) => onTranscriptChange?.(e.target.value)}
              placeholder="Real-time transcript will appear here as you speak..."
              rows={4}
              className="w-full rounded-lg border border-indigo-200 bg-white p-2.5 text-xs font-mono shadow-sm focus:border-indigo-500 focus:outline-none focus:ring-1 focus:ring-indigo-500 text-gray-900"
            />
          </div>
        )}

        {/* Tab 2: English Translation */}
        {transcriptTab === "english" && (
          <div className="space-y-1">
            <div className="flex items-center justify-between text-[11px] text-gray-500">
              <span>Sentence-aligned English translation for clinical review:</span>
            </div>
            <textarea
              value={englishTranslation || ""}
              onChange={(e) => onEnglishTranslationChange?.(e.target.value)}
              placeholder="Sentence-aligned English translation will appear here..."
              rows={4}
              className="w-full rounded-lg border border-emerald-200 bg-white p-2.5 text-xs font-mono shadow-sm focus:border-emerald-500 focus:outline-none focus:ring-1 focus:ring-emerald-500 text-gray-900"
            />
          </div>
        )}

        {/* Tab 3: Verbatim Spoken Tamil-English */}
        {transcriptTab === "verbatim" && (
          <div className="space-y-1">
            <div className="flex items-center justify-between text-[11px] text-gray-500">
              <span>Exact verbatim transcription as spoken (Tamil, English, and code-mixed):</span>
              <span className="rounded bg-gray-100 px-1.5 py-0.2 text-[10px] text-gray-500">
                🔒 Immutable Reference
              </span>
            </div>
            <textarea
              readOnly
              value={originalTranscript || ""}
              placeholder="Exact spoken words in Tamil and English will appear here..."
              rows={4}
              className="w-full rounded-lg border border-gray-200 bg-gray-100/80 p-2.5 text-xs text-gray-700 font-mono focus:outline-none resize-none cursor-not-allowed shadow-inner"
            />
          </div>
        )}
      </div>
    </div>
  );
}
