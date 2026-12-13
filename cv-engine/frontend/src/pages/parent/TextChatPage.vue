<script setup lang="ts">
// L1 pure-text Q&A page (Spec 03 ladder stage 1). Streams POST /chat/text via SSE.
// A 403 CONSENT_REQUIRED is funnelled to /consent by parentAuth automatically.
//
// Wave 8-B input guidance (Spec 14 T2.2): an empty conversation shows the eight
// preset scenario cards (tap = fill + focus, corner arrow = send right away);
// once the conversation starts they collapse into a horizontal "try another
// topic" chip rail above the input. Input guards: whitespace-only submit gets
// a gentle note, a live 0/500 counter warns past the cap, and the thinking
// state breathes instead of blinking while duplicate submits stay locked.
import { computed, nextTick, onMounted, ref } from 'vue'
import ParentHeader from '../../components/parent/ParentHeader.vue'
import AiIdentityBadge from '../../components/parent/AiIdentityBadge.vue'
import { useI18n } from 'vue-i18n'
import { useRoute, useRouter } from 'vue-router'
import { streamChatText, type ParentApiError } from '../../services/parentAuth'
import { admitSession } from '../../services/sessions'
import { buildHistoryWindow, type ChatKnowledgeCitation } from '../../services/knowledge'
import CitationPill from '../../components/parent/CitationPill.vue'
import {
  VOICE_LANGUAGES,
  saveVoiceLanguage,
  storedVoiceLanguage,
  type VoiceLanguage,
} from '../../constants/voiceLanguages'
import {
  PARENT_PROMPT_PRESETS,
  presetQuestion,
  presetTitle,
} from '../../constants/parentPromptPresets'

const { t, locale } = useI18n()
const route = useRoute()
const router = useRouter()

// Wave 12 (Spec 17 FE-2): the text chat follows the same three-language
// choice as the voice page — it rides every /chat/text call so the replies
// keep the same persona and language.
const language = ref<VoiceLanguage>(storedVoiceLanguage())

function pickLanguage(code: VoiceLanguage) {
  if (code === language.value) return
  language.value = code
  saveVoiceLanguage(code)
}

// Phase 5 (FR-019): the conversation id comes from the backend session
// center, not from this page. Admit a text session on entry; within the
// 2-hour window the center returns the parent's ONGOING conversation, so a
// return visit continues the same dialogue (and a cross-channel switch keeps
// the same id server-side). If the admit fails, the page degrades to no id —
// the brain then answers each turn on a one-off number instead of erroring.
const sessionId = ref<string | undefined>(undefined)

async function openConversation() {
  try {
    const admitted = await admitSession('text')
    sessionId.value = admitted.session_id
  } catch {
    sessionId.value = undefined
  }
}

interface ChatBubble {
  id: number
  role: 'parent' | 'minna'
  content: string
  /** WP5 (O7): knowledge references behind this reply; nothing renders when absent. */
  citations?: ChatKnowledgeCitation[]
}

const MAX_INPUT_CHARS = 500

const messages = ref<ChatBubble[]>([])
const draft = ref('')
const thinking = ref(false)
const streaming = ref(false)
const kbSearching = ref(false)
const errorMessage = ref('')
const emptyNote = ref('')
const inputEl = ref<HTMLTextAreaElement | null>(null)
const listEl = ref<HTMLElement | null>(null)

let bubbleId = 0

const overLimit = computed(() => draft.value.length > MAX_INPUT_CHARS)
const canSend = computed(
  () =>
    draft.value.trim().length > 0
    && draft.value.length <= MAX_INPUT_CHARS
    && !thinking.value
    && !streaming.value,
)

function scrollToBottom() {
  void nextTick(() => {
    listEl.value?.scrollTo({ top: listEl.value.scrollHeight, behavior: 'smooth' })
  })
}

function friendlyError(error: unknown): string {
  const apiError = error as ParentApiError
  if (apiError?.status === 0) return t('u.netOffline')
  if (apiError?.status === 404) {
    return t('parent.textChat.errEndpointMissing')
  }
  if (apiError?.status === 503 || apiError?.code === 'BRAIN_NOT_CONFIGURED') {
    return t('parent.textChat.errBrainWarming')
  }
  if (apiError?.code === 'CONSENT_REQUIRED') {
    return t('parent.textChat.errConsent')
  }
  return t('parent.textChat.errSend')
}

/** Seed the input with a preset question and focus it. */
function fillPreset(question: string) {
  if (thinking.value || streaming.value) return
  draft.value = question
  emptyNote.value = ''
  void nextTick(() => inputEl.value?.focus())
}

async function send(text: string) {
  if (!text || thinking.value || streaming.value) return
  errorMessage.value = ''
  emptyNote.value = ''
  draft.value = ''

  const parentId = ++bubbleId
  messages.value.push({ id: parentId, role: 'parent', content: text })
  const replyId = ++bubbleId
  messages.value.push({ id: replyId, role: 'minna', content: '' })
  // Grab the REACTIVE proxy back from the array — mutating the raw literal
  // would never notify Vue and the streamed bubble would stay empty.
  const reply = messages.value[messages.value.length - 1]
  if (!reply) return
  thinking.value = true
  scrollToBottom()

  // Wave 14 (Spec 18): the last 4 completed PRIOR turns ride along (the
  // current message travels separately) so short follow-up questions keep
  // their context.
  const history = buildHistoryWindow(messages.value.filter(m => m.id < parentId))

  try {
    await streamChatText(text, delta => {
      thinking.value = false
      streaming.value = true
      reply.content += delta
      scrollToBottom()
    }, {
      language: language.value,
      history,
      sessionId: sessionId.value,
      // WP5 (O7): the brain's minna_meta frames ride the onMeta callback —
      // citations land on this reply's bubble, never on the spoken text.
      onMeta: meta => {
        if (meta.stage === 'searching') kbSearching.value = true
        else {
          kbSearching.value = false
          if (meta.citations?.length) reply.citations = meta.citations
        }
      },
    })
  } catch (error) {
    errorMessage.value = friendlyError(error)
    if (!reply.content) {
      messages.value = messages.value.filter(m => m.id !== replyId)
    }
  } finally {
    thinking.value = false
    streaming.value = false
    kbSearching.value = false
    scrollToBottom()
  }
}

function onSend() {
  const text = draft.value.trim()
  if (!text) {
    // Whitespace-only (or empty) submit: gentle nudge instead of a dead click.
    emptyNote.value = t('parent.inputGuard.empty')
    return
  }
  if (text.length > MAX_INPUT_CHARS) {
    emptyNote.value = t('parent.inputGuard.tooLong')
    return
  }
  void send(text)
}

// Spec 16 M-A2: arriving from the home quick-ask box with ?q=... starts the
// conversation immediately, then cleans the URL so a refresh stays blank.
onMounted(() => {
  void openConversation()
  const seeded = typeof route.query.q === 'string' ? route.query.q.trim() : ''
  if (!seeded) return
  void router.replace({ path: '/parent/chat' })
  void send(seeded)
})
</script>

<template>
  <!-- WP4: immersive page — the bottom tab bar would cover the own controls. -->
  <ParentHeader immersive />
  <main class="chat-page">
    <div class="chat-shell mx-auto flex h-full w-full max-w-3xl flex-col px-4 py-6">
    <header class="chat-header">
      <div class="chat-title-row">
        <h1 class="chat-title">{{ t('parent.textChat.title') }}</h1>
        <!-- FR-RT-08 (F22): persistent AI identity badge on the session page. -->
        <AiIdentityBadge />
      </div>
      <p class="chat-sub">{{ t('parent.textChat.freeNote') }}</p>
    </header>

    <!-- Wave 12 FE-2: the shared three-language choice; it rides every
         /chat/text call. No lock here — text chat has no call to pin it. -->
    <div class="chat-lang" data-testid="chat-lang-switcher">
      <span class="chat-lang-label">{{ t('parent.voice.langLabel') }}</span>
      <div class="chat-lang-pills" role="radiogroup" :aria-label="t('parent.voice.langLabel')">
        <button
          v-for="opt in VOICE_LANGUAGES"
          :key="opt.code"
          type="button"
          role="radio"
          class="chat-lang-pill"
          :class="{ 'chat-lang-pill--active': language === opt.code }"
          :aria-checked="language === opt.code"
          :data-testid="`chat-lang-option-${opt.code}`"
          @click="pickLanguage(opt.code)"
        >
          {{ opt.label }}
        </button>
      </div>
    </div>

    <section ref="listEl" class="chat-log mt-4 flex-1 space-y-3 overflow-y-auto pr-1">
      <!-- Empty conversation: the eight preset scenario cards -->
      <div v-if="messages.length === 0" class="presets-block">
        <p class="chat-empty-hint text-center text-xs">
          {{ t('parent.textChat.emptyHint') }}
        </p>
        <div class="preset-grid">
          <!-- Wave 11: card + corner arrow are two real, non-nested buttons
               (a role="button" inside a role="button" breaks a11y tooling). -->
          <div v-for="preset in PARENT_PROMPT_PRESETS" :key="preset.id" class="preset-card">
            <button
              type="button"
              class="preset-fill"
              @click="fillPreset(presetQuestion(preset, locale))"
            >
              <span class="preset-title">{{ presetTitle(preset, locale) }}</span>
            </button>
            <button
              type="button"
              class="preset-send"
              :title="t('parent.prompts.directSend')"
              :aria-label="t('parent.prompts.directSend')"
              @click="send(presetQuestion(preset, locale))"
            >
              <svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
                <path d="M8.5 5.5 18 12l-9.5 6.5Z" />
              </svg>
            </button>
          </div>
        </div>
      </div>

      <div
        v-for="message in messages"
        :key="message.id"
        class="chat-row flex"
        :class="message.role === 'parent' ? 'justify-end' : 'justify-start'"
      >
        <div class="chat-col flex max-w-[80%] flex-col gap-1.5">
          <div
            class="chat-bubble whitespace-pre-wrap px-3 py-2 text-sm leading-relaxed"
            :class="message.role === 'parent' ? 'chat-bubble--parent' : 'chat-bubble--doctor'"
          >
            <span
              v-if="message.role === 'minna' && !message.content && thinking"
              class="breathing-line"
            >{{ t('parent.textChat.thinkingLine') }}</span>
            <template v-else>{{ message.content }}</template>
            <span v-if="message.role === 'minna' && (thinking || streaming) && message.content" class="cv-mono animate-pulse">▍</span>
          </div>
          <!-- WP5 (O7): source pill only when the reply has citations. -->
          <CitationPill
            v-if="message.role === 'minna' && message.citations?.length"
            :citations="message.citations"
          />
        </div>
      </div>
      <div v-if="kbSearching" class="chat-row flex justify-start">
        <CitationPill searching />
      </div>
    </section>

    <p v-if="errorMessage" class="chat-error mt-3 text-xs">{{ errorMessage }}</p>

    <!-- Conversation started: collapse the presets into a scrolling chip rail -->
    <div v-if="messages.length > 0" class="preset-rail mt-3">
      <span class="rail-mark">{{ t('parent.prompts.chatBarTitle') }}</span>
      <div class="rail-scroll">
        <button
          v-for="preset in PARENT_PROMPT_PRESETS"
          :key="preset.id"
          type="button"
          class="rail-chip"
          @click="fillPreset(presetQuestion(preset, locale))"
        >
          {{ presetTitle(preset, locale) }}
        </button>
      </div>
    </div>

    <form class="chat-form mt-2 flex items-end gap-2 pt-3" @submit.prevent="onSend">
      <div class="flex-1">
        <textarea
          ref="inputEl"
          v-model="draft"
          rows="2"
          class="chat-input w-full resize-none px-3 py-2 text-sm"
          :placeholder="t('parent.textChat.placeholder')"
          @keydown.enter.exact.prevent="onSend"
        />
        <div class="mt-1 flex items-center justify-between gap-2">
          <p v-if="emptyNote" class="chat-note text-xs">{{ emptyNote }}</p>
          <span v-else></span>
          <span class="chat-count cv-mono text-[10px]" :class="{ 'chat-count--over': overLimit }">
            {{ draft.length }} / {{ MAX_INPUT_CHARS }}
          </span>
        </div>
        <p v-if="overLimit" class="chat-note mt-0.5 text-xs">
          {{ t('parent.inputGuard.tooLong') }}
        </p>
      </div>
      <button
        type="submit"
        :disabled="thinking || streaming"
        class="chat-send"
        :class="{ 'chat-send--idle': !canSend }"
      >
        {{ thinking || streaming ? t('parent.textChat.thinkingLine') : t('u.send') }}
      </button>
    </form>
    </div>
  </main>
</template>

<style scoped>
/* Wave 9 visual close-out (Spec 15 T2.3): the CyberVerse dark grid skin is
   gone — this page now shares the exact cream + deep-green palette of the
   home / login / voice pages (#f6f4ec base, #fffdf7 cards, #294d39 green). */
.chat-page {
  /* Wave 15 (Spec 19): fixed-viewport page — the shell must fit the space
     BESIDE the sticky header exactly, so the input row stays on screen
     instead of sinking below the fold the way the old 100vh shell did.
     dvh also keeps mobile browser chrome (address bar) from pushing the
     layout around; the header height rides --parent-header-h. */
  min-height: calc(100vh - var(--parent-header-h, 58px));
  height: calc(100dvh - var(--parent-header-h, 58px));
  background: #f6f4ec;
  color: #33413a;
  font-family: 'Inter', system-ui, -apple-system, sans-serif;
}

/* Wave 15: clear the iOS home indicator on notched phones. */
.chat-shell {
  padding-bottom: calc(24px + env(safe-area-inset-bottom, 0px));
}

.chat-header {
  border-bottom: 1px solid #e2dbc9;
  padding-bottom: 12px;
}

.chat-title-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
}

.chat-title {
  margin: 0;
  font-size: 20px;
  font-weight: 700;
  color: #294d39;
}

.chat-sub {
  margin: 4px 0 0;
  font-size: 12px;
  line-height: 1.5;
  color: #6b7a70;
}

/* Wave 12 FE-2: compact three-language pill row. */
.chat-lang {
  margin-top: 10px;
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.chat-lang-label {
  font-size: 11.5px;
  color: #6b7a70;
}

.chat-lang-pills {
  display: flex;
  gap: 6px;
}

.chat-lang-pill {
  border: 1px solid #d6ddcd;
  border-radius: 999px;
  background: #fffdf7;
  color: #4d5b52;
  font-family: inherit;
  font-size: 12px;
  font-weight: 600;
  padding: 5px 12px;
  cursor: pointer;
  white-space: nowrap;
}

.chat-lang-pill:hover {
  border-color: #3f7a5e;
  background: #eef4e6;
}

.chat-lang-pill--active {
  border-color: #3f7a5e;
  background: #e7f2e4;
  color: #2f5243;
}

.chat-empty-hint {
  margin: 0;
  color: #93a096;
}

.chat-bubble {
  border-radius: 14px;
}

/* Wave 14: the pending search slot cross-fades into the streaming bubble. */
.chat-bubble--doctor {
  animation: bubble-in 0.24s ease;
}

@keyframes bubble-in {
  from {
    opacity: 0.4;
    transform: translateY(2px);
  }
  to {
    opacity: 1;
    transform: translateY(0);
  }
}

.chat-bubble--parent {
  background: #dcebdd;
  color: #294d39;
}

.chat-bubble--doctor {
  background: #fffdf7;
  border: 1px solid #e2dbc9;
  color: #33413a;
}

.chat-error {
  color: #a4543f;
}

.chat-note {
  color: #8a6d3b;
}

.chat-count {
  color: #93a096;
}

.chat-count--over {
  color: #a4543f;
}

.chat-form {
  border-top: 1px solid #e2dbc9;
}

.chat-input {
  border: 1px solid #e2dbc9;
  border-radius: 12px;
  background: #fffdf7;
  color: #33413a;
  outline: none;
}

.chat-input:focus {
  border-color: #4d8168;
}

/* Wave 11: a fixed compact pill — no stretching, no wrapped label, so the
   first screen never shows a hollow gap around the send button. */
.chat-send {
  flex: none;
  align-self: flex-end;
  border: none;
  border-radius: 999px;
  background: #3f7a5e;
  color: #fffdf7;
  font-size: 13px;
  font-weight: 600;
  font-family: inherit;
  padding: 12px 18px;
  cursor: pointer;
  white-space: nowrap;
  max-width: 180px;
  overflow: hidden;
  text-overflow: ellipsis;
}

.chat-send:disabled {
  background: #c3cdc5;
  cursor: not-allowed;
}

.chat-send--idle {
  opacity: 0.45;
}

.preset-grid {
  margin-top: 14px;
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 8px;
}

@media (min-width: 640px) {
  .preset-grid {
    grid-template-columns: 1fr 1fr 1fr 1fr;
  }
}

.preset-card {
  position: relative;
  min-height: 56px;
  border: 1px solid #e2dbc9;
  border-radius: 14px;
  background: #fffdf7;
  transition: border-color 0.15s ease;
}

.preset-card:hover {
  border-color: #3f7a5e;
}

/* The fill button owns the whole card surface (no nested interactive roles). */
.preset-fill {
  width: 100%;
  height: 100%;
  box-sizing: border-box;
  border: none;
  background: transparent;
  padding: 8px 26px 8px 10px;
  border-radius: 14px;
  text-align: left;
  font-family: inherit;
  cursor: pointer;
}

.preset-title {
  font-size: 12.5px;
  line-height: 1.5;
  color: #33413a;
}

.preset-send {
  position: absolute;
  right: 6px;
  top: 6px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 20px;
  height: 20px;
  border-radius: 999px;
  border: 1px solid #d6ddcd;
  background: #eef4e6;
  color: #3f7a5e;
  cursor: pointer;
}

.preset-send svg {
  width: 11px;
  height: 11px;
  display: block;
}

.preset-send:hover {
  border-color: #3f7a5e;
}

.preset-rail {
  display: flex;
  align-items: center;
  gap: 8px;
}

.rail-mark {
  flex: none;
  font-size: 11px;
  color: #93a096;
  white-space: nowrap;
}

.rail-scroll {
  display: flex;
  gap: 6px;
  overflow-x: auto;
  padding-bottom: 2px;
  scrollbar-width: thin;
}

.rail-chip {
  flex: none;
  border: 1px solid #d6ddcd;
  border-radius: 999px;
  background: #fffdf7;
  color: #3f7a5e;
  font-size: 12px;
  padding: 5px 12px;
  cursor: pointer;
  white-space: nowrap;
}

.rail-chip:hover {
  border-color: #3f7a5e;
}

.breathing-line {
  display: inline-block;
  animation: breathing 1.8s ease-in-out infinite;
  color: #7d8a80;
  font-size: 13px;
}

@keyframes breathing {
  0%,
  100% {
    opacity: 0.45;
  }
  50% {
    opacity: 1;
  }
}
</style>
