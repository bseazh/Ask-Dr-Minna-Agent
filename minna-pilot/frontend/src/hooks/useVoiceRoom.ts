import { Room, RoomEvent, type RemoteTrack } from "livekit-client";
import { useCallback, useMemo, useRef } from "react";

export interface VoiceRoomGrant {
  url: string;
  token: string;
  roomName: string;
}

interface VoiceRoomCallbacks {
  onReady: () => void;
  onAsrFinal: (text: string) => void;
  onAsrInterim: (text: string) => void;
  onSpeakDone: (text: string) => void;
  onClosed: (message?: string) => void;
  onWarning: (message: string) => void;
}

export type ConversationLanguage = "zh" | "en" | "yue";

const CONNECT_TIMEOUT_MS = 20_000;

export function useVoiceRoom(callbacks: VoiceRoomCallbacks) {
  const roomRef = useRef<Room | null>(null);
  const callbacksRef = useRef(callbacks);
  callbacksRef.current = callbacks;
  const pendingSayRef = useRef<{
    fingerprint: string;
    resolve: () => void;
    timeout: number;
  } | null>(null);

  const fingerprint = (text: string) => text.toLowerCase().replace(/\s+/g, " ").trim();

  const connect = useCallback(
    async (grant: VoiceRoomGrant, videoElementId: string) => {
      const videoElement = document.getElementById(videoElementId);
      if (!(videoElement instanceof HTMLVideoElement)) {
        const message = `Voice video target #${videoElementId} is not mounted`;
        callbacksRef.current.onClosed(message);
        throw new Error(message);
      }

      const room = new Room({
        adaptiveStream: false,
        dynacast: false,
        audioCaptureDefaults: { echoCancellation: true, noiseSuppression: true },
      });
      roomRef.current = room;

      room.on(RoomEvent.TrackSubscribed, (track: RemoteTrack) => {
        if (track.kind === "video") {
          const element = document.getElementById(videoElementId);
          if (element instanceof HTMLVideoElement) {
            track.attach(element);
            callbacksRef.current.onReady();
          }
        } else if (track.kind === "audio") {
          // Creates a detached audio element that autoplays the avatar voice.
          track.attach();
        }
      });

      room.on(RoomEvent.DataReceived, (_payload: Uint8Array, _participant) => {
        // Handled in the decode listener below; LiveKit re-fires per payload.
      });

      room.on(
        RoomEvent.DataReceived,
        (payload: Uint8Array) => {
          let message: Record<string, unknown>;
          try {
            message = JSON.parse(
              new TextDecoder().decode(payload),
            ) as Record<string, unknown>;
          } catch {
            return;
          }
          const type = message.type;
          const text = typeof message.text === "string" ? message.text : "";
          if (type === "asr_final" && text) {
            callbacksRef.current.onAsrFinal(text);
          } else if (type === "asr_interim" && text) {
            callbacksRef.current.onAsrInterim(text);
          } else if (type === "say_done") {
            const pending = pendingSayRef.current;
            if (pending && pending.fingerprint === fingerprint(text)) {
              window.clearTimeout(pending.timeout);
              pendingSayRef.current = null;
              pending.resolve();
              callbacksRef.current.onSpeakDone(text);
            } else if (!pending) {
              callbacksRef.current.onSpeakDone(text);
            }
          }
        },
      );

      room.on(RoomEvent.Disconnected, () => {
        callbacksRef.current.onClosed();
      });

      const connectTimeout = window.setTimeout(
        () => callbacksRef.current.onWarning("voice-room-connect-timeout"),
        CONNECT_TIMEOUT_MS,
      );
      try {
        await room.connect(grant.url, grant.token);
        window.clearTimeout(connectTimeout);
      } catch (caught) {
        window.clearTimeout(connectTimeout);
        roomRef.current = null;
        const reason = caught instanceof Error ? caught.message : "unknown";
        console.error("[voice-room] connect failed", { reason });
        callbacksRef.current.onClosed(`The voice room could not connect: ${reason}`);
        throw new Error("Voice room connection failed", { cause: caught });
      }
      // Microphone is optional: without it the parent types while the avatar
      // still speaks. A denial must not tear down the live avatar connection.
      try {
        await room.localParticipant.setMicrophoneEnabled(true);
      } catch {
        callbacksRef.current.onWarning(
          "Microphone access was not available. You can continue by typing.",
        );
      }
    },
    [],
  );

  const say = useCallback(
    (text: string, language: ConversationLanguage) =>
      new Promise<void>((resolve) => {
        const room = roomRef.current;
        if (!room || room.state !== "connected") {
          resolve();
          return;
        }
        if (pendingSayRef.current) {
          window.clearTimeout(pendingSayRef.current.timeout);
          pendingSayRef.current.resolve();
        }
        const fingerprintValue = fingerprint(text);
        const timeout = window.setTimeout(() => {
          // The page-level speech timeout drives the fallback; this just
          // unblocks the promise so the flow never hangs on a lost message.
          if (pendingSayRef.current?.fingerprint === fingerprintValue) {
            pendingSayRef.current = null;
            resolve();
          }
        }, 60_000);
        pendingSayRef.current = { fingerprint: fingerprintValue, resolve, timeout };
        const encoder = new TextEncoder();
        room.localParticipant.publishData(
          encoder.encode(JSON.stringify({ type: "say", text, language })),
          { reliable: true },
        );
      }),
    [],
  );

  const setMic = useCallback((on: boolean) => {
    const room = roomRef.current;
    if (!room?.localParticipant) return false;
    void room.localParticipant.setMicrophoneEnabled(on);
    return true;
  }, []);

  const interrupt = useCallback(() => {
    const room = roomRef.current;
    if (!room || room.state !== "connected") return;
    room.localParticipant.publishData(
      new TextEncoder().encode(JSON.stringify({ type: "interrupt" })),
      { reliable: true },
    );
  }, []);

  const disconnect = useCallback(async () => {
    const room = roomRef.current;
    roomRef.current = null;
    if (pendingSayRef.current) {
      window.clearTimeout(pendingSayRef.current.timeout);
      pendingSayRef.current = null;
    }
    if (room) {
      await room.disconnect().catch(() => undefined);
    }
  }, []);

  return useMemo(
    () => ({ connect, disconnect, interrupt, say, setMic }),
    [connect, disconnect, interrupt, say, setMic],
  );
}
