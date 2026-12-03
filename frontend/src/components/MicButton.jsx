import { THRESHOLD } from "../services/audioQuality";

const CEILING = 0.25;        // RMS that fills the button completely
const LOUD = 0.30;           // above this, close to clipping
const PAUSED_LEVEL = 0.14;   // frozen band so paused ≠ stopped


export default function MicButton({ isRecording, isPaused = false, rms = 0, onToggle, compact = false }) {
  const live = isRecording && !isPaused;

  // sqrt curve — loudness is perceptual, so linear RMS barely moves at speech level
  const level = live
    ? Math.min(1, Math.sqrt(rms / CEILING))
    : isPaused ? PAUSED_LEVEL : 0;

  const fill = !live
    ? "var(--text-tertiary)"                              // grey — held, not listening
    : rms < THRESHOLD.QUIET ? "var(--warning-border-strong)"  // amber — too quiet
    : rms > LOUD ? "var(--danger-border-strong)"              // red — too loud
    : "var(--success-border)";                            // green — good

  // the label names what the NEXT click does
  const action = !isRecording
    ? "Start recording"
    : isPaused ? "Resume recording" : "Pause recording";

  return (
    <button
      onClick={onToggle}
      aria-label={action}
      title={action}
      className={
        "relative flex items-center justify-center overflow-hidden rounded-full transition " +
        // compact sits inside the transcript header; the full size is the
        // standalone control under the panel.
        (compact ? "h-20 w-20 " : "h-24 w-24 ") +
        (live
          ? `bg-gray-900 ring-emerald-200 ${compact ? "ring-2" : "ring-4"}`
          : isPaused
          ? `bg-gray-900 ring-gray-300 ${compact ? "ring-2" : "ring-4"}`
          : "bg-gray-800 hover:bg-gray-900")
      }
    >
      <span
        className="absolute inset-0 origin-bottom"
        style={{
          backgroundColor: fill,
          transform: `scaleY(${level})`,
          transition: "transform 120ms linear, background-color 200ms linear",
        }}
      />

      <svg
        width={compact ? 34 : 42} height={compact ? 34 : 42} viewBox="0 0 24 24"
        className="relative"
        fill="none" stroke="var(--text-on-brand)" strokeWidth="2" strokeLinecap="round"
        aria-hidden="true"
      >
        {!isRecording ? (
          <>
            <path d="M12 2a3 3 0 0 0-3 3v6a3 3 0 0 0 6 0V5a3 3 0 0 0-3-3z" />
            <path d="M19 10v1a7 7 0 0 1-14 0v-1" />
            <line x1="12" y1="19" x2="12" y2="22" />
          </>
        ) : isPaused ? (
          <path d="M7 4l12 8-12 8V4z" fill="var(--text-on-brand)" stroke="none" />
        ) : (
          <>
            <line x1="9" y1="5" x2="9" y2="19" />
            <line x1="15" y1="5" x2="15" y2="19" />
          </>
        )}
      </svg>
    </button>
  );
}