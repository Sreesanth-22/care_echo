/**
 * Noise reduction for microphone input.
 *
 * Two stages:
 *   1. Browser-native suppression via getUserMedia constraints. This does the
 *      heavy lifting — Chrome and Edge ship a speech-tuned suppressor.
 *   2. A high-pass filter in the Web Audio graph, to cut room rumble, AC hum
 *      and desk thumps below the speech band. The browser suppressor targets
 *      steady broadband hiss and leaves low-frequency rumble alone.
 */

export const SAMPLE_RATE = 16000;
export const HIGHPASS_HZ = 85;
export const LOWPASS_HZ = 7200;


export function getAudioConstraints() {
  return {
    audio: {
      channelCount: 1,
      sampleRate: SAMPLE_RATE,
      noiseSuppression: true,
      echoCancellation: true,
      autoGainControl: true,
    },
  };
}


export async function openMicrophone() {
  const stream = await navigator.mediaDevices.getUserMedia(getAudioConstraints());
  return { stream, settings: getAppliedSettings(stream) };
}


/**
 * What the browser actually granted. Unsupported constraints are ignored
 * silently, so never assume the request was honoured — log this.
 */
export function getAppliedSettings(stream) {
  const track = stream.getAudioTracks()[0];
  if (!track) return null;

  const s = track.getSettings();
  return {
    sampleRate: s.sampleRate,
    channelCount: s.channelCount,
    noiseSuppression: s.noiseSuppression ?? false,
    echoCancellation: s.echoCancellation ?? false,
    autoGainControl: s.autoGainControl ?? false,
  };
}


/**
 * Insert the filter chain after `sourceNode`. Returns the last node in the
 * chain — connect that to the worklet, not the source.
 */
export function connectDenoiseChain(context, sourceNode) {
  // 1. High-pass at 85 Hz cuts room rumble, AC hum, and desk thumps
  const highpass = context.createBiquadFilter();
  highpass.type = "highpass";
  highpass.frequency.value = HIGHPASS_HZ;
  highpass.Q.value = 0.707;   // Butterworth — flat passband, no resonant bump

  // 2. Low-pass at 7.2 kHz attenuates out-of-band hiss & distant ambient chatter (FR-30)
  const lowpass = context.createBiquadFilter();
  lowpass.type = "lowpass";
  lowpass.frequency.value = LOWPASS_HZ;
  lowpass.Q.value = 0.707;

  // 3. Gentle near-field dynamics leveling so close consultation speech stays clear
  const compressor = context.createDynamicsCompressor();
  compressor.threshold.value = -28;
  compressor.knee.value = 18;
  compressor.ratio.value = 3;
  compressor.attack.value = 0.005;
  compressor.release.value = 0.15;

  sourceNode.connect(highpass);
  highpass.connect(lowpass);
  lowpass.connect(compressor);
  return compressor;
}