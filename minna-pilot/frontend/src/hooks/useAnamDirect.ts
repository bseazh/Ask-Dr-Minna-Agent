import {
  createClient,
  type AnamClient,
} from "@anam-ai/js-sdk";
import { useCallback, useMemo, useRef } from "react";

import { api } from "../lib/api";
import type { ConversationLanguage } from "../lib/types";

interface AnamDirectCallbacks {
  onReady: () => void;
  onUserTranscript: (text: string) => void;
  onClosed: (message?: string) => void;
  onWarning: (message: string) => void;
}

// Browser-direct variant:
//   video/lips  → Anam engine via JS SDK (single hop)
//   speech OUT  → MiniMax PCM (prefetched, paced feed → Anam renders lips)
//   speech IN   → our own mic capture → backend WS relay → DashScope ASR
//                 (same 百炼 ASR as the SFU version; zh/yue proven)
// Anam's built-in input is permanently disabled: its STT is an English tier
// and it went mute after the first spoken reply — both fixed by taking ASR
// fully in-house.
const CHUNK_BYTES = 6400; // 200ms of 16k s16 mono
const FEED_INTERVAL_MS = 200;
const SPEECH_TIMEOUT_MS = 45_000;

const WORKLET_SRC = `
class PcmTapper extends AudioWorkletProcessor {
  constructor() {
    super();
    this.decie = 0;
    this.acc = new Float32Array(1600); // 100ms @16k after 3:1 decimation
    this.accLen = 0;
  }
  process(inputs) {
    const ch = inputs[0] && inputs[0][0];
    if (!ch) return true;
    for (let i = 0; i < ch.length; i++) {
      if (this.decie % 3 === 0 && this.accLen < 1600) {
        this.acc[this.accLen++] = ch[i];
      }
      this.decie = (this.decie + 1) % 3;
      if (this.accLen === 1600) {
        const pcm = new Int16Array(1600);
        for (let j = 0; j < 1600; j++) {
          const s = Math.max(-1, Math.min(1, this.acc[j]));
          pcm[j] = s < 0 ? s * 0x8000 : s * 0x7fff;
        }
        this.port.postMessage(pcm.buffer, [pcm.buffer]);
        this.accLen = 0;
      }
    }
    return true;
  }
}
registerProcessor("pcm-tapper", PcmTapper);
`;

function base64ToBytes(base64: string): Uint8Array {
  const binary = window.atob(base64);
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i += 1) bytes[i] = binary.charCodeAt(i);
  return bytes;
}

function bytesToBase64(bytes: Uint8Array): string {
  let binary = "";
  const step = 0x8000;
  for (let i = 0; i < bytes.length; i += step) {
    binary += String.fromCharCode(...bytes.subarray(i, i + step));
  }
  return window.btoa(binary);
}

export function useAnamDirect(callbacks: AnamDirectCallbacks) {
  const clientRef = useRef<AnamClient | null>(null);
  const streamRef = useRef<{
    sendAudioChunk: (base64: string) => void;
    endSequence: () => void;
  } | null>(null);
  const feedTimerRef = useRef<number | null>(null);
  const speakingRef = useRef(false);
  const micRef = useRef<{
    ws: WebSocket;
    ctx: AudioContext;
    stop: () => void;
  } | null>(null);
  const micGateRef = useRef(false);
  const callbacksRef = useRef(callbacks);
  callbacksRef.current = callbacks;

  const clearFeed = useCallback(() => {
    if (feedTimerRef.current !== null) {
      window.clearInterval(feedTimerRef.current);
      feedTimerRef.current = null;
    }
  }, []);

  const connect = useCallback(
    async (sessionToken: string, videoElementId: string) => {
      const videoElement = document.getElementById(videoElementId);
      if (!(videoElement instanceof HTMLVideoElement)) {
        throw new Error(`Voice video target #${videoElementId} is not mounted`);
      }
      const client = createClient(sessionToken, { disableInputAudio: true });
      clientRef.current = client;
      // Resolves once the WebRTC session (video + output audio) is live.
      await client.streamToVideoElement(videoElementId);
      const stream = client.createAgentAudioInputStream({
        encoding: "pcm_s16le",
        sampleRate: 16000,
        channels: 1,
      });
      streamRef.current = stream;
      callbacksRef.current.onReady();
    },
    [],
  );

  const speak = useCallback(
    (text: string, language: ConversationLanguage) =>
      new Promise<void>((resolve) => {
        const stream = streamRef.current;
        const client = clientRef.current;
        if (!stream || !client) {
          resolve();
          return;
        }
        let settled = false;
        const finish = () => {
          clearFeed();
          speakingRef.current = false;
          micGateRef.current = false;
          if (!settled) {
            settled = true;
            resolve();
          }
        };
        (async () => {
          try {
            speakingRef.current = true;
            micGateRef.current = true; // ASR feeder pauses while avatar talks
            const { audio } = await api.voiceTts(text, language);
            const bytes = base64ToBytes(audio);
            const chunks: Uint8Array[] = [];
            for (let off = 0; off < bytes.length; off += CHUNK_BYTES) {
              chunks.push(bytes.subarray(off, Math.min(off + CHUNK_BYTES, bytes.length)));
            }
            if (!chunks.length) {
              finish();
              return;
            }
            let index = 0;
            const timeout = window.setTimeout(finish, SPEECH_TIMEOUT_MS);
            feedTimerRef.current = window.setInterval(() => {
              if (index >= chunks.length) {
                window.clearTimeout(timeout);
                try {
                  stream.endSequence();
                } catch {
                  // The engine may have already flushed the sequence.
                }
                finish();
                return;
              }
              try {
                stream.sendAudioChunk(bytesToBase64(chunks[index]));
                index += 1;
              } catch (e) {
                window.clearTimeout(timeout);
                console.error("[anam-direct] feed failed", e);
                finish();
              }
            }, FEED_INTERVAL_MS);
          } catch (e) {
            console.error("[anam-direct] speak failed", e);
            finish();
          }
        })();
      }),
    [clearFeed],
  );

  const interrupt = useCallback(() => {
    const client = clientRef.current;
    clearFeed();
    speakingRef.current = false;
    micGateRef.current = false;
    try {
      client?.interruptPersona();
      streamRef.current?.endSequence();
    } catch {
      // Interrupting before the stream exists is fine.
    }
  }, [clearFeed]);

  const startMic = useCallback(() => {
    if (micRef.current) return true;
    let ws: WebSocket;
    try {
      const proto = location.protocol === "https:" ? "wss" : "ws";
      const base = import.meta.env.BASE_URL.replace(/\/$/, "");
      ws = new WebSocket(`${proto}://${location.host}${base}/api/voice/asr`);
    } catch {
      return false;
    }
    let opened = false;
    let micStream: MediaStream | null = null;
    let audioCtx: AudioContext | null = null;
    ws.binaryType = "arraybuffer";
    ws.onopen = () => {
      opened = true;
    };
    ws.onmessage = (ev) => {
      try {
        const payload = JSON.parse(String(ev.data)) as { type: string; text?: string };
        const text = (payload.text || "").trim();
        if (payload.type === "asr_final" && text) {
          if (speakingRef.current || micGateRef.current) return;
          callbacksRef.current.onUserTranscript(text);
        }
      } catch {
        // Non-JSON control frame; ignore.
      }
    };
    ws.onerror = () => {
      if (!opened) {
        callbacksRef.current.onWarning("语音识别通道连接失败，可改用打字。");
      }
    };
    (async () => {
      try {
        micStream = await navigator.mediaDevices.getUserMedia({
          audio: { echoCancellation: true, noiseSuppression: true },
        });
        audioCtx = new AudioContext();
        await audioCtx.audioWorklet.addModule(
          URL.createObjectURL(new Blob([WORKLET_SRC], { type: "application/javascript" })),
        );
        const source = audioCtx.createMediaStreamSource(micStream);
        const node = new AudioWorkletNode(audioCtx, "pcm-tapper");
        const zeroGain = audioCtx.createGain();
        zeroGain.gain.value = 0;
        source.connect(node);
        node.connect(zeroGain);
        zeroGain.connect(audioCtx.destination);
        node.port.onmessage = (e) => {
          if (!opened || micGateRef.current || speakingRef.current) return;
          if (ws.readyState === WebSocket.OPEN) {
            ws.send(e.data as ArrayBuffer);
          }
        };
        micRef.current = {
          ws,
          ctx: audioCtx,
          stop: () => {
            micStream?.getTracks().forEach((t) => t.stop());
            void audioCtx?.close();
          },
        };
      } catch (e) {
        console.error("[anam-direct] mic unavailable", e);
        callbacksRef.current.onWarning(
          "Microphone access was not available. You can continue by typing.",
        );
        ws.close();
      }
    })();
    return true;
  }, []);

  const setMic = useCallback((on: boolean) => {
    if (on) {
      const started = startMic();
      micGateRef.current = false;
      return started;
    }
    micGateRef.current = true;
    return true;
  }, [startMic]);

  const stopMic = useCallback(() => {
    micRef.current?.stop();
    micRef.current = null;
  }, []);

  const disconnect = useCallback(async () => {
    clearFeed();
    stopMic();
    const client = clientRef.current;
    clientRef.current = null;
    streamRef.current = null;
    if (client) {
      try {
        const stop = client.stopStreaming?.();
        if (stop && typeof stop.then === "function") await stop;
      } catch {
        // Already closed.
      }
    }
  }, [clearFeed, stopMic]);

  return useMemo(
    () => ({ connect, disconnect, interrupt, say: speak, setMic, stopMic }),
    [connect, disconnect, interrupt, speak, setMic, stopMic],
  );
}
