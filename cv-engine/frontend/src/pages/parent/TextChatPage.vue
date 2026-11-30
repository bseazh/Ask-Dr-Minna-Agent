<script setup lang="ts">
// L1 pure-text Q&A page (Spec 03 ladder stage 1). Streams POST /chat/text via SSE.
// A 403 CONSENT_REQUIRED is funnelled to /consent by parentAuth automatically.
import { computed, nextTick, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { streamChatText, type ParentApiError } from '../../services/parentAuth'

const { t } = useI18n()

interface ChatBubble {
  id: number
  role: 'parent' | 'minna'
  content: string
}

const messages = ref<ChatBubble[]>([])
const draft = ref('')
const thinking = ref(false)
const streaming = ref(false)
const errorMessage = ref('')
const listEl = ref<HTMLElement | null>(null)

let bubbleId = 0

const canSend = computed(() => draft.value.trim().length > 0 && !thinking.value && !streaming.value)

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

async function onSend() {
  const text = draft.value.trim()
  if (!text || thinking.value || streaming.value) return
  errorMessage.value = ''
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
      <p
        v-if="messages.length === 0"
        class="cv-mono mt-10 text-center text-xs text-[color:var(--color-cv-text-muted)]"
      >
        {{ t('parent.textChat.emptyHint') }}
      </p>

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
          {{ message.content }}<span v-if="message.role === 'minna' && (thinking || streaming)" class="cv-mono animate-pulse">▍</span>
        </div>
      </div>
    </section>

    <p v-if="errorMessage" class="mt-3 text-xs text-[color:var(--color-cv-danger)]">{{ errorMessage }}</p>

    <form class="mt-3 flex items-end gap-2 border-t border-[color:var(--color-cv-border)] pt-3" @submit.prevent="onSend">
      <textarea
        v-model="draft"
        rows="2"
        class="w-full resize-none border border-[color:var(--color-cv-border)] bg-[color:var(--color-cv-elevated)] px-3 py-2 text-sm text-[color:var(--color-cv-text)] outline-none focus:border-[color:var(--color-cv-accent)]"
        :placeholder="t('parent.textChat.placeholder')"
        @keydown.enter.exact.prevent="onSend"
      />
      <button
        type="submit"
        :disabled="!canSend"
        class="cv-pi-button !text-sm disabled:opacity-40"
      >
        {{ thinking || streaming ? t('parent.textChat.replying') : t('u.send') }}
      </button>
    </form>
  </main>
</template>
