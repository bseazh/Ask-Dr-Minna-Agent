import type {
  ContentDraft,
  ContentItem,
  ConversationLanguage,
  FollowupResponse,
  GuidanceDraft,
  Recommendation,
  RoundResponse,
  RuntimeConfig,
  SessionConfig,
  QuestionConversionResult,
  UnansweredQuestion,
  UnansweredQuestionStatus,
  VideoDraft,
  VideoItem,
} from "./types";

export class ApiError extends Error {
  constructor(
    message: string,
    public readonly status: number,
  ) {
    super(message);
  }
}

// Deployment may live under a sub-path (e.g. /pilot/ behind Caddy); BASE_URL
// carries that prefix so absolute API calls stay inside the pilot mount.
const apiBase = (path: string) => {
  const prefix = import.meta.env.BASE_URL.replace(/\/$/, "");
  return `${prefix}${path}`;
};

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const response = await fetch(apiBase(path), {
    credentials: "include",
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...init.headers,
    },
  });
  if (!response.ok) {
    let message = "The request could not be completed.";
    try {
      const payload = (await response.json()) as { detail?: string };
      message = payload.detail || message;
    } catch {
      // Keep the safe public message.
    }
    throw new ApiError(message, response.status);
  }
  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

export const api = {
  runtime: () => request<RuntimeConfig>("/api/runtime"),
  anamToken: () => request<{ sessionToken: string }>("/api/voice/anam-token", { method: "POST" }),
  voiceTts: (text: string, language: ConversationLanguage) =>
    request<{ audio: string }>("/api/voice/tts", {
      method: "POST",
      body: JSON.stringify({ text, language }),
    }),
  createSession: (language: ConversationLanguage = "zh") =>
    request<SessionConfig>("/api/sessions", {
      method: "POST",
      body: JSON.stringify({ language }),
    }),
  endSession: (sessionId: string) =>
    request<void>(`/api/sessions/${sessionId}`, { method: "DELETE" }),
  startRound: (sessionId: string) =>
    request<SessionConfig>(`/api/sessions/${sessionId}/rounds`, {
      method: "POST",
    }),
  roundRespond: (sessionId: string, message: string) =>
    request<RoundResponse>("/api/rounds/respond", {
      method: "POST",
      body: JSON.stringify({ sessionId, message }),
    }),
  recommendVideo: (
    sessionId: string,
    reason: "context_ready" | "time_limit" = "context_ready",
  ) =>
    request<Recommendation>("/api/rounds/recommend", {
      method: "POST",
      body: JSON.stringify({ sessionId, reason }),
    }),
  continueInText: (sessionId: string) =>
    request<{ response: string }>("/api/rounds/continue-text", {
      method: "POST",
      body: JSON.stringify({ sessionId }),
    }),
  followUp: (sessionId: string, message: string) =>
    request<FollowupResponse>("/api/rounds/follow-up", {
      method: "POST",
      body: JSON.stringify({ sessionId, message }),
    }),
  adminLogin: (password: string) =>
    request<{ csrfToken: string }>("/api/admin/login", {
      method: "POST",
      body: JSON.stringify({ password }),
    }),
  adminMe: () => request<{ csrfToken: string }>("/api/admin/me"),
  adminLogout: (csrfToken: string) =>
    request<void>("/api/admin/logout", {
      method: "POST",
      headers: { "X-CSRF-Token": csrfToken },
    }),
  listContent: (query = "", kind = "") => {
    const params = new URLSearchParams({ query, kind });
    return request<ContentItem[]>(`/api/admin/content?${params}`);
  },
  createContent: (draft: ContentDraft, csrfToken: string) =>
    request<ContentItem>("/api/admin/content", {
      method: "POST",
      headers: { "X-CSRF-Token": csrfToken },
      body: JSON.stringify(draft),
    }),
  updateContent: (id: string, draft: ContentDraft, csrfToken: string) =>
    request<ContentItem>(`/api/admin/content/${id}`, {
      method: "PUT",
      headers: { "X-CSRF-Token": csrfToken },
      body: JSON.stringify(draft),
    }),
  listUnansweredQuestions: (status = "open") => {
    const params = new URLSearchParams({ status });
    return request<UnansweredQuestion[]>(
      `/api/admin/unanswered-questions?${params}`,
    );
  },
  updateUnansweredQuestion: (
    id: string,
    status: Exclude<UnansweredQuestionStatus, "converted">,
    csrfToken: string,
  ) =>
    request<UnansweredQuestion>(`/api/admin/unanswered-questions/${id}`, {
      method: "PUT",
      headers: { "X-CSRF-Token": csrfToken },
      body: JSON.stringify({ status }),
    }),
  convertUnansweredQuestion: (
    id: string,
    draft: GuidanceDraft,
    csrfToken: string,
  ) =>
    request<QuestionConversionResult>(
      `/api/admin/unanswered-questions/${id}/convert`,
      {
        method: "POST",
        headers: { "X-CSRF-Token": csrfToken },
        body: JSON.stringify(draft),
      },
    ),
  listVideos: (query = "") => {
    const params = new URLSearchParams({ query });
    return request<VideoItem[]>(`/api/admin/videos?${params}`);
  },
  createVideo: (draft: VideoDraft, csrfToken: string) =>
    request<VideoItem>("/api/admin/videos", {
      method: "POST",
      headers: { "X-CSRF-Token": csrfToken },
      body: JSON.stringify(draft),
    }),
  updateVideo: (id: string, draft: VideoDraft, csrfToken: string) =>
    request<VideoItem>(`/api/admin/videos/${id}`, {
      method: "PUT",
      headers: { "X-CSRF-Token": csrfToken },
      body: JSON.stringify(draft),
    }),
  deleteVideo: (id: string, csrfToken: string) =>
    request<void>(`/api/admin/videos/${id}`, {
      method: "DELETE",
      headers: { "X-CSRF-Token": csrfToken },
    }),
};
