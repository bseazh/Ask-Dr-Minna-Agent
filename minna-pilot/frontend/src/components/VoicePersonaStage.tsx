import type { AvatarMode, HybridStatus } from "../lib/types";
import idleAvatarUrl from "../assets/minna-twin-portrait.webp";

interface VoicePersonaStageProps {
  mode: AvatarMode | null;
  status: HybridStatus;
  caption: string;
  liveReady: boolean;
}

function captionLabel(status: HybridStatus) {
  if (status === "listening") return "You are speaking";
  if (status === "thinking" || status === "finding")
    return "Preparing a response";
  if (status === "speaking" || status === "handoff") return "Dr. Minna says";
  return "Live caption";
}

export function VoicePersonaStage({
  mode,
  status,
  caption,
  liveReady,
}: VoicePersonaStageProps) {
  const showLiveVideo = mode === "anam" && liveReady;
  const preparingLiveVideo = mode === "anam" && !liveReady;

  return (
    <section
      className={`voice-persona state-${status}`}
      aria-label="Dr. Minna voice conversation"
    >
      <div className="voice-persona-frame">
        <img
          className={showLiveVideo ? "idle-avatar" : "idle-avatar is-visible"}
          src={idleAvatarUrl}
          alt="Dr. Minna"
        />
        <video
          id="persona-video"
          className={
            showLiveVideo ? "persona-video is-visible" : "persona-video"
          }
          poster={idleAvatarUrl}
          autoPlay
          playsInline
          muted={false}
        />
        {preparingLiveVideo && (
          <div className="avatar-preparing" role="status">
            <span className="connection-spinner" aria-hidden="true" />
            <span>Preparing Dr. Minna…</span>
          </div>
        )}
        <div className="voice-presence" aria-hidden="true">
          <i />
          <i />
          <i />
        </div>
      </div>
      <div className="voice-caption" aria-live="polite">
        <span>{captionLabel(status)}</span>
        <p>{caption}</p>
      </div>
    </section>
  );
}
