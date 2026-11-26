import type { AvatarMode, HybridStatus } from "../lib/types";
import idleAvatarUrl from "../assets/minna-twin-portrait.webp";

interface PersonaStageProps {
  mode: AvatarMode | null;
  status: HybridStatus;
  caption: string;
  liveReady: boolean;
}

export function PersonaStage({ mode, status, caption, liveReady }: PersonaStageProps) {
  const preparingLiveVideo = mode === "anam" && status === "handoff" && !liveReady;
  const showLiveVideo = mode === "anam" && status === "handoff" && liveReady;

  return (
    <section className={`hybrid-persona state-${status}`} aria-label="Dr. Minna video introduction">
      <div className="hybrid-persona-frame">
        <img
          className={showLiveVideo ? "idle-avatar" : "idle-avatar is-visible"}
          src={idleAvatarUrl}
          alt="Dr. Minna"
        />
        <video
          id="persona-video"
          className={showLiveVideo ? "persona-video is-visible" : "persona-video"}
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
      </div>
      {status === "handoff" && (
        <div className="handoff-caption" aria-live="polite">
          <span>Dr. Minna says</span>
          <p>{caption}</p>
        </div>
      )}
    </section>
  );
}
