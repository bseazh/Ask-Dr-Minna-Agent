import {
  AnamEvent,
  MessageRole,
  createClient,
  type AnamClient,
  type MessageStreamEvent,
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

// The whole utterance is synthesized before playback starts, then fed into the
// Anam engine at real-time pace. Constant server->browser->Anam feed rhythm is
// what keeps lip-sync aligned; buffering the full audio makes that rhythm
// immune to network jitter.
const CHUNK_BYTES = 6400; // 200ms of 16k s16 mono
const FEED_INTERVAL_MS = 200;
const SPEECH_TIMEOUT_MS = 45_000;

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
      const client = createClient(sessionToken);
      clientRef.current = client;

      client.addListener(
        AnamEvent.MESSAGE_STREAM_EVENT_RECEIVED,
        (event: MessageStreamEvent) => {
          if (event.role === MessageRole.USER && event.endOfSpeech) {
            const clean = event.content.trim();
            if (clean) callbacksRef.current.onUserTranscript(clean);
          }
        },
      );
      client.addListener(AnamEvent.MIC_PERMISSION_DENIED, () => {
        callbacksRef.current.onWarning(
          "Microphone access was not available. You can continue by typing.",
        );
      });
      client.addListener(AnamEvent.CONNECTION_CLOSED, () => {
        callbacksRef.current.onClosed();
      });

      // Resolves once the WebRTC session is live and mic consent is settled.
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
          if (!settled) {
            settled = true;
            resolve();
          }
        };
        (async () => {
          try {
            client.muteInputAudio();
            speakingRef.current = true;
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

  const setMic = useCallback((on: boolean) => {
    const client = clientRef.current;
    if (!client) return false;
    try {
      if (on) client.unmuteInputAudio();
      else client.muteInputAudio();
      return true;
    } catch {
      return false;
    }
  }, []);

  const interrupt = useCallback(() => {
    const client = clientRef.current;
    clearFeed();
    speakingRef.current = false;
    try {
      client?.interruptPersona();
      streamRef.current?.endSequence();
    } catch {
      // Interrupting before the stream exists is fine.
    }
  }, [clearFeed]);

  const disconnect = useCallback(async () => {
    clearFeed();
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
  }, [clearFeed]);

  return useMemo(
    () => ({ connect, disconnect, interrupt, say: speak, setMic }),
    [connect, disconnect, interrupt, speak, setMic],
  );
}
