import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import {
  ArrowIcon,
  EndIcon,
  KeyboardIcon,
  MicIcon,
  StopIcon,
} from "../components/Icons";
import { PersonaStage } from "../components/PersonaStage";
import { VoicePersonaStage } from "../components/VoicePersonaStage";
import { useVoiceRoom } from "../hooks/useVoiceRoom";
import { api } from "../lib/api";
import type {
  AvatarMode,
  ConversationLanguage,
  ConversationMessage,
  HybridStatus,
  RecommendedVideo,
  SessionConfig,
} from "../lib/types";

const OPENING_MESSAGE: Record<ConversationLanguage, string> = {
  en: "Hello, I’m here to listen. Tell me about one parenting moment you would like to think through.",
  zh: "你好，我在听。说说你想聊的一个育儿瞬间吧。",
  yue: "你好，我喺度听紧。讲下你想倾嘅一个育儿时刻啦。",
};

const LANGUAGE_CHOICES: { value: ConversationLanguage; label: string }[] = [
  { value: "zh", label: "国语" },
  { value: "en", label: "English" },
  { value: "yue", label: "粤语" },
];

const SPEECH_LANG_TAG: Record<ConversationLanguage, string> = {
  en: "en-US",
  zh: "zh-CN",
  yue: "zh-HK",
};
const VOICE_FALLBACK_NOTICE =
  "Live voice is unavailable. You can continue in text without losing this round.";
const TEMPORARY_VOICE_FALLBACK_NOTICE =
  "Live voice is temporarily unavailable. Please try again later or continue in text.";
const SPEECH_TIMEOUT_MS = 24_000;

type SpeechAction =
  | "listen"
  | "recommend"
  | "video"
  | "safety"
  | "no-match"
  | null;
type RecommendationReason = "context_ready" | "time_limit";

const voiceCopy: Partial<
  Record<HybridStatus, { eyebrow: string; title: string; body: string }>
> = {
  starting: {
    eyebrow: "Opening the conversation",
    title: "Preparing Dr. Minna…",
    body: "Your browser may ask for microphone access.",
  },
  "voice-ready": {
    eyebrow: "Your turn",
    title: "Share what is happening.",
    body: "Speak naturally. You can pause the microphone or type instead at any time.",
  },
  listening: {
    eyebrow: "Listening",
    title: "Take your time.",
    body: "Dr. Minna’s digital guide will respond after you finish speaking.",
  },
  thinking: {
    eyebrow: "Reflecting on what you shared",
    title: "Preparing a careful response…",
    body: "Each turn is checked before the digital human speaks.",
  },
  speaking: {
    eyebrow: "Dr. Minna is speaking",
    title: "A short response, then your turn.",
    body: "The digital human only acknowledges and asks focused questions.",
  },
  finding: {
    eyebrow: "Finding one approved video",
    title: "Looking for the closest fit…",
    body: "Only videos from Dr. Minna’s approved library are considered.",
  },
};

function normaliseSpeech(text: string) {
  return text
    .toLowerCase()
    .replace(/[^a-z0-9\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff]+/g, " ")
    .trim();
}

function voiceFallbackNotice(message?: string) {
  const reason = message?.toLowerCase() ?? "";
  const temporaryFailure = [
    "usage limit",
    "upgrade your plan",
    "too many requests",
    "capacity",
    "429",
  ].some((signal) => reason.includes(signal));
  return temporaryFailure
    ? TEMPORARY_VOICE_FALLBACK_NOTICE
    : VOICE_FALLBACK_NOTICE;
}

function messageId() {
  return crypto.randomUUID();
}

function speakInMockMode(
  text: string,
  language: ConversationLanguage,
  onEnd: () => void,
) {
  const synthesis = window.speechSynthesis;
  if (!synthesis) {
    window.setTimeout(onEnd, 700);
    return;
  }
  synthesis.cancel();
  const utterance = new SpeechSynthesisUtterance(text);
  utterance.lang = SPEECH_LANG_TAG[language] ?? "en-US";
  utterance.rate = 0.94;
  utterance.onend = onEnd;
  utterance.onerror = onEnd;
  synthesis.speak(utterance);
}

function formatCountdown(seconds: number) {
  const safe = Math.max(0, seconds);
  return `${Math.floor(safe / 60)}:${String(safe % 60).padStart(2, "0")}`;
}

export function ConversationPage() {
  const [status, setStatus] = useState<HybridStatus>("idle");
  const [selectedLanguage, setSelectedLanguage] =
    useState<ConversationLanguage>("zh");
  const [session, setSession] = useState<SessionConfig | null>(null);
  const [mode, setMode] = useState<AvatarMode | null>(null);
  const [messages, setMessages] = useState<ConversationMessage[]>([]);
  const [caption, setCaption] = useState(
    "The conversation has not started yet.",
  );
  const [textOpen, setTextOpen] = useState(false);
  const [text, setText] = useState("");
  const [remaining, setRemaining] = useState(300);
  const [video, setVideo] = useState<RecommendedVideo | null>(null);
  const [handoffText, setHandoffText] = useState("This video may help you.");
  const [avatarReady, setAvatarReady] = useState(false);
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const [conversationTextRecorded, setConversationTextRecorded] =
    useState(false);
  const [followupLoading, setFollowupLoading] = useState(false);

  const statusRef = useRef<HybridStatus>("idle");
  const sessionRef = useRef<SessionConfig | null>(null);
  const findingRef = useRef(false);
  const processingTurnRef = useRef(false);
  const expectedSpeechRef = useRef("");
  const speechActionRef = useRef<SpeechAction>(null);
  const speechTimeoutRef = useRef<number | null>(null);
  const voiceFailureNoticeRef = useRef("");
  const processedUserMessagesRef = useRef(new Set<string>());
  const intentionalDisconnectRef = useRef(false);
  const endGuardRef = useRef(false);
  const messageEndRef = useRef<HTMLDivElement | null>(null);
  const processUserTurnRef = useRef<(text: string) => void>(() => undefined);
  const finishSpeechRef = useRef<(content: string) => void>(() => undefined);
  const handleClosedRef = useRef<(message?: string) => void>(() => undefined);
  const findRecommendationRef = useRef<
    (reason: RecommendationReason) => Promise<void>
  >(async () => undefined);

  const changeStatus = useCallback((next: HybridStatus) => {
    statusRef.current = next;
    setStatus(next);
  }, []);

  const clearSpeechTimeout = useCallback(() => {
    if (speechTimeoutRef.current === null) return;
    window.clearTimeout(speechTimeoutRef.current);
    speechTimeoutRef.current = null;
  }, []);

  useEffect(() => {
    void api
      .runtime()
      .then((runtime) =>
        setConversationTextRecorded(runtime.conversationTextRecorded),
      )
      .catch(() => undefined);
  }, []);

  useEffect(() => {
    sessionRef.current = session;
  }, [session]);

  useEffect(() => {
    messageEndRef.current?.scrollIntoView?.({
      block: "nearest",
      behavior: "smooth",
    });
  }, [messages, status]);

  const voiceRoom = useVoiceRoom({
    onReady: () => setAvatarReady(true),
    onAsrInterim: () => {
      if (["voice-ready"].includes(statusRef.current)) changeStatus("listening");
    },
    onAsrFinal: (clean) => {
      if (!clean.trim()) return;
      const fingerprint = normaliseSpeech(clean);
      if (processedUserMessagesRef.current.has(fingerprint)) return;
      processedUserMessagesRef.current.add(fingerprint);
      processUserTurnRef.current(clean);
    },
    onSpeakDone: (content) => finishSpeechRef.current(content),
    onClosed: () => handleClosedRef.current(),
    onWarning: (message) =>
      setNotice(
        message === "voice-room-connect-timeout"
          ? "The live voice connection is taking longer than expected."
          : message,
      ),
  });

  const disconnectAnam = useCallback(async () => {
    intentionalDisconnectRef.current = true;
    await voiceRoom.disconnect().catch(() => undefined);
    intentionalDisconnectRef.current = false;
    setAvatarReady(false);
  }, [voiceRoom]);

  const finishSpeechAction = useCallback(
    (action: SpeechAction) => {
      clearSpeechTimeout();
      expectedSpeechRef.current = "";
      speechActionRef.current = null;
      if (action === "listen") {
        if (sessionRef.current?.mode === "anam" && voiceRoom.setMic(true)) {
          setTextOpen(false);
          changeStatus("listening");
          return;
        }
        setTextOpen(true);
        changeStatus("voice-ready");
        return;
      }
      if (action === "recommend") {
        void findRecommendationRef.current("context_ready");
        return;
      }
      if (action === "video") {
        void disconnectAnam().then(() => changeStatus("video"));
        return;
      }
      if (action === "safety") {
        void disconnectAnam().then(() => changeStatus("safety"));
        return;
      }
      if (action === "no-match") {
        void disconnectAnam().then(() => changeStatus("no-match"));
      }
    },
    [changeStatus, clearSpeechTimeout, disconnectAnam, voiceRoom],
  );

  const handlePersonaSpeechEnd = useCallback(
    (content: string) => {
      const expected = normaliseSpeech(expectedSpeechRef.current);
      const spoken = normaliseSpeech(content);
      const action = speechActionRef.current;
      if (!expected || !action || spoken !== expected) return;
      window.setTimeout(() => finishSpeechAction(action), 250);
    },
    [finishSpeechAction],
  );
  finishSpeechRef.current = handlePersonaSpeechEnd;

  const speakChecked = useCallback(
    async (content: string, action: Exclude<SpeechAction, null>) => {
      clearSpeechTimeout();
      expectedSpeechRef.current = content;
      speechActionRef.current = action;
      setCaption(content);
      changeStatus(action === "video" ? "handoff" : "speaking");
      speechTimeoutRef.current = window.setTimeout(
        () => finishSpeechAction(action),
        SPEECH_TIMEOUT_MS,
      );
      if (sessionRef.current?.mode === "anam") {
        try {
          await voiceRoom.say(
            content,
            sessionRef.current.language ?? selectedLanguage,
          );
          finishSpeechAction(action);
          return;
        } catch {
          finishSpeechAction(action);
          return;
        }
      }
      speakInMockMode(
        content,
        sessionRef.current?.language ?? selectedLanguage,
        () => finishSpeechAction(action),
      );
    },
    [
      changeStatus,
      clearSpeechTimeout,
      finishSpeechAction,
      selectedLanguage,
      voiceRoom,
    ],
  );

  const findRecommendation = useCallback(
    async (reason: RecommendationReason) => {
      const activeSession = sessionRef.current;
      if (!activeSession || findingRef.current) return;
      findingRef.current = true;
      processingTurnRef.current = true;
      voiceRoom.setMic(false);
      voiceRoom.interrupt();
      clearSpeechTimeout();
      changeStatus("finding");
      setCaption(
        reason === "time_limit"
          ? "Our five-minute conversation is complete. I’m finding one approved video now."
          : "I have enough context. I’m finding one approved video now.",
      );
      setError("");
      try {
        const result = await api.recommendVideo(
          activeSession.sessionId,
          reason,
        );
        setHandoffText(result.handoffText);
        setMessages((current) => [
          ...current,
          { id: messageId(), role: "assistant", content: result.handoffText },
        ]);
        if (!result.matched || !result.video) {
          await speakChecked(result.handoffText, "no-match");
          return;
        }
        setVideo(result.video);
        await speakChecked(result.handoffText, "video");
      } catch (caught) {
        setError(
          caught instanceof Error
            ? caught.message
            : "A video could not be selected.",
        );
        setTextOpen(true);
        changeStatus("voice-ready");
      } finally {
        findingRef.current = false;
        processingTurnRef.current = false;
      }
    },
    [changeStatus, clearSpeechTimeout, speakChecked, voiceRoom],
  );
  findRecommendationRef.current = findRecommendation;

  const processUserTurn = useCallback(
    async (raw: string) => {
      const clean = raw.split(/\s+/).join(" ").trim();
      const activeSession = sessionRef.current;
      if (
        !clean ||
        !activeSession ||
        processingTurnRef.current ||
        findingRef.current
      )
        return;
      if (!["voice-ready", "listening", "thinking"].includes(statusRef.current))
        return;
      processingTurnRef.current = true;
      voiceRoom.setMic(false);
      setText("");
      setTextOpen(false);
      setNotice("");
      setError("");
      setCaption(clean);
      setMessages((current) => [
        ...current,
        { id: messageId(), role: "user", content: clean },
      ]);
      changeStatus("thinking");
      try {
        const response = await api.roundRespond(activeSession.sessionId, clean);
        setRemaining(response.secondsRemaining);
        if (response.ignored) {
          finishSpeechAction("listen");
          return;
        }
        if (response.response) {
          setMessages((current) => [
            ...current,
            { id: messageId(), role: "assistant", content: response.response },
          ]);
        }
        if (response.risk) {
          await speakChecked(response.response, "safety");
          return;
        }
        if (response.readyForRecommendation) {
          if (response.response) {
            await speakChecked(response.response, "recommend");
          } else {
            await findRecommendationRef.current("context_ready");
          }
          return;
        }
        await speakChecked(response.response, "listen");
      } catch (caught) {
        setError(
          caught instanceof Error
            ? caught.message
            : "The response could not be prepared.",
        );
        setTextOpen(true);
        changeStatus("voice-ready");
      } finally {
        processingTurnRef.current = false;
      }
    },
    [changeStatus, finishSpeechAction, speakChecked, voiceRoom],
  );
  processUserTurnRef.current = (content) => void processUserTurn(content);

  const fallbackToText = useCallback((message?: string) => {
    const pending = speechActionRef.current;
    if (pending && pending !== "listen") {
      finishSpeechAction(pending);
      return;
    }
    const activeSession = sessionRef.current;
    if (activeSession) {
      const fallbackSession = {
        ...activeSession,
        mode: "mock" as const,
        sessionToken: null,
      };
      sessionRef.current = fallbackSession;
      setSession(fallbackSession);
    }
    setMode("mock");
    setAvatarReady(false);
    setTextOpen(true);
    setCaption(
      OPENING_MESSAGE[sessionRef.current?.language ?? selectedLanguage],
    );
    const nextNotice = voiceFallbackNotice(message);
    if (
      nextNotice === TEMPORARY_VOICE_FALLBACK_NOTICE ||
      !voiceFailureNoticeRef.current
    ) {
      voiceFailureNoticeRef.current = nextNotice;
    }
    setNotice(voiceFailureNoticeRef.current);
    changeStatus("voice-ready");
  }, [changeStatus, finishSpeechAction]);

  handleClosedRef.current = (message) => {
    if (intentionalDisconnectRef.current || endGuardRef.current) return;
    fallbackToText(message);
  };

  const activateRound = useCallback(
    async (created: SessionConfig) => {
      sessionRef.current = created;
      setSession(created);
      setMode(created.mode);
      setRemaining(created.roundDurationSeconds);
      const language = created.language ?? selectedLanguage;
      const opening = OPENING_MESSAGE[language];
      setMessages([{ id: messageId(), role: "assistant", content: opening }]);
      setCaption("Preparing the voice conversation…");
      setText("");
      setTextOpen(false);
      setVideo(null);
      setAvatarReady(false);
      voiceFailureNoticeRef.current = "";
      processedUserMessagesRef.current.clear();
      if (created.notice) setNotice(created.notice);
      if (
        created.mode === "anam" &&
        created.sessionToken &&
        created.livekitUrl
      ) {
        await voiceRoom.connect(
          {
            url: created.livekitUrl,
            token: created.sessionToken,
            roomName: created.roomName ?? "",
          },
          "persona-video",
        );
        await speakChecked(opening, "listen");
        return;
      }
      setCaption(opening);
      setNotice("Live voice is unavailable in this session. Continue by typing.");
      setTextOpen(true);
      changeStatus("voice-ready");
    },
    [changeStatus, selectedLanguage, speakChecked, voiceRoom],
  );

  const startConversation = useCallback(async () => {
    changeStatus("starting");
    endGuardRef.current = false;
    setCaption("Preparing the voice conversation…");
    setError("");
    setNotice("");
    try {
      await activateRound(await api.createSession(selectedLanguage));
    } catch (caught) {
      if (sessionRef.current?.mode === "mock") {
        changeStatus("voice-ready");
        return;
      }
      setError(
        caught instanceof Error
          ? caught.message
          : "The conversation could not start.",
      );
      changeStatus("error");
    }
  }, [activateRound, changeStatus, selectedLanguage]);

  const startAnotherQuestion = useCallback(async () => {
    const activeSession = sessionRef.current;
    if (!activeSession) {
      await startConversation();
      return;
    }
    await disconnectAnam();
    clearSpeechTimeout();
    changeStatus("starting");
    setError("");
    setNotice("");
    try {
      await activateRound(await api.startRound(activeSession.sessionId));
    } catch {
      await startConversation();
    }
  }, [
    activateRound,
    changeStatus,
    clearSpeechTimeout,
    disconnectAnam,
    startConversation,
  ]);

  const moveToVideo = useCallback(() => {
    clearSpeechTimeout();
    expectedSpeechRef.current = "";
    speechActionRef.current = null;
    void disconnectAnam().then(() => changeStatus("video"));
  }, [changeStatus, clearSpeechTimeout, disconnectAnam]);

  const continueInText = useCallback(async () => {
    const activeSession = sessionRef.current;
    if (!activeSession) return;
    await disconnectAnam();
    setError("");
    try {
      const result = await api.continueInText(activeSession.sessionId);
      setMessages((current) => [
        ...current,
        { id: messageId(), role: "assistant", content: result.response },
      ]);
      setText("");
      changeStatus("post-video");
    } catch (caught) {
      setError(
        caught instanceof Error
          ? caught.message
          : "The text conversation could not resume.",
      );
    }
  }, [changeStatus, disconnectAnam]);

  const submitFollowup = useCallback(async () => {
    const clean = text.trim();
    const activeSession = sessionRef.current;
    if (!clean || !activeSession || followupLoading) return;
    setText("");
    setError("");
    setFollowupLoading(true);
    setMessages((current) => [
      ...current,
      { id: messageId(), role: "user", content: clean },
    ]);
    try {
      const result = await api.followUp(activeSession.sessionId, clean);
      if (!result.ignored && result.response) {
        setMessages((current) => [
          ...current,
          { id: messageId(), role: "assistant", content: result.response },
        ]);
      }
    } catch (caught) {
      setError(
        caught instanceof Error
          ? caught.message
          : "The follow-up could not be answered.",
      );
    } finally {
      setFollowupLoading(false);
    }
  }, [followupLoading, text]);

  const endSession = useCallback(async () => {
    endGuardRef.current = true;
    clearSpeechTimeout();
    window.speechSynthesis?.cancel();
    await disconnectAnam();
    const activeSession = sessionRef.current;
    if (activeSession)
      await api.endSession(activeSession.sessionId).catch(() => undefined);
    sessionRef.current = null;
    setSession(null);
    setMode(null);
    setMessages([]);
    setVideo(null);
    setText("");
    setTextOpen(false);
    setNotice("");
    setError("");
    setCaption("The conversation has not started yet.");
    changeStatus("idle");
  }, [changeStatus, clearSpeechTimeout, disconnectAnam]);

  const toggleMicrophone = useCallback(() => {
    if (statusRef.current === "listening") {
      voiceRoom.setMic(false);
      setNotice("Microphone paused. Resume when you are ready.");
      changeStatus("voice-ready");
      return;
    }
    if (statusRef.current !== "voice-ready") return;
    setNotice("");
    if (sessionRef.current?.mode === "anam" && voiceRoom.setMic(true)) {
      setTextOpen(false);
      changeStatus("listening");
      return;
    }
    setTextOpen(true);
  }, [changeStatus, voiceRoom]);

  const toggleTextInput = useCallback(() => {
    if (!textOpen) {
      voiceRoom.setMic(false);
      changeStatus("voice-ready");
    }
    setTextOpen((current) => !current);
  }, [changeStatus, textOpen, voiceRoom]);

  const interruptResponse = useCallback(() => {
    if (speechActionRef.current !== "listen") return;
    voiceRoom.interrupt();
    window.speechSynthesis?.cancel();
    finishSpeechAction("listen");
  }, [finishSpeechAction, voiceRoom]);

  useEffect(() => {
    if (!session) return;
    const voiceStatuses: HybridStatus[] = [
      "voice-ready",
      "listening",
      "thinking",
      "speaking",
      "finding",
    ];
    if (!voiceStatuses.includes(status)) return;
    const update = () => {
      const seconds = Math.max(
        0,
        Math.ceil(
          (new Date(session.roundEndsAt).getTime() - Date.now()) / 1000,
        ),
      );
      setRemaining(seconds);
      if (seconds === 0 && !findingRef.current) {
        void findRecommendationRef.current("time_limit");
      }
    };
    update();
    const timer = window.setInterval(update, 1000);
    return () => window.clearInterval(timer);
  }, [session, status]);

  useEffect(() => {
    return () => {
      endGuardRef.current = true;
      clearSpeechTimeout();
      void voiceRoom.disconnect();
    };
  }, [clearSpeechTimeout, voiceRoom]);

  const progress = useMemo(() => {
    const total = session?.roundDurationSeconds ?? 300;
    return Math.max(0, Math.min(100, (remaining / total) * 100));
  }, [remaining, session]);

  const isVoicePhase = [
    "starting",
    "voice-ready",
    "listening",
    "thinking",
    "speaking",
    "finding",
    "handoff",
  ].includes(status);
  const currentVoiceCopy = voiceCopy[status] ?? voiceCopy["voice-ready"]!;
  const canToggleInput = ["voice-ready", "listening"].includes(status);

  return (
    <div className={`public-shell hybrid-public-shell state-${status}`}>
      <header className="public-header hybrid-header">
        <a
          href={import.meta.env.BASE_URL}
          className="brand"
          aria-label="Dr. Minna conversation home"
        >
          <span>
            <strong>Dr. Minna</strong>
            <small>Parenting video guide</small>
          </span>
        </a>
        {status !== "idle" && (
          <button
            className="quiet-end"
            onClick={() => void endSession()}
            aria-label="End session"
          >
            <EndIcon /> <span>End</span>
          </button>
        )}
      </header>

      <main className={`hybrid-main state-${status}`}>
        {status === "idle" && (
          <section className="hybrid-landing">
            <PersonaStage
              mode={null}
              status="idle"
              caption=""
              liveReady={false}
            />
            <div className="hybrid-intro">
              <p className="eyebrow">For parents and caregivers</p>
              <h1>Talk it through. Find one helpful video.</h1>
              <p>
                Speak with Dr. Minna’s digital guide for up to five minutes. It
                will listen, ask focused questions, and find one video from Dr.
                Minna’s approved library.
              </p>
              <div
                className="language-picker"
                role="radiogroup"
                aria-label="Conversation language"
              >
                {LANGUAGE_CHOICES.map((choice) => (
                  <button
                    key={choice.value}
                    type="button"
                    role="radio"
                    aria-checked={selectedLanguage === choice.value}
                    className={`language-option ${
                      selectedLanguage === choice.value ? "is-active" : ""
                    }`}
                    onClick={() => setSelectedLanguage(choice.value)}
                  >
                    {choice.label}
                  </button>
                ))}
              </div>
              <button
                className="button primary wide"
                onClick={() => void startConversation()}
              >
                Start voice conversation <ArrowIcon />
              </button>
              <p className="privacy-note">
                {conversationTextRecorded
                  ? "Your voice is converted to text. Development testing may record that text, so please do not include names, phone numbers or addresses."
                  : "Your voice is converted to text for this conversation. This is general educational support, not clinical care."}
              </p>
            </div>
          </section>
        )}

        {isVoicePhase && (
          <section className={`voice-round state-${status}`}>
            <VoicePersonaStage
              mode={mode}
              status={status}
              caption={caption}
              liveReady={avatarReady}
            />
            <div className="voice-conversation-panel">
              {status === "handoff" && video ? (
                <header className="voice-recommendation-heading">
                  <p className="eyebrow">Selected for this conversation</p>
                  <h1>{video.title}</h1>
                  <p>{video.category}</p>
                </header>
              ) : (
                <header className="voice-round-heading">
                  <div>
                    <p className="eyebrow">{currentVoiceCopy.eyebrow}</p>
                    <h1>{currentVoiceCopy.title}</h1>
                    <p>{currentVoiceCopy.body}</p>
                  </div>
                  <div
                    className="round-time"
                    aria-label={`${remaining} seconds remaining`}
                  >
                    <span>Time remaining</span>
                    <strong>{formatCountdown(remaining)}</strong>
                  </div>
                  <div className="round-progress" aria-hidden="true">
                    <span style={{ width: `${progress}%` }} />
                  </div>
                </header>
              )}
              <div className="round-alerts" aria-live="polite">
                {notice && <div className="notice-banner">{notice}</div>}
                {error && <div className="error-banner">{error}</div>}
              </div>
              <div className="voice-transcript" aria-live="polite">
                {messages.slice(-6).map((message) => (
                  <article
                    key={message.id}
                    className={`voice-message ${message.role}`}
                  >
                    <span>
                      {message.role === "user" ? "You" : "Dr. Minna’s guide"}
                    </span>
                    <p>{message.content}</p>
                  </article>
                ))}
                {status === "thinking" && (
                  <div className="thinking-line">
                    <i />
                    <i />
                    <i />
                    <span>Preparing a checked response</span>
                  </div>
                )}
                {status === "finding" && (
                  <div className="finding-card">
                    <span className="connection-spinner" />
                    <div>
                      <strong>Finding one video that fits</strong>
                      <p>Only approved videos are considered.</p>
                    </div>
                  </div>
                )}
                <div ref={messageEndRef} />
              </div>
              {textOpen && canToggleInput && (
                <form
                  className="voice-text-composer"
                  onSubmit={(event) => {
                    event.preventDefault();
                    void processUserTurn(text);
                  }}
                >
                  <label htmlFor="voice-text">Type instead</label>
                  <div>
                    <textarea
                      id="voice-text"
                      value={text}
                      onChange={(event) => setText(event.target.value)}
                      placeholder="Describe one specific parenting moment…"
                      rows={2}
                      maxLength={1200}
                      autoFocus
                    />
                    <button
                      className="button primary"
                      type="submit"
                      disabled={!text.trim()}
                    >
                      <ArrowIcon />
                      <span className="sr-only">Send message</span>
                    </button>
                  </div>
                </form>
              )}
              <div className="voice-controls">
                {status === "handoff" ? (
                  <button className="button secondary" onClick={moveToVideo}>
                    Continue to video <ArrowIcon />
                  </button>
                ) : status === "speaking" &&
                  speechActionRef.current === "listen" ? (
                  <button className="button stop" onClick={interruptResponse}>
                    <StopIcon /> Stop response
                  </button>
                ) : (
                  <button
                    className={`button microphone ${status === "listening" ? "is-listening" : ""}`}
                    onClick={toggleMicrophone}
                    disabled={!canToggleInput || textOpen}
                  >
                    <MicIcon />
                    {status === "listening"
                      ? "Pause microphone"
                      : "Resume microphone"}
                  </button>
                )}
                {status !== "handoff" && (
                  <button
                    className="button secondary"
                    onClick={toggleTextInput}
                    disabled={!canToggleInput}
                  >
                    <KeyboardIcon />{" "}
                    {textOpen ? "Close text input" : "Use text instead"}
                  </button>
                )}
              </div>
            </div>
          </section>
        )}

        {(status === "video" || status === "complete") && video && (
          <section className="video-stage">
            <div className="video-copy">
              <p className="eyebrow">Dr. Minna’s video</p>
              <h1>{video.title}</h1>
              <p>{video.category}</p>
            </div>
            <div className="approved-video-frame">
              <video
                src={video.videoUrl}
                poster={video.thumbnailUrl || undefined}
                controls
                playsInline
                autoPlay
                onEnded={() => changeStatus("complete")}
              >
                {video.captionUrl && (
                  <track
                    kind="captions"
                    src={video.captionUrl}
                    srcLang="en"
                    label="English"
                    default
                  />
                )}
              </video>
            </div>
            {error && <div className="error-banner">{error}</div>}
            <div className="video-actions">
              <button
                className="button primary"
                onClick={() => void continueInText()}
              >
                Continue in text <KeyboardIcon />
              </button>
              <button
                className="button secondary"
                onClick={() => void startAnotherQuestion()}
              >
                Ask about something else <ArrowIcon />
              </button>
              <button
                className="button ghost"
                onClick={() => void endSession()}
              >
                Finish
              </button>
            </div>
          </section>
        )}

        {status === "post-video" && video && (
          <section className="text-round post-video-round">
            <header className="round-header">
              <div>
                <p className="eyebrow">Continue in text</p>
                <h1>Discuss “{video.title}”</h1>
              </div>
              <span className="post-video-source">
                Answers use this video only
              </span>
              <div className="round-progress" aria-hidden="true">
                <span style={{ width: "100%" }} />
              </div>
            </header>
            <div className="round-alerts" aria-live="polite">
              {error && <div className="error-banner">{error}</div>}
            </div>
            <div className="empathy-thread" aria-live="polite">
              {messages.map((message) => (
                <article
                  key={message.id}
                  className={`empathy-message ${message.role}`}
                >
                  <span>
                    {message.role === "user" ? "You" : "Dr. Minna’s guide"}
                  </span>
                  <p>{message.content}</p>
                </article>
              ))}
              {followupLoading && (
                <div className="thinking-line">
                  <i />
                  <i />
                  <i />
                  <span>Checking the selected video</span>
                </div>
              )}
              <div ref={messageEndRef} />
            </div>
            <form
              className="empathy-composer"
              onSubmit={(event) => {
                event.preventDefault();
                void submitFollowup();
              }}
            >
              <label className="sr-only" htmlFor="followup-message">
                Your follow-up
              </label>
              <textarea
                id="followup-message"
                value={text}
                onChange={(event) => setText(event.target.value)}
                placeholder="Ask about something from the video…"
                rows={2}
                maxLength={1200}
                disabled={followupLoading}
                autoFocus
              />
              <button
                className="button primary send-message"
                type="submit"
                aria-label="Send follow-up"
                disabled={!text.trim() || followupLoading}
              >
                <ArrowIcon />
              </button>
            </form>
            <div className="post-video-actions">
              <button
                className="button secondary"
                onClick={() => void startAnotherQuestion()}
              >
                Ask about something else
              </button>
              <button
                className="button ghost"
                onClick={() => void endSession()}
              >
                Finish
              </button>
            </div>
          </section>
        )}

        {status === "safety" && (
          <section className="no-match-stage">
            <p className="eyebrow">Conversation paused</p>
            <h1>{messages.at(-1)?.content}</h1>
            <div className="round-next-actions">
              <button
                className="button primary"
                onClick={() => void startAnotherQuestion()}
              >
                Start a new question <ArrowIcon />
              </button>
              <button
                className="button ghost"
                onClick={() => void endSession()}
              >
                Finish
              </button>
            </div>
          </section>
        )}
        {status === "no-match" && (
          <section className="no-match-stage">
            <div className="no-match-mark" aria-hidden="true">
              +
            </div>
            <p className="eyebrow">Added for review</p>
            <h1>{handoffText}</h1>
            <p>
              Your question has been noted without forcing an unrelated video
              recommendation.
            </p>
            <div className="round-next-actions">
              <button
                className="button primary"
                onClick={() => void startAnotherQuestion()}
              >
                Ask about something else <ArrowIcon />
              </button>
              <button
                className="button ghost"
                onClick={() => void endSession()}
              >
                Finish
              </button>
            </div>
          </section>
        )}
        {status === "error" && (
          <section className="hybrid-centered">
            <p className="eyebrow">Conversation paused</p>
            <h1>We couldn’t continue this round.</h1>
            {error && <div className="error-banner">{error}</div>}
            <button
              className="button primary"
              onClick={() => void startConversation()}
            >
              Try again <ArrowIcon />
            </button>
          </section>
        )}
      </main>
    </div>
  );
}
