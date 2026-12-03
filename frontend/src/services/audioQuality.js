/**
 * Watches microphone level and decides when to warn the user.
 *
 * Two separate problems, two thresholds:
 *   - no signal at all  -> mic muted, unplugged, or wrong device
 *   - signal but weak   -> mic too far away or covered
 *
 * A working mic in a silent room still picks up room tone (~0.005-0.02 after
 * AGC), so genuine silence and a dead mic are distinguishable.
 *
 * Decisions use PEAK over a rolling window, not the instantaneous value:
 * speech is bursty and dips to near zero between every word.
 */

export const THRESHOLD = {
  DEAD: 0.002,       // below this = no signal path at all
  QUIET: 0.02,       // below this = audible but too weak for good STT
  RECOVERED: 0.05,   // above this = healthy speech, clear any warning
};

export const TIMING = {
  DEAD_MS: 3000,      // sustained silence before "no input"
  WINDOW_MS: 10000,   // rolling peak window
  STARTUP_MS: 3000,   // grace period — mic and AGC need to settle
};

export const WARNING = {
  NO_INPUT: {
    code: "NO_INPUT",
    message: "No sound from the microphone. Check that it is connected and not muted.",
  },
  LOW_LEVEL: {
    code: "LOW_LEVEL",
    message: "Microphone is picking up very little. Move it closer to the patient.",
  },
};


export function createAudioQualityMonitor() {
  let startedAt = null;
  let deadSince = null;
  let samples = [];

  function reset() {
    startedAt = null;
    deadSince = null;
    samples = [];
  }

  /** Feed one RMS reading. Returns a warning object, or null when healthy. */
  function push(rms, now = performance.now()) {
    if (startedAt === null) startedAt = now;

    samples.push({ t: now, rms });
    while (samples.length && now - samples[0].t > TIMING.WINDOW_MS) {
      samples.shift();
    }

    if (now - startedAt < TIMING.STARTUP_MS) return null;

    if (rms < THRESHOLD.DEAD) {
      if (deadSince === null) deadSince = now;
    } else {
      deadSince = null;
    }

    const peak = samples.reduce((max, s) => (s.rms > max ? s.rms : max), 0);

    if (peak >= THRESHOLD.RECOVERED) return null;
    if (deadSince !== null && now - deadSince >= TIMING.DEAD_MS) return WARNING.NO_INPUT;
    if (peak < THRESHOLD.QUIET) return WARNING.LOW_LEVEL;

    return null;
  }

  return { push, reset };
}