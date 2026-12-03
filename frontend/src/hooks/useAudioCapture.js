import { useState, useRef, useCallback, useEffect } from "react";
import { openMicrophone, connectDenoiseChain, SAMPLE_RATE } from "../services/noiseReduction";
import { createAudioQualityMonitor } from "../services/audioQuality";

function writeAsciiString(view, offset, string) {
  for (let i = 0; i < string.length; i++) {
    view.setUint8(offset + i, string.charCodeAt(i));
  }
}

/**
 * Encodes an array of Int16Array PCM chunks into a standard RIFF/WAVE container.
 * Format: Linear PCM (pcm_s16le), 16000 Hz, 16-bit depth, mono.
 */
export function encodeWav(pcmChunks, sampleRate = SAMPLE_RATE) {
  let totalSamples = 0;
  for (const chunk of pcmChunks) {
    totalSamples += chunk.length;
  }
  const dataSize = totalSamples * 2;
  const buffer = new ArrayBuffer(44 + dataSize);
  const view = new DataView(buffer);

  // 1. RIFF chunk descriptor
  writeAsciiString(view, 0, "RIFF");
  view.setUint32(4, 36 + dataSize, true); // ChunkSize: 36 + SubChunk2Size
  writeAsciiString(view, 8, "WAVE");

  // 2. "fmt " sub-chunk
  writeAsciiString(view, 12, "fmt ");
  view.setUint32(16, 16, true);             // Subchunk1Size: 16 for PCM
  view.setUint16(20, 1, true);              // AudioFormat: 1 = Linear PCM
  view.setUint16(22, 1, true);              // NumChannels: 1 = Mono
  view.setUint32(24, sampleRate, true);     // SampleRate: 16000
  view.setUint32(28, sampleRate * 1 * 2, true); // ByteRate: SampleRate * NumChannels * BitsPerSample/8 = 32000
  view.setUint16(32, 2, true);              // BlockAlign: NumChannels * BitsPerSample/8 = 2
  view.setUint16(34, 16, true);             // BitsPerSample: 16

  // 3. "data" sub-chunk
  writeAsciiString(view, 36, "data");
  view.setUint32(40, dataSize, true);       // Subchunk2Size: number of bytes in data

  // Write PCM samples (little-endian)
  let offset = 44;
  for (const chunk of pcmChunks) {
    const bytes = new Uint8Array(chunk.buffer, chunk.byteOffset, chunk.byteLength);
    new Uint8Array(buffer, offset, bytes.length).set(bytes);
    offset += bytes.length;
  }

  return new Blob([buffer], { type: "audio/wav" });
}

export default function useAudioCapture(onAudioBuffer) {
  const [isRecording, setIsRecording] = useState(false);
  const [isPaused, setIsPaused] = useState(false);
  const [audioWarning, setAudioWarning] = useState(null);
  const [rmsLevel, setRmsLevel] = useState(0);
  const [recordingDuration, setRecordingDuration] = useState(0);
  const [hasRecording, setHasRecording] = useState(false);

  const streamRef = useRef(null);
  const contextRef = useRef(null);
  const workletRef = useRef(null);
  const pcmChunksRef = useRef([]);
  const monitorRef = useRef(createAudioQualityMonitor());
  const pausedRef = useRef(false);
  const timerRef = useRef(null);

  // Timer tick for recording duration
  useEffect(() => {
    if (isRecording && !isPaused) {
      timerRef.current = setInterval(() => {
        setRecordingDuration((sec) => sec + 1);
      }, 1000);
    } else {
      if (timerRef.current) clearInterval(timerRef.current);
    }
    return () => {
      if (timerRef.current) clearInterval(timerRef.current);
    };
  }, [isRecording, isPaused]);

  const start = useCallback(async () => {
    const { stream, settings } = await openMicrophone();
    streamRef.current = stream;
    console.info("[audio] applied mic settings:", settings);

    const context = new AudioContext({ sampleRate: SAMPLE_RATE });
    contextRef.current = context;

    await context.audioWorklet.addModule("/audio-processor.js");
    if (context.state === "suspended") {
      await context.resume();
    }
    const workletNode = new AudioWorkletNode(context, "audio-processor");
    workletRef.current = workletNode;

    monitorRef.current.reset();
    pausedRef.current = false;
    setIsPaused(false);
    setRecordingDuration(0);

    pcmChunksRef.current = [];

    workletNode.port.onmessage = (event) => {
      const { pcm, rms } = event.data;
      if (!pausedRef.current && pcm) {
        pcmChunksRef.current.push(new Int16Array(pcm));
        if (onAudioBuffer) onAudioBuffer(pcm);
      }
      setRmsLevel(rms);
      setAudioWarning(monitorRef.current.push(rms));
    };

    const source = context.createMediaStreamSource(stream);
    const denoised = connectDenoiseChain(context, source);
    denoised.connect(workletNode);

    setIsRecording(true);
    setHasRecording(false);
  }, [onAudioBuffer]);

  const pause = useCallback(() => {
    pausedRef.current = true;
    setIsPaused(true);
  }, []);

  const resume = useCallback(() => {
    pausedRef.current = false;
    setIsPaused(false);
  }, []);

  const stop = useCallback(() => {
    workletRef.current?.disconnect();
    contextRef.current?.close();
    streamRef.current?.getTracks().forEach((t) => t.stop());
    pausedRef.current = false;
    setIsPaused(false);
    setIsRecording(false);
    setAudioWarning(null);
    setRmsLevel(0);
    if (pcmChunksRef.current.length > 0) {
      setHasRecording(true);
    }
  }, []);

  const clearRecording = useCallback(() => {
    pcmChunksRef.current = [];
    setRecordingDuration(0);
    setHasRecording(false);
  }, []);

  const getRecordedBlob = useCallback(() => {
    if (!pcmChunksRef.current.length) {
      return new Blob([], { type: "audio/wav" });
    }
    return encodeWav(pcmChunksRef.current, SAMPLE_RATE);
  }, []);

  return {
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
  };
}
