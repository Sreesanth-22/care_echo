class AudioProcessor extends AudioWorkletProcessor {
  constructor() {
    super();
    this.samplesPerBuffer = 4000; // 16000 Hz * 0.25s = 4000 samples = 250ms
    this.buffer = new Float32Array(this.samplesPerBuffer);
    this.idx = 0;
  }

  process(inputs) {
    const input = inputs[0]?.[0];
    if (!input) return true;

    for (let i = 0; i < input.length; i++) {
      this.buffer[this.idx++] = input[i];
      if (this.idx >= this.samplesPerBuffer) {
        const s16 = new Int16Array(this.samplesPerBuffer);
        let sum = 0;
        for (let j = 0; j < this.samplesPerBuffer; j++) {
          const s = Math.max(-1, Math.min(1, this.buffer[j]));
          sum += s * s;
          s16[j] = s < 0 ? s * 0x8000 : s * 0x7fff;
        }
        const rms = Math.sqrt(sum / this.samplesPerBuffer);

        this.port.postMessage({ pcm: s16.buffer, rms }, [s16.buffer]);
        this.idx = 0;
      }
    }

    return true;
  }
}

registerProcessor("audio-processor", AudioProcessor);
