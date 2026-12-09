"""Session center (Phase 5 / FR-019~FR-023).

One conversation registry for all three channels: the session center issues
every conversation id (``chat_sessions.id`` IS the conversation id), keeps a
conversation alive across a cross-channel switch within the 2-hour window,
expires idle conversations, and owns the durable dialogue memory
(``session_memory``) plus the server-side conversation archive (extended
``chat_messages``) — both exposed ONLY as internal, internal-token-gated
interfaces (D-21: table structures never leave the business API).

Design decisions this module encodes (docs/refactor-spec.md 第五部分):
- D-14 the center lives inside the business API (it reuses login checks,
  the internal-token gate and the database directly).
- D-15 no NEW opening paths: the parent-facing admit and the engine-facing
  internal admit stay where they are (``sessions_ledger``); they call into
  this service for the conversation bookkeeping.
- D-06 a conversation ends after 2 hours without a new message; the next
  open starts a new one.
- The avatar_video mode is deliberately NOT routed through
  ``open_conversation``: the M9 queue machinery owns those rows end to end
  (duplicate detection, queueing, promotion, billing). Free text/audio
  conversations get the reuse semantics; avatar sessions keep theirs.
"""
