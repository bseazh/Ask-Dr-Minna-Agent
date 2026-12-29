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
//
// WP5 (O5): the device gate runs BEFORE the balance/ledger load, in the order
// network -> microphone -> everything else. A blocked gate never silently
// falls through to "start call": the parent gets a fix-it card with Retry and
// a way home. Browsing the catalog (/parent) never runs this gate.
import { computed, onMounted, onUnmounted, ref } from 'vue'
import ParentHeader from '../../components/parent/ParentHeader.vue'
import { useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import iconHourglassUrl from '../../assets/ref/icon-hourglass.png'
import iconShieldLockUrl from '../../assets/ref/icon-shield-lock.png'
import iconAiHeadUrl from '../../assets/ref/icon-ai-head.png'
import { getParentToken } from '../../services/parentAuth'
import {
  VOICE_LANGUAGES,
  saveVoiceLanguage,
  storedVoiceLanguage,
  type VoiceLanguage,
} from '../../constants/voiceLanguages'
import {
  admitL3Call,
  finishL3Call,
  getMyLedger,
  startEngineL3Call,
  type ParentApiError,
} from '../../services/sessionHooks'

const router = useRouter()
const { locale, t } = useI18n()
const zh = computed(() => locale.value.startsWith('zh'))

const preparing = ref(false)
const selectedLanguage = ref<VoiceLanguage>(storedVoiceLanguage())
const remainingSeconds = ref<number | null>(null)

function selectLanguage(code: VoiceLanguage) {
  selectedLanguage.value = code
  saveVoiceLanguage(code)
}
const duplicateCall = ref(false)
const degraded = ref(false)
const degradedCopy = ref('')
const errorMessage = ref('')

// Device gate state machine: 'checking' during the gate run, 'offline' /
// 'mic_denied' when a step blocks, 'ready' once both steps pass.
const checkState = ref<'checking' | 'offline' | 'mic_denied' | 'ready'>('checking')

/** Ask for the microphone once and release it immediately — the check is
 * about the permission, not about keeping the capture device busy. */
async function probeMicrophone(): Promise<boolean> {
  if (!navigator.mediaDevices?.getUserMedia) return false
  try {
    const stream = await navigator.mediaDevices.getUserMedia({ audio: true })
    stream.getTracks().forEach((track) => track.stop())
    return true
  } catch {
    return false
  }
}

async function runDeviceCheck(): Promise<void> {
  checkState.value = 'checking'
  if (!navigator.onLine) {
    checkState.value = 'offline'
    return
  }
  const micOk = await probeMicrophone()
  checkState.value = micOk ? 'ready' : 'mic_denied'
}

function handleConnectivityChange(): void {
  // Dropping offline blocks immediately; coming back online re-runs the gate
  // so the parent never sits on a stale "ready" screen.
  if (!navigator.onLine) checkState.value = 'offline'
  else void runDeviceCheck()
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
    saveVoiceLanguage(selectedLanguage.value)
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
  window.addEventListener('online', handleConnectivityChange)
  window.addEventListener('offline', handleConnectivityChange)
  // Gate first (network -> mic), balance after — the ledger is informational
  // and must not delay or mask a blocked device.
  await runDeviceCheck()
  try {
    const ledger = await getMyLedger()
    remainingSeconds.value = ledger.remaining_seconds
  } catch {
    // Balance is informational here; the admit re-checks it server-side.
  }
})

onUnmounted(() => {
  window.removeEventListener('online', handleConnectivityChange)
  window.removeEventListener('offline', handleConnectivityChange)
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

      <!-- WP5 device gate: fix-it cards block the start button entirely. -->
      <section v-if="checkState === 'offline'" class="prep-check" role="alert">
        <p class="check-title">{{ t('parent.prep.checkOfflineTitle') }}</p>
        <p class="check-copy">{{ t('parent.prep.checkOfflineCopy') }}</p>
        <div class="check-actions">
          <button type="button" class="primary check-retry" @click="runDeviceCheck">
            {{ t('parent.prep.checkRetry') }}
          </button>
        </div>
      </section>

      <section v-else-if="checkState === 'mic_denied'" class="prep-check" role="alert">
        <p class="check-title">{{ t('parent.prep.checkMicTitle') }}</p>
        <p class="check-copy">{{ t('parent.prep.checkMicCopy') }}</p>
        <p class="check-hint">{{ t('parent.prep.checkMicHint') }}</p>
        <div class="check-actions">
          <button type="button" class="primary check-retry" @click="runDeviceCheck">
            {{ t('parent.prep.checkRetry') }}
          </button>
        </div>
      </section>

      <p v-else-if="checkState === 'checking'" class="prep-checking" role="status">
        {{ t('parent.prep.checkChecking') }}
      </p>

      <!-- B12：三条规则改三张图标卡（A1 资产 icon-hourglass/shield-lock/ai-head），
           规则文案逐字不动（parent.prep.rule1-3）。 -->
      <section class="prep-rules" aria-live="polite">
        <div class="rule-card">
          <img class="rule-icon" :src="iconHourglassUrl" alt="" aria-hidden="true" />
          <p class="rule-text">{{ t('parent.prep.rule1') }}</p>
        </div>
        <div class="rule-card">
          <img class="rule-icon" :src="iconShieldLockUrl" alt="" aria-hidden="true" />
          <p class="rule-text">{{ t('parent.prep.rule2') }}</p>
        </div>
        <div class="rule-card">
          <img class="rule-icon" :src="iconAiHeadUrl" alt="" aria-hidden="true" />
          <p class="rule-text">{{ t('parent.prep.rule3') }}</p>
        </div>
      </section>

      <section class="prep-lang" :aria-label="t('parent.prep.callLangAria')">
        <p class="prep-lang-label">{{ t('parent.prep.callLangLabel') }}</p>
        <div class="prep-lang-group" role="radiogroup" :aria-label="t('parent.prep.callLangLabel')">
          <button
            v-for="opt in VOICE_LANGUAGES"
            :key="opt.code"
            type="button"
            role="radio"
            class="prep-lang-btn"
            :class="{ 'is-active': selectedLanguage === opt.code }"
            :aria-checked="selectedLanguage === opt.code"
            :aria-label="opt.aria"
            :data-testid="`prep-lang-${opt.code}`"
            @click="selectLanguage(opt.code)"
          >
            {{ opt.label }}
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
        v-else-if="checkState === 'ready'"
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
/* B12 modern 对齐（UI 对齐 07_WEBSITE）：390 移动基准 + ≥1280 桌面版式
   （标题宋体衬线，d13/d15 处理惯例）；三条规则改三张图标卡；颜色只引用
   token（hex 闸：本页 4 → 0）。功能不动：设备检查门、admit/降级/排队流。 */
.prep-page {
  min-height: 100dvh;
  background: var(--color-page);
  color: var(--color-body);
  font-family: var(--font-sans);
}

.prep-shell {
  margin: 0 auto;
  display: flex;
  min-height: 100dvh;
  max-width: 520px;
  flex-direction: column;
  padding: 24px 16px 32px;
  box-sizing: border-box;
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
  font-size: var(--text-title);
  font-weight: 600;
  line-height: 1.3;
  color: var(--color-heading);
  margin: 6px 0 6px;
}

.prep-sub {
  font-size: var(--text-note);
  line-height: 1.6;
  color: var(--color-secondary);
  margin: 0;
}

.prep-balance {
  font-size: 12px;
  color: var(--color-primary);
  margin: 10px 0 0;
}

.prep-check {
  margin-top: 16px;
  border: 1px solid var(--color-warn-border);
  border-radius: var(--radius-card);
  background: var(--color-card);
  box-shadow: var(--shadow-card);
  padding: 14px 16px;
}

.check-title {
  margin: 0 0 6px;
  font-size: 14px;
  font-weight: 700;
  color: var(--color-heading);
}

.check-copy {
  margin: 0;
  font-size: 13px;
  line-height: 1.6;
  color: var(--color-body);
}

.check-hint {
  margin: 8px 0 0;
  font-size: 12px;
  line-height: 1.6;
  color: var(--color-secondary);
}

.check-actions {
  margin-top: 12px;
}

.check-retry {
  margin-top: 0;
}

.prep-checking {
  margin: 16px 0 0;
  font-size: 12px;
  color: var(--color-secondary);
}

/* 三条规则 = 三张图标卡（移动纵排，≥1280 三列）。 */
.prep-rules {
  margin-top: 16px;
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.rule-card {
  display: flex;
  align-items: center;
  gap: 12px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-card);
  background: var(--color-card);
  box-shadow: var(--shadow-card);
  padding: 14px 16px;
}

.rule-icon {
  width: 40px;
  height: 40px;
  flex: none;
  object-fit: contain;
}

.rule-text {
  margin: 0;
  font-size: 13px;
  line-height: 1.6;
  color: var(--color-body);
}

.primary {
  margin-top: 20px;
  width: 100%;
  min-height: 50px;
  border: none;
  border-radius: var(--radius-pill);
  background: var(--color-primary);
  color: var(--color-card);
  font-family: inherit;
  font-size: 15px;
  font-weight: 600;
  cursor: pointer;
}

.primary:active {
  background: var(--color-primary-active);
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

/* 描边胶囊按参考惯例走主绿描边（d09/B4 语言），不再是灰线。 */
.ghost {
  border: 1px solid var(--color-primary);
  border-radius: var(--radius-pill);
  background: transparent;
  color: var(--color-primary);
  font-family: inherit;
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

.prep-lang {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.prep-lang-label {
  margin: 0;
  font-size: 13px;
  font-weight: 600;
  color: var(--color-secondary);
}

.prep-lang-group {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 8px;
}

.prep-lang-btn {
  padding: 10px 12px;
  border-radius: 12px;
  border: 1.5px solid var(--color-border);
  background: var(--color-panel);
  color: var(--color-body);
  font-family: inherit;
  font-size: 14px;
  font-weight: 600;
  cursor: pointer;
  transition: background 0.15s ease, border-color 0.15s ease, color 0.15s ease;
}

.prep-lang-btn.is-active {
  background: var(--color-primary);
  border-color: var(--color-primary);
  color: var(--color-card);
}

/* ---- 桌面（≥1280，AM8 断点纪律）：衬线大标题、规则卡三列 ---- */
@media (min-width: 1280px) {
  .prep-shell {
    max-width: 680px;
    padding: 36px 40px 48px;
  }

  .prep-title {
    font-family: var(--font-serif);
    font-size: 34px;
    font-weight: 700;
  }

  .prep-sub {
    font-size: 15px;
  }

  .prep-rules {
    display: grid;
    grid-template-columns: repeat(3, 1fr);
    gap: 14px;
  }

  .rule-card {
    flex-direction: column;
    align-items: flex-start;
    gap: 10px;
    padding: 18px;
  }

  .rule-icon {
    width: 48px;
    height: 48px;
  }
}
</style>
