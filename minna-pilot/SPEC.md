# Technical specification — Hybrid Pilot MVP v1

## 1. Architecture

```text
Browser
  ├─ React realtime avatar voice conversation and five-minute round timer
  ├─ React controlled avatar handoff, approved-video player and post-video text chat
  ├─ React password-only content studio
  └─ Anam JS SDK (connected for voice empathy through handoff in live mode)
                 │ short-lived session token
                 ▼
FastAPI
  ├─ runtime, round and recommendation APIs
  ├─ deterministic input safety
  ├─ constrained DeepSeek empathy / clarification adapter
  ├─ hybrid approved-video retrieval and selection
  ├─ constrained contextual digital-human handoff policy
  ├─ admin authentication and CSRF checks
  ├─ SQLite video catalog, safety content and questions-to-review queue
  └─ privacy-safe operational event log
```

The previous grounded-answer services remain available during migration, but the public hybrid flow never asks Anam or DeepSeek to speak substantive parenting guidance. FastAPI owns all policy decisions.

## 2. Public state machine

```text
landing
  → starting_round
  → voice_conversation
      ├─ high_risk → fixed_safety
      ├─ enough_context → finding_video
      └─ five_minute_limit → finding_video
  → finding_video
      ├─ no_match → coverage_gap
      └─ one_valid_match → avatar_handoff
  → avatar_handoff
      ├─ live Anam talk(checked_handoff)
      └─ mock/failure visible checked fallback
  → stop_anam_stream
  → video_playback
      ├─ continue_in_text → post_video_text
      ├─ new_question → new independent voice round
      └─ exit
```

The browser owns the visible countdown. The backend records `round_started_at` and rejects normal text turns after the five-minute deadline, then permits only recommendation, safety, end or reset operations. This prevents a modified client from extending a round indefinitely.

## 3. Session and round model

The existing in-memory `ConversationSession` gains:

- `round_started_at` and `round_deadline`;
- `phase` (`voice`, `recommendation`, `handoff`, `playback`, `post_video_text`, `complete`);
- current-round text history;
- current recommended video ID, if any.

`POST /api/sessions` creates a hybrid session and, when live mode is available, obtains a short-lived Anam token without connecting the browser stream.

`POST /api/sessions/{session_id}/rounds` clears the previous round context and starts a new five-minute round.

`DELETE /api/sessions/{session_id}` ends the session and clears all in-memory round text.

## 4. Voice-turn empathy API

Anam emits the completed user STT transcript to the browser. `POST /api/rounds/respond` accepts that transcript, or the equivalent typed fallback:

```json
{
  "sessionId": "...",
  "message": "..."
}
```

It returns:

```json
{
  "response": "That sounds difficult. What part of bedtime feels hardest right now?",
  "readyForRecommendation": false,
  "risk": null,
  "ignored": false,
  "secondsRemaining": 243
}
```

Pipeline:

```text
normalise latest text
  → provider-control / duplicate / empty input gate
  → deterministic input safety
      ├─ high risk → fixed approved response and stop normal round
      └─ normal → constrained DeepSeek tool choice
                    ├─ ignore
                    ├─ continue_empathy(response)
                    └─ context_ready(response, search_query)
  → validate response contains empathy / clarification only
  → append current-round history
```

The provider prompt explicitly prohibits diagnosis, treatment, techniques, action plans and substantive parenting advice. The tool response is length-limited. A provider error falls back to deterministic empathetic clarification and never authorizes advice.

The checked response is returned to the browser and spoken through `anam.talk()`. Session tokens use Anam's `CUSTOMER_CLIENT_V1` LLM ID, disabling the server-side Anam brain and preventing a second uncontrolled persona answer. The existing stateful Persona is read once as the approved source of avatar, voice, language and voice-detection settings; FastAPI then signs ephemeral client-side-LLM tokens using those settings. Mock readiness is deterministic: a meaningful first turn receives one clarification; a second meaningful user turn may mark the context ready. Live DeepSeek may mark context ready earlier or later, but never beyond the deadline.

## 5. Recommendation API

`POST /api/rounds/recommend` accepts the current `sessionId` and a reason of `context_ready` or `time_limit`. It may be called after `readyForRecommendation=true` or when the deadline is reached.

Pipeline:

```text
valid current-round user context
  → deterministic safety re-check
  → standalone retrieval query from validated context
  → hybrid BM25 + semantic search over active approved videos
  → optional constrained DeepSeek select_video tool
  → validate exactly one supplied candidate ID
      ├─ valid → validate acknowledgement + compose checked handoff
      └─ invalid / below threshold / empty → record coverage gap + fixed no-match
```

The response is one of:

```json
{
  "matched": true,
  "handoffText": "It sounds like bedtime has become difficult for both of you. I found a Dr. Chau video that focuses on sleep and routines. This video may help you.",
  "video": {
    "id": "...",
    "title": "...",
    "category": "...",
    "videoUrl": "...",
    "thumbnailUrl": "...",
    "captionUrl": "...",
    "durationSeconds": 180
  }
}
```

or:

```json
{
  "matched": false,
  "handoffText": "That’s a great question, let me add it to the list so you can find the answers later.",
  "video": null
}
```

The no-match record uses the first substantive user statement plus the current round's valid context for retrieval diagnostics, while the admin-visible question remains concise. High-risk input never enters the queue.

## 6. Controlled Anam handoff

`PROVIDER_MODE` still supports `auto`, `mock` and `anam`. Session-token readiness rules remain unchanged.

The frontend connects Anam when the parent starts the voice round. Automatic greeting and silence-turn responses remain disabled. The application speaks its checked opening, empathy, clarification and handoff text through `talk()` while using Anam STT events only as completed user input.

After a valid video is returned:

```ts
await anam.talk(handoffText)
await anam.disconnect()
```

The constrained `select_video` tool also returns one 5–18 word neutral acknowledgement. It sees only the privacy-reduced standalone concern and supplied approved candidates. FastAPI rejects questions, advice, causal explanations, diagnosis, predictions, personal details, multiple sentences and out-of-range output. It then adds a deterministic sentence using the selected video's approved category and the exact closing **“This video may help you.”** Invalid or unavailable generation uses the fixed acknowledgement **“Thank you for sharing what has been happening.”**

`talk()` is used instead of `sendUserMessage()` so the checked handoff goes directly to Anam TTS/avatar output and cannot turn into an open answer. Input audio remains muted for the entire handoff. Automatic greeting remains disabled in the ephemeral session configuration.

The UI advances to playback when the complete checked speech ends or after a bounded fallback timeout sized for the longer handoff. `stopStreaming()` runs before playback so the Anam session does not remain billable during the approved video or text follow-up. Provider warnings switch to typed fallback or a non-blocking handoff fallback.

## 7. Post-video text API

`POST /api/rounds/continue-text` changes the same application session to `post_video_text` and returns the fixed welcome-back prompt. It does not create an Anam token.

`POST /api/rounds/follow-up` applies the normal input safety gate, then supplies only the selected active video's approved metadata to the grounded answer composer. The answer must cite that selected video ID internally and pass sentence-level output safety. Missing coverage uses the fixed response and records the question for admin review.

## 8. Video data model

`video_items`

| Field | Purpose |
| --- | --- |
| `id` | Stable UUID or approved external identifier |
| `title` | Parent-facing and admin label |
| `category` | Broad parenting topic |
| `video_url` | Approved playable URL |
| `thumbnail_url` | Optional approved poster image |
| `caption_url` | Optional approved WebVTT captions |
| `summary` | Dr. Chau-supplied detailed description used for retrieval |
| `transcript` | Optional transcript when available |
| `when_to_use` | Dr. Chau-supplied situations or representative parent questions |
| `example_questions` | Optional additional parent-language retrieval cues |
| `age_range` | Optional age applicability |
| `limitations` | Dr. Chau-supplied `do_not_use_for` contexts and boundaries |
| `language` | Pilot default `en` |
| `duration_seconds` | Optional player metadata |
| `active` | Eligible for public retrieval |
| `placeholder` | Excluded from production approval claims |
| `search_text` | Normalised retrieval text |
| `created_at`, `updated_at` | Operational timestamps |

Retrieval text includes title, category, summary, `when_to_use`, example questions and age range. Full transcripts may be indexed in bounded chunks later; Pilot v1 uses their normalised text with a configured maximum to avoid a single long transcript dominating BM25.

`content_items` remains the source of fixed safety responses during migration. Normal guidance records are not used as public hybrid recommendations.

`unanswered_questions` remains the coverage-gap queue. Conversion to an answer is deprecated for the hybrid public flow; a future admin operation may associate a question with a video.

## 9. Video catalog and Google Sheet handoff

Admin video CRUD rebuilds the video retrieval index immediately. Google Sheet ingestion is a separate adapter over the same validated fields; it must not bypass validation or activate rows lacking an approved URL and sufficient retrieval text.

Required Pilot v1 import columns:

```text
video_id, category, language, title, video_url, summary, when_to_use, do_not_use_for
```

Optional extended fields remain supported for thumbnails, captions, transcripts, additional example questions, age range and duration. The importer reports row-level errors and uses stable IDs for idempotent updates. The supplied workbook has `Mandarin`, `English` and `Cantonese` tabs; Pilot MVP v1 imports all 21 complete English rows. Header whitespace and the observed `catagory` alias are normalized, and `do_not_use_for` maps to `limitations`. Source rows stay inactive until every corresponding file exists in the controlled video-media directory; activation performs an all-or-nothing preflight and fails closed before updates when any file or required approved field is missing.

## 10. Retrieval

The existing embedding adapter, local FastEmbed model and BM25 implementation are reused in a dedicated video index. Production uses `BAAI/bge-small-en-v1.5`; deterministic hashing remains test-only.

Only `active=true` records are eligible. When any active non-placeholder record exists, the recommendation index excludes every placeholder; production always excludes placeholders. Placeholder records may be activated only for explicitly labelled local flow testing when no approved video is available, and they must never be described as Dr. Chau-approved production content.

Results must pass the configured score threshold and ambiguous semantic-only margin. DeepSeek may select only one ID from the candidate set. Invalid, empty or multiple IDs fail closed.

## 11. Safety, privacy and logging

- Input safety runs before every empathy response and again before recommendation.
- Medical, crisis, abuse, violence, self-harm and immediate-safety inputs use fixed approved responses.
- DeepSeek receives only bounded valid current-round context.
- Long-lived API keys and provider secrets remain server-side.
- Operational events contain trace IDs, phases, latency, risk, candidate IDs, selected video ID and character counts, not raw conversation text.
- `DEV_RAW_TURN_LOG_ENABLED=true` remains development-only, visibly disclosed and rotated.
- Raw audio is not persisted by this application. Anam processes live microphone audio for STT; operational logs omit audio and raw conversation content unless the visibly disclosed development-only rotating text log is enabled.

## 12. Deployment and migration

Docker Compose continues to run the multi-stage app and Caddy gateway with SQLite under `/data`. `create_all` adds the new table for this pilot; no existing content or unanswered-question rows are deleted.

The migration is additive at the database level and replacement-oriented at the public workflow level. Legacy answer services remain covered by tests until intentionally removed in a later cleanup commit.
