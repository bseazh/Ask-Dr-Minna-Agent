// Capture 80 ms PCM16 frames. AudioContext runs at the required 16 kHz.
class PCM16Capture extends AudioWorkletProcessor {
  constructor() { super(); this.frame = new Int16Array(1280); this.offset = 0 }
  process(inputs) {
    const samples = inputs[0]?.[0]
    if (samples) for (const sample of samples) {
      this.frame[this.offset++] = Math.max(-32768, Math.min(32767, Math.round(sample * 32767)))
      if (this.offset === this.frame.length) {
        this.port.postMessage(this.frame.buffer, [this.frame.buffer])
        this.frame = new Int16Array(1280); this.offset = 0
      }
    }
    return true
  }
}
registerProcessor('minna-pcm16', PCM16Capture)
