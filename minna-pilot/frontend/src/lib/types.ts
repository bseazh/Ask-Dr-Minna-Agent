export type AvatarMode = "mock" | "anam";

export type ConversationLanguage = "zh" | "en" | "yue";

export type HybridStatus =
  | "idle"
  | "starting"
  | "voice-ready"
  | "listening"
  | "chatting"
  | "thinking"
  | "speaking"
  | "finding"
  | "handoff"
  | "video"
  | "no-match"
  | "safety"
  | "complete"
  | "post-video"
  | "error";

export interface RuntimeConfig {
  avatarMode: AvatarMode;
  requestedMode: "auto" | "mock" | "anam";
  liveReady: boolean;
  missingConfiguration: string[];
  llmMode: "mock" | "external";
  conversationTextRecorded: boolean;
}

export interface SessionConfig {
  sessionId: string;
  mode: AvatarMode;
  language?: ConversationLanguage;
  sessionToken?: string | null;
  livekitUrl?: string | null;
  roomName?: string | null;
  notice?: string | null;
  roundEndsAt: string;
  roundDurationSeconds: number;
}

export interface ConversationMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
}

export interface RoundResponse {
  response: string;
  readyForRecommendation: boolean;
  risk: string | null;
  ignored: boolean;
  secondsRemaining: number;
}

export interface RecommendedVideo {
  id: string;
  title: string;
  category: string;
  videoUrl: string;
  thumbnailUrl: string;
  captionUrl: string;
  durationSeconds: number | null;
}

export interface Recommendation {
  matched: boolean;
  handoffText: string;
  completionReason: "context_ready" | "time_limit" | null;
  video: RecommendedVideo | null;
}

export interface FollowupResponse {
  response: string;
  risk: string | null;
  ignored: boolean;
  sources: string[];
}

export type ContentKind = "guidance" | "safety";

export type UnansweredQuestionStatus = "open" | "reviewed" | "converted";

export interface UnansweredQuestion {
  id: string;
  question: string;
  occurrence_count: number;
  status: UnansweredQuestionStatus;
  first_seen: string;
  last_seen: string;
}

export interface ContentItem {
  id: string;
  kind: ContentKind;
  title: string;
  category: string;
  guidance: string;
  when_to_use: string;
  limitations: string;
  created_at: string;
  updated_at: string;
}

export type ContentDraft = Omit<
  ContentItem,
  "id" | "created_at" | "updated_at"
>;
export type GuidanceDraft = Omit<ContentDraft, "kind">;

export interface QuestionConversionResult {
  content: ContentItem;
  question: UnansweredQuestion;
}

export interface VideoItem {
  id: string;
  title: string;
  category: string;
  video_url: string;
  thumbnail_url: string;
  caption_url: string;
  summary: string;
  transcript: string;
  when_to_use: string;
  example_questions: string;
  age_range: string;
  limitations: string;
  language: string;
  duration_seconds: number | null;
  active: boolean;
  placeholder: boolean;
  created_at: string;
  updated_at: string;
}

export type VideoDraft = Omit<VideoItem, "id" | "created_at" | "updated_at"> & {
  id?: string | null;
};
