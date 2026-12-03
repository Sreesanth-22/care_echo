/**
 * Live level arcs beside the mic button — concentric rings that light up as the
 * voice gets louder, mirrored so a pair radiates out of the button.
 *
 * Why it doesn't use React state: rms updates ~30x a second, and re-rendering
 * this on every sample would re-render the whole recording page (transcript
 * included). Instead the newest value is parked in a ref by the render pass,
 * and a requestAnimationFrame loop writes stroke and opacity straight to the
 * DOM. React renders this component once per mount.
 */

import { useEffect, useRef } from "react";
import { THRESHOLD } from "../services/audioQuality";

const ARCS = 3;
const HEIGHT = 72;         // px, tall enough for the outermost ring
const RADII = [14, 26, 38];
const SPREAD = 0.72;       // how much of each circle the arc covers
const CEILING = 0.25;      // rms that lights every ring (matches MicButton)
const LOUD = 0.3;
const PAUSED_LEVEL = 0.14; // frozen band so paused reads as held, not stopped
const IDLE_OPACITY = 0.14; // rings never vanish entirely
const FPS_MS = 50;

// Tokens resolved once per mount: getComputedStyle forces a style recalc, and
// this loop runs 20x a second.
function readPalette() {
  const css = getComputedStyle(document.documentElement);
  const read = (name) => css.getPropertyValue(name).trim();
  return {
    quiet: read("--warning"),
    loud: read("--danger"),
    good: read("--success"),
    idle: read("--text-tertiary"),
  };
}

function colorFor(rms, palette) {
  if (rms < THRESHOLD.QUIET) return palette.quiet;
  if (rms > LOUD) return palette.loud;
  return palette.good;
}

// Arc bulging away from the mic: starts above the centre, sweeps out and back.
function arcPath(radius) {
  const mid = HEIGHT / 2;
  const reach = radius * SPREAD;
  return `M 2 ${mid - reach} A ${radius} ${radius} 0 0 1 2 ${mid + reach}`;
}

export default function MicMeter({ rms = 0, isRecording = false, isPaused = false, side = "right" }) {
  const arcsRef = useRef([]);
  const stateRef = useRef({ rms: 0, isRecording: false, isPaused: false });

  // Latest props, without re-subscribing the animation loop.
  stateRef.current = { rms, isRecording, isPaused };

  useEffect(() => {
    const palette = readPalette();
    let frame;
    let last = 0;

    const tick = (now) => {
      frame = requestAnimationFrame(tick);
      if (now - last < FPS_MS) return;
      last = now;

      const { rms: level, isRecording: live, isPaused: held } = stateRef.current;
      const amplitude = !live
        ? 0
        : held
        ? PAUSED_LEVEL
        : Math.min(1, Math.sqrt(level / CEILING));   // rms is perceptually compressed
      const color = live && !held ? colorFor(level, palette) : palette.idle;

      arcsRef.current.forEach((arc, i) => {
        if (!arc) return;
        // Each ring owns a band of the range, so loudness reads as reach:
        // quiet lights the inner ring only, loud lights all three.
        const band = i / ARCS;
        const lit = Math.min(1, Math.max(0, (amplitude - band) * ARCS));
        arc.style.opacity = (IDLE_OPACITY + (1 - IDLE_OPACITY) * lit).toFixed(2);
        arc.setAttribute("stroke", color);
      });
    };

    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, [side]);

  const width = RADII[RADII.length - 1] + 6;

  return (
    <svg
      aria-hidden="true"
      className="shrink-0"
      width={width}
      height={HEIGHT}
      viewBox={`0 0 ${width} ${HEIGHT}`}
      // Mirrored rather than re-drawn: the same paths, flipped, so both sides
      // are guaranteed identical.
      style={side === "left" ? { transform: "scaleX(-1)" } : undefined}
    >
      {RADII.map((radius, i) => (
        <path
          key={radius}
          ref={(el) => (arcsRef.current[i] = el)}
          d={arcPath(radius)}
          fill="none"
          strokeWidth="3.5"
          strokeLinecap="round"
          stroke="var(--text-tertiary)"
          style={{ opacity: IDLE_OPACITY, transition: "opacity 120ms linear" }}
        />
      ))}
    </svg>
  );
}
