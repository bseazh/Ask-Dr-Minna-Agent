<script setup lang="ts">
// L3 digital-human prep page (Spec 05 Step 3, M4). Fixed copy explains what a
// video call costs BEFORE the parent spends any of the monthly 20 minutes:
// lip-sync video, the monthly minute pool, and the "clock starts on your first
// spoken word" rule (the greeting is free).
//
// 开始通话 -> POST /sessions/admit {avatar_video}:
//   ready          -> close the prep admit row at 0s, mint the engine room,
//                     hop to /session/:id (engine hooks own the ledger there)
//   queued         -> /parent/queue (QueuePage polls the same admit)
//   degraded_audio -> free audio fallback options, never a dead end
//   409 DUPLICATE_ACTIVE_SESSION -> gentle "one call at a time" notice
//
// The prep admit row is ended at 0 seconds right after admission so the M9
// one-active-call check cannot reject the engine's own hook admit; the real
// deduction lives on the engine session id only.
import { computed, onMounted, ref } from 'vue'
import ParentHeader from '../../components/parent/ParentHeader.vue'
import { useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { getParentToken } from '../../services/parentAuth'
import {
  admitL3Call,
  finishL3Call,
  getMyLedger,
  startEngineL3Call,
  type ParentApiError,
} from '../../services/sessionHooks'
import {
  PARENT_PROMPT_PRESETS,
  presetTitle,
  savePrepTopic,
} from '../../constants/parentPromptPresets'

const router = useRouter()
const { locale, t } = useI18n()
const zh = computed(() => locale.value.startsWith('zh'))

const preparing = ref(false)
const remainingSeconds = ref<number | null>(null)
const duplicateCall = ref(false)
const degraded = ref(false)
const degradedCopy = ref('')
const errorMessage = ref('')
// Optional "what do you want to talk about today?" tag (Wave 8-B): written to
// sessionStorage so SessionPage can greet the parent with the chosen topic.
const selectedTopic = ref('')

function toggleTopic(topic: string) {
  selectedTopic.value = selectedTopic.value === topic ? '' : topic
  savePrepTopic(selectedTopic.value || null)
}

const remainingText = computed(() => {
  if (remainingSeconds.value === null) return ''
  const total = Math.max(0, remainingSeconds.value)
  const minutes = Math.floor(total / 60)
  const seconds = total % 60
  if (minutes > 0) return t('parent.prep.balanceMs', { m: minutes, s: seconds })
  return t('parent.prep.balanceS', { s: seconds })
})

function friendlyError(error: unknown): string {
  const apiError = error as ParentApiError
  if (apiError?.status === 0) return t('u.netOffline')
  if (apiError?.status === 409 || apiError?.code === 'DUPLICATE_ACTIVE_SESSION') {
    duplicateCall.value = true
    return t('parent.prep.errDuplicate')
  }
  if (apiError?.status === 401) return t('u.sessionExpired')
  return t('parent.prep.errConnect')
}

async function startCall() {
  if (preparing.value) return
  preparing.value = true
  errorMessage.value = ''
  duplicateCall.value = false
  degraded.value = false
  try {
    const admitted = await admitL3Call()
    remainingSeconds.value = admitted.remaining_seconds
    if (admitted.status === 'degraded_audio') {
      degraded.value = true
      // The backend copy is Simplified Chinese only (copy_zh); Chinese locales
      // show it verbatim (prototype wording wins), other locales fall back to
      // the i18n text so the fallback never becomes a dead end.
      degradedCopy.value = zh.value ? admitted.copy_zh || t('parent.prep.degradedFallback') : t('parent.prep.degradedFallback')
      return
    }
    if (admitted.status === 'queued') {
      router.push('/parent/queue')
      return
    }
    // ready: close the prep row at 0s so the engine hook admit is never
    // rejected as a duplicate, then mint the engine room. Wave 10 M-E2:
    // land on the cream parent call stage (the dark /session/:id page
    // stays reserved for the /minna/baidu vendor smoke).
    await finishL3Call(admitted.session_id, 0, 'prep_gate').catch(() => {})
    const call = await startEngineL3Call('/parent')
    router.push(`/parent/avatar-call/${call.engine_session_id}`)
  } catch (error) {
    errorMessage.value = friendlyError(error)
  } finally {
    preparing.value = false
  }
}

onMounted(async () => {
  // /parent/call-prep is not covered by the catalog guard (router is owned by
  // the platform track), so the page enforces the parent login itself.
  if (!getParentToken()) {
    router.replace({ path: '/login', query: { redirect: '/parent/call-prep' } })
    return
  }
  try {
    const ledger = await getMyLedger()
    remainingSeconds.value = ledger.remaining_seconds
  } catch {
    // Balance is informational here; the admit re-checks it server-side.
  }
})
</script>

<template>
  <ParentHeader />
  <main class="prep-page">
    <div class="prep-shell">
      <header class="prep-header">
        <p class="prep-kicker">Ask Dr Minna</p>
        <h1 class="prep-title">{{ t('parent.prep.title') }}</h1>
        <p class="prep-sub">{{ t('parent.prep.sub') }}</p>
        <p v-if="remainingText" class="prep-balance">{{ remainingText }}</p>
      </header>

      <section class="prep-rules" aria-live="polite">
        <div class="rule">
          <span class="rule-index">1</span>
          <p class="rule-text">{{ t('parent.prep.rule1') }}</p>
        </div>
        <div class="rule">
          <span class="rule-index">2</span>
          <p class="rule-text">{{ t('parent.prep.rule2') }}</p>
        </div>
        <div class="rule">
          <span class="rule-index">3</span>
          <p class="rule-text">{{ t('parent.prep.rule3') }}</p>
        </div>
      </section>

      <!-- Optional topic picker (Wave 8-B): skippable, remembered for SessionPage -->
      <section class="prep-topics" :aria-label="t('parent.prompts.prepTopicTitle')">
        <p class="topics-title">
          {{ t('parent.prompts.prepTopicTitle') }}
          <span class="topics-optional">{{ t('parent.prompts.prepTopicOptional') }}</span>
        </p>
        <div class="topics-chips">
          <button
            v-for="preset in PARENT_PROMPT_PRESETS"
            :key="preset.id"
            type="button"
            class="topic-chip"
            :class="{ 'topic-chip--active': selectedTopic === presetTitle(preset, locale) }"
            :aria-pressed="selectedTopic === presetTitle(preset, locale)"
            @click="toggleTopic(presetTitle(preset, locale))"
          >
            {{ presetTitle(preset, locale) }}
          </button>
        </div>
      </section>

      <section v-if="degraded" class="prep-degraded">
        <p class="degraded-copy">{{ degradedCopy }}</p>
        <button type="button" class="primary" @click="router.push('/parent/voice')">
          {{ t('parent.prep.continueVoice') }}
        </button>
      </section>

      <button
        v-else
        type="button"
        class="primary"
        :disabled="preparing"
        @click="startCall"
      >
        {{ preparing ? t('parent.prep.preparing') : t('parent.prep.start') }}
      </button>

      <p v-if="duplicateCall" class="prep-notice" role="alert">{{ errorMessage }}</p>
      <p v-else-if="errorMessage" class="prep-error" role="alert">{{ errorMessage }}</p>

      <div class="prep-footer">
        <button type="button" class="ghost" @click="router.push('/parent')">
          {{ t('parent.prep.backHome') }}
        </button>
        <p class="prep-hint">{{ t('parent.prep.hint') }}</p>
      </div>
    </div>
  </main>
</template>

<style scoped>
/* Soft green on cream white, 375px mobile-first (same family as /parent/voice). */
.prep-page {
  min-height: 100vh;
  background: var(--color-page);
  color: var(--color-body);
  font-family: 'Inter', system-ui, -apple-system, sans-serif;
}

.prep-shell {
  margin: 0 auto;
  display: flex;
  min-height: 100vh;
  max-width: 375px;
  flex-direction: column;
  padding: 24px 16px 28px;
}

.prep-header {
  border-bottom: 1px solid var(--color-border);
  padding-bottom: 14px;
}

.prep-kicker {
  font-size: 11px;
  letter-spacing: 0.18em;
  text-transform: uppercase;
  color: var(--color-secondary);
  margin: 0;
}

.prep-title {
  font-size: 21px;
  font-weight: 700;
  color: var(--color-heading);
  margin: 6px 0 6px;
}

.prep-sub {
  font-size: 13px;
  line-height: 1.6;
  color: var(--color-secondary);
  margin: 0;
}

.prep-balance {
  font-size: 12px;
  color: var(--color-primary);
  margin: 10px 0 0;
}

.prep-rules {
  margin-top: 16px;
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.rule {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  border: 1px solid var(--color-border);
  border-radius: 14px;
  background: var(--color-card);
  padding: 12px 14px;
}

.rule-index {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 20px;
  height: 20px;
  flex: none;
  border-radius: 999px;
  background: var(--color-panel);
  color: var(--color-heading);
  font-size: 11px;
  font-weight: 700;
}

.rule-text {
  margin: 0;
  font-size: 13px;
  line-height: 1.6;
  color: var(--color-body);
}

.prep-topics {
  margin-top: 16px;
}

.topics-title {
  margin: 0 0 8px;
  font-size: 13px;
  color: var(--color-heading);
}

.topics-optional {
  margin-left: 6px;
  font-size: 11px;
  color: var(--color-secondary);
}

.topics-chips {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

.topic-chip {
  border: 1px solid var(--color-border);
  border-radius: 999px;
  background: var(--color-card);
  color: var(--color-body);
  font-size: 12px;
  padding: 7px 13px;
  cursor: pointer;
}

.topic-chip--active {
  border-color: var(--color-primary);
  background: var(--color-panel);
  color: var(--color-heading);
  font-weight: 600;
}

.primary {
  margin-top: 20px;
  width: 100%;
  min-height: 50px;
  border: none;
  border-radius: 999px;
  background: var(--color-primary);
  color: var(--color-card);
  font-size: 15px;
  font-weight: 600;
  cursor: pointer;
}

.primary:disabled {
  background: var(--color-disabled);
  cursor: not-allowed;
}

.prep-degraded {
  margin-top: 20px;
}

.degraded-copy {
  margin: 0 0 12px;
  font-size: 13px;
  line-height: 1.6;
  color: var(--color-body);
  text-align: center;
}

.prep-notice,
.prep-error {
  margin: 12px 0 0;
  font-size: 12px;
  line-height: 1.6;
  text-align: center;
}

.prep-notice {
  color: var(--color-warn);
}

.prep-error {
  color: var(--color-urgent);
}

.prep-footer {
  margin-top: auto;
  padding-top: 20px;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 10px;
}

.ghost {
  border: 1px solid var(--color-border);
  border-radius: 999px;
  background: transparent;
  color: var(--color-secondary);
  font-size: 13px;
  padding: 10px 18px;
  cursor: pointer;
}

.prep-hint {
  margin: 0;
  font-size: 11px;
  color: var(--color-secondary);
  text-align: center;
}
</style>
