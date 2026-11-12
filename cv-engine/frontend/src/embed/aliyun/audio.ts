import type { MinnaAudioEvent } from '../../composables/useChat'

// SDK 1.1.4 drops empty PCM, so retain 20ms to carry the final marker.
export class AliyunAudioForwarder {
  private turn = -1
  private chunk = -1
  private tail = new Int16Array(0)
  private samples = 0
  private ended = false
  private send: (audio: Int16Array, final: boolean) => void
  constructor(send: (audio: Int16Array, final: boolean) => void) { this.send = send }
  accept(event: MinnaAudioEvent): void {
    if (event.turn_seq < this.turn) return
    if (event.cancelled) throw new Error('INTERRUPTED')
    if (event.turn_seq !== this.turn) {
      if (this.tail.length) throw new Error('UNFINISHED_TURN')
      this.turn = event.turn_seq; this.chunk = -1; this.samples = 0; this.ended = false
    }
    if (event.chunk_seq <= this.chunk) return
    if (this.ended || event.chunk_seq !== this.chunk + 1 || event.sample_rate !== 16000 || event.pcm.length > 256000) throw new Error('INVALID_AUDIO')
    const bytes = Uint8Array.from(atob(event.pcm), c => c.charCodeAt(0))
    if (bytes.length % 2) throw new Error('INVALID_PCM')
    this.samples += bytes.length / 2
    if (this.samples > 16000 * 60) throw new Error('TURN_AUDIO_LIMIT')
    const combined = new Int16Array(this.tail.length + bytes.length / 2)
    combined.set(this.tail); combined.set(new Int16Array(bytes.buffer), this.tail.length)
    this.chunk = event.chunk_seq
    if (event.final) {
      if (combined.length) this.send(combined, true)
      this.tail = new Int16Array(0); this.ended = true
    } else {
      const split = Math.max(0, combined.length - 320)
      if (split) this.send(combined.slice(0, split), false)
      this.tail = combined.slice(split)
    }
  }
}
