import { useState, useEffect } from "react";
import { batchTranscribe } from "../api/client";
import useAudioCapture from "../hooks/useAudioCapture";
import MicButton from "./MicButton";
import MicMeter from "./MicMeter";
import LiveTranscript from "./LiveTranscript";
import Button from "./Button";
import PasteTranscript, { linesFromText } from "./PasteTranscript";

function formatDuration(sec) {
  const m = Math.floor(sec / 60);
  const s = sec % 60;
  return `${m.toString().padStart(2, "0")}:${s.toString().padStart(2, "0")}`;
}

/**
 * NoteRecorder with batch audio processing.
 *
 * Captures audio locally in Linear PCM (16kHz, 16-bit, mono) WAV format.
 * No live transcription streams to the server during audio capture.
 * Audio is sent to Soniox only when the doctor clicks the transcription button.
 */
export default function NoteRecorder({
  session,
  incremental = false,
  generating,
  genError,
  onGenerate,
}) {
  const [micError, setMicError] = useState(null);
  const [batchLoading, setBatchLoading] = useState(false);
  const [batchError, setBatchError] = useState(null);
  const [transcript, setTranscript] = useState([]);
  const [hasNewSpeech, setHasNewSpeech] = useState(false);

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
  } = useAudioCapture();

  useEffect(() => clearRecording, [clearRecording]);

  const handleStart = async () => {
    setMicError(null);
    setBatchError(null);
    try {
      await start();
      setHasNewSpeech(true);
    } catch (e) {
      console.error("Microphone failed:", e);
      setMicError(
        e?.name === "NotAllowedError"
          ? "Microphone access was blocked. Allow it in your browser and try again."
          : "No microphone was found. Connect one and try again."
      );
    }
  };

  const handleMicClick = () => {
    if (!isRecording) return handleStart();
    if (isPaused) {
      resume();
    } else {
      pause();
    }
  };

  const handleStop = () => {
    stop();
  };

  const handleBatchTranscribe = async () => {
    if (isRecording) {
      handleStop();
    }
    setBatchLoading(true);
    setBatchError(null);
    try {
      const blob = getRecordedBlob();
      if (!blob || !blob.size) {
        throw new Error("No recorded audio available to transcribe.");
      }
      const result = await batchTranscribe(session.id, blob);
      const lines = result.transcript ?? [];
      setTranscript(lines);
      setHasNewSpeech(true);
      return lines;
    } catch (e) {
      console.error("Batch transcribe failed:", e);
      setBatchError(e.message || "Failed to transcribe audio with Soniox.");
      return null;
    } finally {
      setBatchLoading(false);
    }
  };

  const update = async (options) => {
    if (isRecording) {
      handleStop();
    }

    // If audio was recorded but not transcribed yet, transcribe it with Soniox first
    if (!options?.pasted && hasRecording && !transcript.length) {
      const lines = await handleBatchTranscribe();
      if (!lines || !lines.length) return false;
    }

    const ok = await onGenerate(options);
    if (ok) {
      setHasNewSpeech(false);
      if (incremental) {
        clearRecording();
        setTranscript([]);
      } else if (options?.pasted) {
        setTranscript(linesFromText(options.pasted));
      }
    }
    return ok;
  };

  const busy = generating || batchLoading;
  const emptyTranscript = genError === "Transcript is empty";
  const action = incremental ? "Update note" : "Generate note";
  const actionBusy = incremental ? "Updating…" : "Generating…";
  const hasTranscribedSpeech = transcript.length > 0;

  const status = isPaused ? (
    <span className="text-amber-600 font-medium">Paused ({formatDuration(recordingDuration)})</span>
  ) : isRecording ? (
    <span className="text-emerald-600 font-medium">● Recording ({formatDuration(recordingDuration)})</span>
  ) : hasRecording && !hasTranscribedSpeech ? (
    <span className="text-indigo-600 font-medium">Audio ready ({formatDuration(recordingDuration)})</span>
  ) : hasTranscribedSpeech ? (
    <span className="text-gray-600 font-medium">{transcript.length} lines transcribed</span>
  ) : (
    <span className="text-gray-400">Ready to record</span>
  );

  const active = isRecording || hasRecording || hasTranscribedSpeech;
  const move = "transition-[top,transform] duration-500 ease-out motion-reduce:transition-none";

  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="relative min-h-0 flex-1 overflow-hidden">
        <div
          className={`absolute left-1/2 flex w-full flex-col items-center ${move}`}
          style={{
            top: active ? "18px" : "50%",
            transform: active ? "translate(-50%, 0)" : "translate(-50%, -50%)",
          }}
        >
          <div className="flex items-center gap-2">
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

          {/* Stop button when recording */}
          {isRecording && (
            <button
              onClick={handleStop}
              title="Stop recording"
              className="mt-2 flex items-center gap-1.5 rounded-full bg-red-600 px-3 py-1 text-xs font-semibold text-white shadow-sm hover:bg-red-700 active:scale-95 transition"
            >
              <span className="inline-block h-2 w-2 rounded-sm bg-white" />
              Stop recording
            </button>
          )}

          {/* Under-mic status */}
          <div className="mt-2 flex w-full max-w-[18rem] flex-col items-center gap-1">
            <div className="text-xs font-semibold">{status}</div>
            {audioWarning && (
              <p className="text-center text-xs font-medium text-amber-700">{audioWarning.message}</p>
            )}
            {micError && <p className="text-center text-sm text-amber-800">{micError}</p>}
            {!active && (
              <p className="mt-1 text-center text-[13px] leading-5 text-gray-500">
                {incremental
                  ? "Record what the junior doctor missed (16kHz WAV). When finished, transcribe with Soniox."
                  : "Record consultation locally (16kHz WAV). Audio will only be sent to Soniox when you click Transcribe."}
              </p>
            )}
          </div>

          {/* Batch Transcribe Button when audio is captured but not yet transcribed */}
          {hasRecording && !isRecording && !hasTranscribedSpeech && (
            <div className="mt-4 flex flex-col items-center gap-2">
              <button
                onClick={handleBatchTranscribe}
                disabled={busy}
                className="flex items-center gap-2 rounded-lg bg-indigo-600 px-4 py-2 text-sm font-semibold text-white shadow hover:bg-indigo-700 active:scale-95 transition disabled:opacity-50"
              >
                {batchLoading ? (
                  <>
                    <svg className="h-4 w-4 animate-spin text-white" viewBox="0 0 24 24" fill="none">
                      <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4" />
                      <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8v8H4z" />
                    </svg>
                    Transcribing with Soniox…
                  </>
                ) : (
                  <>
                    <svg className="h-4 w-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2">
                      <path strokeLinecap="round" strokeLinejoin="round" d="M13 10V3L4 14h7v7l9-11h-7z" />
                    </svg>
                    Send to Soniox for Transcription
                  </>
                )}
              </button>
              <button
                onClick={() => {
                  clearRecording();
                  setTranscript([]);
                }}
                disabled={busy}
                className="text-xs text-gray-500 hover:text-red-600 underline"
              >
                Discard & re-record
              </button>
            </div>
          )}
        </div>

        {/* Transcribed Content View */}
        <div
          className={`absolute inset-x-0 top-1/2 -translate-y-1/2 transition-opacity duration-500 motion-reduce:transition-none ${
            hasTranscribedSpeech ? "opacity-100" : "pointer-events-none opacity-0"
          }`}
        >
          {hasTranscribedSpeech && (
            <div className="space-y-1">
              <LiveTranscript transcript={transcript} />
              <div className="text-center text-[11px] text-gray-400">
                Click text to switch between spoken language & English
              </div>
            </div>
          )}
        </div>
      </div>

      <div className="shrink-0 space-y-2 border-t border-[var(--border-card)] p-3">
        {batchError && <p className="text-sm text-red-700">{batchError}</p>}

        {genError && !busy && (
          <div className="border-l-4 border-red-600 bg-red-50 px-3 py-2 text-sm text-red-800">
            <p className="font-medium">
              {emptyTranscript
                ? (incremental ? "No speech was picked up" : "No speech was picked up")
                : (incremental ? "Couldn't update the note" : "Couldn't generate the note")}
            </p>
            {!emptyTranscript && <p className="mt-0.5">{genError}</p>}
            <p className="mt-0.5 text-xs text-red-600">Your 16kHz WAV recording is safe.</p>
            <button
              onClick={() => (emptyTranscript ? handleBatchTranscribe() : update())}
              className="mt-2 rounded-md bg-red-700 px-3 py-1.5 text-sm font-bold text-white hover:bg-red-800"
            >
              {emptyTranscript ? "Transcribe recording" : "Retry"}
            </button>
          </div>
        )}

        {/* Relative: the paste box opens upward from here */}
        <div className="relative flex w-full justify-end">
          {hasRecording && !hasTranscribedSpeech ? (
            <Button
              variant="primary"
              size="sm"
              className="rounded-r-none font-bold"
              onClick={handleBatchTranscribe}
              disabled={busy}
            >
              {batchLoading ? "Transcribing with Soniox…" : "Transcribe Audio (Soniox)"}
            </Button>
          ) : (
            <Button
              variant="success"
              size="sm"
              className="rounded-r-none"
              onClick={() => update()}
              disabled={(!hasNewSpeech && !transcript.length) || busy}
            >
              {generating || batchLoading ? actionBusy : action}
            </Button>
          )}

          <PasteTranscript
            onSubmit={(text) => update({ pasted: text })}
            disabled={isRecording || batchLoading}
            busy={generating}
            disabledReason={batchLoading ? "Transcribing the recording…" : "Stop recording to paste a transcript"}
          />
        </div>
      </div>
    </div>
  );
}
