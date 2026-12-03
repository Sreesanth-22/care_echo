import { useState, useEffect, useRef } from "react";

/**
 * Three slots, not a scroll window: the sentence before last, the latest
 * finished one, and whatever is still being said. Older sentences have receded
 * off the top — the full transcript stays in state and still goes to the LLM.
 *
 * The wheel walks back through the conversation one sentence at a time, and a
 * click flips between the spoken language and English.
 */
export default function LiveTranscript({ transcript, partial }) {
  const [lang, setLang] = useState("original");
  // Which sentence holds the bold slot. null = live (always the newest); a
  // number pins it to that index so the wheel can look back.
  const [anchor, setAnchor] = useState(null);
  const boxRef = useRef(null);
  const wheelRef = useRef(0);

  useEffect(() => {
    const box = boxRef.current;
    if (!box) return;

    const onWheel = (event) => {
      // Non-passive: the block doesn't overflow, so without this the page
      // scrolls instead of the transcript stepping.
      event.preventDefault();

      // Wheels fire a burst of small deltas — accumulate so one flick is one
      // sentence, not ten.
      wheelRef.current += event.deltaY;
      if (Math.abs(wheelRef.current) < 40) return;
      const direction = wheelRef.current < 0 ? -1 : 1;
      wheelRef.current = 0;

      setAnchor((current) => {
        const newest = transcript.length - 1;
        const next = (current ?? newest) + direction;
        if (next >= newest) return null;          // caught up — back to live
        return Math.max(next, 1);                 // slot 1 needs a predecessor
      });
    };

    box.addEventListener("wheel", onWheel, { passive: false });
    return () => box.removeEventListener("wheel", onWheel);
  }, [transcript.length]);

  const textOf = (line) => (lang === "translated" ? line?.translated : line?.original) || "";
  const focusIdx = anchor ?? transcript.length - 1;
  const latest = textOf(transcript[focusIdx]);
  const previous = textOf(transcript[focusIdx - 1]);
  // Bottom slot: what is still being said when live, the sentence that came
  // next when looking back.
  const trailing = anchor === null ? partial?.original : textOf(transcript[focusIdx + 1]);

  return (
    <div
      ref={boxRef}
      onClick={() => setLang((current) => (current === "original" ? "translated" : "original"))}
      onMouseLeave={() => setAnchor(null)}
      title="Click to switch between as spoken and English"
      className="w-full cursor-pointer px-5 text-center"
    >
      {/* Receding: was the bold line a moment ago, now small and grey. Keyed on
          the index so a new sentence remounts it and the animation replays. */}
      {previous && (
        <p
          key={`prev-${focusIdx}`}
          className="transcript-recede mb-[6px] line-clamp-2 text-[13px] leading-[19px] text-gray-400"
        >
          {previous}
        </p>
      )}

      {latest && (
        <p
          key={`latest-${focusIdx}`}
          className="transcript-arrive mb-[6px] line-clamp-4 text-[15px] font-semibold leading-[22px] text-gray-900"
        >
          {latest}
        </p>
      )}

      {trailing && (
        <p className="mb-[6px] line-clamp-3 text-[15px] leading-[22px] text-gray-400">{trailing}</p>
      )}

      {!latest && !trailing && <p className="text-[15px] text-gray-300">Listening…</p>}
    </div>
  );
}
