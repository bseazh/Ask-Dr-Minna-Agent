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
import { computed, nextTick, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { streamChatText, type ParentApiError } from '../../services/parentAuth'
import {
  PARENT_PROMPT_PRESETS,
  presetQuestion,
  presetTitle,
} from '../../constants/parentPromptPresets'

const { t, locale } = useI18n()

interface ChatBubble {
  id: number
  role: 'parent' | 'minna'
  content: string
}

const MAX_INPUT_CHARS = 500

const messages = ref<ChatBubble[]>([])
const draft = ref('')
const thinking = ref(false)
const streaming = ref(false)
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
  const reply: ChatBubble = { id: replyId, role: 'minna', content: '' }
  messages.value.push(reply)
  thinking.value = true
  scrollToBottom()

  try {
    await streamChatText(text, delta => {
      thinking.value = false
      streaming.value = true
      reply.content += delta
      scrollToBottom()
    })
  } catch (error) {
    errorMessage.value = friendlyError(error)
    if (!reply.content) {
      messages.value = messages.value.filter(m => m.id !== replyId)
    }
  } finally {
    thinking.value = false
    streaming.value = false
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
</script>

<template>
  <main class="mx-auto flex h-screen w-full max-w-3xl flex-col px-4 py-6">
    <header class="border-b border-[color:var(--color-cv-border)] pb-3">
      <p class="cv-mono text-xs uppercase tracking-widest text-[color:var(--color-cv-text-secondary)]">
        Ask Dr Minna · L1
      </p>
      <h1 class="cv-display-title mt-1 text-xl text-[color:var(--color-cv-text)]">
        {{ t('parent.textChat.title') }}
      </h1>
      <p class="mt-1 text-xs text-[color:var(--color-cv-text-muted)]">
        {{ t('parent.textChat.freeNote') }}
      </p>
    </header>

    <section ref="listEl" class="mt-4 flex-1 space-y-3 overflow-y-auto pr-1">
      <!-- Empty conversation: the eight preset scenario cards -->
      <div v-if="messages.length === 0" class="presets-block">
        <p class="cv-mono text-center text-xs text-[color:var(--color-cv-text-muted)]">
          {{ t('parent.textChat.emptyHint') }}
        </p>
        <div class="preset-grid">
          <div
            v-for="preset in PARENT_PROMPT_PRESETS"
            :key="preset.id"
            class="preset-card"
            role="button"
            tabindex="0"
            :aria-label="presetTitle(preset, locale)"
            @click="fillPreset(presetQuestion(preset, locale))"
            @keydown.enter.prevent="fillPreset(presetQuestion(preset, locale))"
          >
            <span class="preset-title">{{ presetTitle(preset, locale) }}</span>
            <span
              class="preset-send"
              role="button"
              tabindex="0"
              :title="t('parent.prompts.directSend')"
              :aria-label="t('parent.prompts.directSend')"
              @click.stop="send(presetQuestion(preset, locale))"
              @keydown.enter.stop.prevent="send(presetQuestion(preset, locale))"
            >➤</span>
          </div>
        </div>
      </div>

      <div
        v-for="message in messages"
        :key="message.id"
        class="flex"
        :class="message.role === 'parent' ? 'justify-end' : 'justify-start'"
      >
        <div
          class="max-w-[80%] whitespace-pre-wrap border px-3 py-2 text-sm leading-relaxed"
          :class="message.role === 'parent'
            ? 'border-[color:var(--color-cv-accent-muted)] bg-[color:var(--color-cv-accent-muted)] text-[color:var(--color-cv-text)]'
            : 'border-[color:var(--color-cv-border)] bg-[color:var(--color-cv-elevated)] text-[color:var(--color-cv-text)]'"
        >
          <span
            v-if="message.role === 'minna' && !message.content && thinking"
            class="breathing-line"
          >{{ t('parent.textChat.thinkingLine') }}</span>
          <template v-else>{{ message.content }}</template>
          <span v-if="message.role === 'minna' && (thinking || streaming) && message.content" class="cv-mono animate-pulse">▍</span>
        </div>
      </div>
    </section>

    <p v-if="errorMessage" class="mt-3 text-xs text-[color:var(--color-cv-danger)]">{{ errorMessage }}</p>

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

    <form class="mt-3 flex items-end gap-2 border-t border-[color:var(--color-cv-border)] pt-3" @submit.prevent="onSend">
      <div class="flex-1">
        <textarea
          ref="inputEl"
          v-model="draft"
          rows="2"
          class="w-full resize-none border border-[color:var(--color-cv-border)] bg-[color:var(--color-cv-elevated)] px-3 py-2 text-sm text-[color:var(--color-cv-text)] outline-none focus:border-[color:var(--color-cv-accent)]"
          :placeholder="t('parent.textChat.placeholder')"
          @keydown.enter.exact.prevent="onSend"
        />
        <div class="mt-1 flex items-center justify-between gap-2">
          <p v-if="emptyNote" class="text-xs text-[color:var(--color-cv-text-muted)]">{{ emptyNote }}</p>
          <span v-else></span>
          <span
            class="cv-mono text-[10px]"
            :class="overLimit ? 'text-[color:var(--color-cv-danger)]' : 'text-[color:var(--color-cv-text-muted)]'"
          >
            {{ draft.length }} / {{ MAX_INPUT_CHARS }}
          </span>
        </div>
        <p v-if="overLimit" class="mt-0.5 text-xs text-[color:var(--color-cv-danger)]">
          {{ t('parent.inputGuard.tooLong') }}
        </p>
      </div>
      <button
        type="submit"
        :disabled="thinking || streaming"
        class="cv-pi-button !text-sm disabled:opacity-40"
        :class="{ 'opacity-40': !canSend }"
      >
        {{ thinking || streaming ? t('parent.textChat.thinkingLine') : t('u.send') }}
      </button>
    </form>
  </main>
</template>

<style scoped>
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
  display: flex;
  align-items: center;
  min-height: 56px;
  border: 1px solid var(--color-cv-border);
  border-radius: 12px;
  background: var(--color-cv-elevated);
  padding: 8px 26px 8px 10px;
  text-align: left;
  cursor: pointer;
  transition: border-color 0.15s ease;
}

.preset-card:hover {
  border-color: var(--color-cv-accent);
}

.preset-title {
  font-size: 12.5px;
  line-height: 1.5;
  color: var(--color-cv-text);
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
  border: 1px solid var(--color-cv-border);
  background: var(--color-cv-accent-muted);
  color: var(--color-cv-accent);
  font-size: 10px;
  cursor: pointer;
}

.preset-send:hover {
  border-color: var(--color-cv-accent);
}

.preset-rail {
  display: flex;
  align-items: center;
  gap: 8px;
}

.rail-mark {
  flex: none;
  font-size: 11px;
  color: var(--color-cv-text-muted);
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
  border: 1px solid var(--color-cv-border);
  border-radius: 999px;
  background: var(--color-cv-elevated);
  color: var(--color-cv-text);
  font-size: 12px;
  padding: 5px 12px;
  cursor: pointer;
  white-space: nowrap;
}

.rail-chip:hover {
  border-color: var(--color-cv-accent);
}

.breathing-line {
  display: inline-block;
  animation: breathing 1.8s ease-in-out infinite;
  color: var(--color-cv-text-secondary);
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
