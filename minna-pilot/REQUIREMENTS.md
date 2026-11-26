# Product requirements — Hybrid Pilot MVP v1

## 1. Goal

Build an English web pilot where a parent talks through one parenting concern with Dr. Chau's realtime digital human, receives one relevant Dr. Chau video recommendation, watches the approved pre-recorded video, and may return to the same application session for a grounded text follow-up.

The product flow is:

```text
realtime digital-human voice empathy and clarification (up to five minutes)
  → retrieve one approved video
  → digital human gives a short controlled contextual handoff
  → end the Anam session
  → play Dr. Chau's pre-recorded video
  → return to grounded text follow-up or start a new question
```

The LLM is an empathetic receptionist and needs-assessment layer. It does not diagnose, treat, or provide parenting or clinical advice. Dr. Chau's approved videos carry the substantive guidance.

## 2. Parent flow

1. Open the page and read the short privacy and scope notice.
2. Select **Start a conversation**.
3. Allow microphone access and speak about one parenting concern in English. The digital human remains visible throughout this phase.
4. Continue a short voice conversation while the system gives checked empathetic responses and asks focused clarifying questions. Text input remains available as a fallback.
5. See a calm five-minute countdown. Five minutes is the maximum duration, not a required waiting period.
6. When enough useful context is available, the system may end the text phase early and retrieve one relevant approved video.
7. If the maximum time is reached, the system attempts retrieval using the available context.
8. When one video passes the recommendation threshold, the digital human gives a short contextual acknowledgement, names the approved video topic, and closes with: **“This video may help you.”**
9. End the Anam streaming session immediately after the handoff and play the recommended pre-recorded Dr. Chau video with standard playback controls.
10. After playback, either select **Continue in text** to discuss the selected video in the same application session, or select **Ask about something else** to start a new independent voice round.

Each new question starts with empty conversation context so unrelated parenting concerns cannot contaminate retrieval.

## 3. Voice conversation controls

- Anam handles microphone capture, speech-to-text, turn detection, text-to-speech, avatar video and lip-sync.
- FastAPI receives each completed STT turn and remains the only owner of safety, conversation state, DeepSeek prompts and recommendation decisions.
- Public Anam sessions use `CUSTOMER_CLIENT_V1`, which disables Anam's server-side LLM. The browser sends each completed transcript to FastAPI, then calls `talk()` with the checked response.
- The digital-human conversation reflects emotion, acknowledges the parent's experience, and asks one useful clarifying question at a time.
- It must not provide techniques, action plans, diagnoses, treatment, or an answer that substitutes for the recommended video.
- The system may decide that enough information is available before five minutes.
- The parent may end the round at any time.
- Text input remains available when the microphone is unavailable, paused or unsuitable.
- The interface does not expose model, RAG, provider, confidence score, or internal workflow labels.
- High-risk medical, crisis, abuse, violence, self-harm, or immediate-safety inputs bypass the normal empathy and recommendation flow and use fixed approved responses.

## 4. Video recommendation controls

- Retrieval searches only active, Dr. Chau-approved video records.
- Each recommendation returns exactly one video.
- Retrieval uses the complete valid user context from the current round, not only the latest message.
- The LLM may formulate a search query and select from retrieved candidates, but it never receives direct database access and cannot invent a video.
- A recommendation is valid only when the selected ID exists in the supplied approved candidates and passes the configured relevance threshold.
- The system must not recommend a weak or ambiguous match simply because the five-minute limit has been reached.
- When no approved video is sufficiently relevant, the system records the parent's question for review and displays Dr. Chau's fixed response:

  **“That’s a great question, let me add it to the list so you can find the answers later.”**

## 5. Controlled digital-human voice and handoff

- The digital human appears when the parent starts the conversation and remains visible through empathy, clarification and the recommendation handoff.
- It is a receptionist, not the source of substantive parenting guidance.
- The same constrained DeepSeek video-selection call may return one neutral 5–18 word acknowledgement based on the safe current-round context.
- FastAPI validates that acknowledgement, adds a deterministic bridge using only the selected video's approved category, and appends the fixed closing: **“This video may help you.”**
- The complete handoff is limited to three short sentences and contains no advice, explanation of causes, diagnosis, prediction, question or identifying detail.
- Anam receives the checked final text through `talk()` and must not generate or rewrite it.
- Anam's automatic persona greeting must be disabled for this flow so it does not add unapproved speech.
- When enough context is available early, the handoff states that enough context has been gathered. When the five-minute limit is reached, it states that the voice conversation has ended before introducing the approved topic.
- In Mock mode, or when live voice is unavailable, the same backend flow remains usable through text and local speech where available.
- Anam streaming stops as soon as the checked handoff finishes. It does not remain connected during pre-recorded video playback or post-video text follow-up.

## 6. Post-video text follow-up

- **Continue in text** returns to the same application session without reconnecting Anam.
- The previous voice transcript, selected video ID and current-round context remain available in memory.
- Follow-up answers use only the selected video's approved title, category, summary, `when_to_use` and limitations. They do not use general model knowledge or recommend a different video.
- Input and output safety checks still apply. If the selected approved material does not answer the question, the fixed coverage-gap response is used and the question is recorded for review.
- **Ask about something else** clears the previous round and starts a fresh voice conversation with a new Anam session.

## 7. Approved video library

Each active video record contains:

- stable video ID;
- title and category;
- approved playable video URL;
- Dr. Chau-supplied detailed summary;
- Dr. Chau-supplied `when_to_use` retrieval cues or representative parent questions;
- Dr. Chau-supplied `do_not_use_for` boundaries, stored as limitations;
- optional transcript and additional example parent questions;
- child age range when relevant;
- limitations or unsuitable situations;
- language, duration, optional thumbnail and optional WebVTT caption URL;
- active status and timestamps.

Titles and URLs alone are not sufficient for reliable retrieval. Pilot v1 requires the doctor-supplied summary, `when_to_use` and `do_not_use_for` fields; a full transcript is optional.

Dr. Chau's supplied catalog contains 21 complete English source records with those three retrieval fields. All 21 may be imported as inactive, non-placeholder records, but each remains ineligible for recommendation until its source video has been copied to the controlled playable-media store. Local placeholder records remain visibly identified and must not be presented as approved production content.

## 8. Content studio

- A single password grants access; no email account or multi-user permission system is required for this pilot.
- Dr. Chau can search, add and edit video metadata and fixed safety responses.
- Saving an active video updates the retrieval index immediately.
- Normal questions without a matching approved video are recorded as admin-only coverage gaps.
- A coverage-gap record stores the question, first/last seen timestamps, occurrence count and review status; it is not public recommendation content.
- Coverage gaps remain in the separate **Questions to review** workspace so Dr. Chau can later add or associate an approved video.

## 9. Runtime and privacy

- The default runtime setting remains `auto`.
- Voice-turn empathy, safety, video retrieval and post-video text follow-up run through FastAPI in both Mock and live modes.
- Anam is connected from the start of the voice conversation through the checked recommendation handoff when a complete live configuration is available.
- Without Anam credentials, the complete flow remains testable in Mock mode.
- Long-lived API keys remain server-side.
- Raw audio is processed by Anam for STT but is not persisted by this application.
- Full transcripts are not persisted by default. A development-only rotating text log may be enabled with a visible disclosure.
- A single unmatched normal question may be stored in the admin review queue; high-risk text is not copied there.

## 10. Acceptance baseline

- A parent can complete the full flow in current stable Chrome on desktop and mobile.
- The digital human is visible throughout the voice phase, which never exceeds five minutes and may complete early when enough context exists.
- Each completed STT turn is checked by FastAPI before the digital human speaks; the replies remain empathetic and clarifying without parenting or clinical advice.
- Exactly one sufficiently relevant approved video is recommended.
- No-match rounds display the exact approved coverage-gap response and create or increment one review record.
- The digital human speaks only the checked contextual handoff and its exact fixed closing.
- Avatar failure does not block approved video playback.
- Video playback provides play, pause, seek, volume, captions when available, **Continue in text**, **Ask about something else** and **Finish** actions.
- Post-video text answers are grounded only in the selected video's approved metadata.
- **Ask about something else** creates a fresh voice round with no previous context.
- Admin video changes affect the next recommendation without redeployment.
- Mock mode exercises the full state flow without external API keys.

## 11. Out of scope for Pilot MVP v1

- Diagnosis, treatment, prescriptions, clinical assessment, or AI-generated parenting advice.
- Membership, payment, WhatsApp, course delivery or school account management.
- Multiple administrator roles, school tenancy or granular permissions.
- Production analytics, high availability or large concurrent traffic.
- Automatic ingestion from arbitrary Google Sheets without an agreed schema.
- Automatic transcription or approval of unreviewed video content.
- Multiple recommendations in one conversation round.
- Custom avatar or lip-sync model development.
