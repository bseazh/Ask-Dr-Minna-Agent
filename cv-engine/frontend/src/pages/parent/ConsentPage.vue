<script setup lang="ts">
// Consent gate aligned 1:1 to the customer-approved reference (07_WEBSITE
// d08 / m05, Task B3): centered serif wordmark → H1 → three icon cards with
// the verbatim approved copy (关于 AI 分身 / 关于你的资料 / 关于称呼) → the
// optional 「你希望 AI 分身怎么称呼你？」 input (≤12 chars, rides the accept
// payload and is stored by the backend for B8's greeting) → the verbatim
// checkbox line → 同意并继续 (disabled until ticked). The old bilingual
// preamble (summary_zh/summary_en) and the backend-grouped long policy list
// are gone: the reference cards ARE the approved wording.
//
// Already-consented visits (白屏 fix, A4 pin): getLatestConsent answers
// `accepted` for a bearer caller, and the page then renders a
// 「你已同意，可以开始使用」 fallback card instead of the form or a blank
// page; every navigation off this page uses router.replace so the back
// button can never bounce the parent into a /parent ⇄ /consent loop.
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import LocaleSwitcher from '../../components/parent/LocaleSwitcher.vue'
// 参考资产（A1 拷入 src/assets/ref，保留参考原名）：三张卡的线性图标。
import iconAiHeadUrl from '../../assets/ref/icon-ai-head.png'
import iconShieldLockUrl from '../../assets/ref/icon-shield-lock.png'
import iconPeopleUrl from '../../assets/ref/icon-people.png'
import {
  acceptConsent,
  getLatestConsent,
  type ConsentLatest,
  type ParentApiError,
} from '../../services/parentAuth'

const { t } = useI18n()
// H1 (fix round 1, 2026-12-24 review): renders t('parent.consent.title') in
// every state — it must NEVER derive from the policy payload. The first B3
// cut computed the heading from the payload's zh title unconditionally, so
// after load en-US / zh-TW parents read a simplified-Chinese H1. Post-B3
// this page's copy (cards, checkbox, label) is i18n-driven anyway; zh-TW
// also gets its proper traditional title, which the backend payload has no
// field for. If the backend ever rewords the policy title (WP7 flow),
// messages.ts parent.consent.title must be re-synced with it — pinned by
// tests/unit/consentPage.test.ts.
const router = useRouter()

const policy = ref<ConsentLatest | null>(null)
const agreed = ref(false)
const loading = ref(true)
const submitting = ref(false)
const errorMessage = ref('')
const alreadyAccepted = ref(false)
const nickname = ref('')

/** The three reference cards; copy comes verbatim from the approved texts
 * via i18n (d08/m05), icons from the copied reference asset set. */
const cards = computed(() => [
  { icon: iconAiHeadUrl, title: t('parent.consent.cardAiTitle'), body: t('parent.consent.cardAiBody') },
  { icon: iconShieldLockUrl, title: t('parent.consent.cardDataTitle'), body: t('parent.consent.cardDataBody') },
  { icon: iconPeopleUrl, title: t('parent.consent.cardNamesTitle'), body: t('parent.consent.cardNamesBody') },
])

onMounted(async () => {
  try {
    policy.value = await getLatestConsent()
    // 白屏兜底（A4）：已同意的家长再进 consent 一律是「已同意」卡，不是表单。
    alreadyAccepted.value = policy.value.accepted === true
  } catch (error) {
    const apiError = error as ParentApiError
    errorMessage.value =
      apiError?.status === 0 ? t('u.netOffline') : t('parent.consent.loadFailed')
  } finally {
    loading.value = false
  }
})

/** Every exit from this page is a replace: no history entry pointing back at
 * the gate, so /parent → back can never re-open the consent loop. */
function goAfterAccept(): void {
  const redirect = typeof router.currentRoute.value.query.redirect === 'string'
    ? router.currentRoute.value.query.redirect
    : ''
  void router.replace(redirect || '/parent')
}

async function onAccept() {
  if (!agreed.value || submitting.value) return
  submitting.value = true
  errorMessage.value = ''
  try {
    await acceptConsent(nickname.value)
    // Spec 12: after agreeing, land on the parent home (the redirect hint
    // wins when the gate was hit mid-navigation).
    goAfterAccept()
  } catch (error) {
    const apiError = error as ParentApiError
    errorMessage.value =
      apiError?.code === 'STALE_POLICY_VERSION'
        ? t('parent.consent.errStale')
        : t('parent.consent.errSubmit')
  } finally {
    submitting.value = false
  }
}
</script>

<template>
  <main class="consent-page">
    <section class="consent-shell">
      <div class="consent-topbar">
        <p class="brand-wordmark">Ask Dr Minna</p>
        <LocaleSwitcher />
      </div>

      <h1 v-if="loading" class="consent-title">{{ t('parent.consent.title') }}</h1>
      <p v-if="loading" class="state-line">{{ t('u.loading') }}</p>

      <!-- Already accepted: the fallback card (never the form, never blank). -->
      <template v-else-if="alreadyAccepted">
        <h1 class="consent-title">{{ t('parent.consent.acceptedTitle') }}</h1>
        <div class="accepted-card">
          <button type="button" class="submit-button" @click="goAfterAccept">
            {{ t('parent.consent.acceptedCta') }}
          </button>
        </div>
      </template>

      <template v-else>
        <h1 class="consent-title">{{ t('parent.consent.title') }}</h1>

        <!-- Load failure (offline / API down): plain error line, no fake form. -->
        <p v-if="errorMessage && !policy" class="error-line">{{ errorMessage }}</p>

        <template v-else-if="policy">
          <!-- Three reference cards (d08/m05): icon left, copy right. -->
          <div class="ref-cards">
            <article v-for="card in cards" :key="card.title" class="ref-card">
              <img class="card-icon" :src="card.icon" alt="" aria-hidden="true">
              <div class="card-copy">
                <h2 class="card-title">{{ card.title }}</h2>
                <p class="card-body">{{ card.body }}</p>
              </div>
            </article>
          </div>

          <label class="nick-label" for="consent-nickname">
            {{ t('parent.consent.nicknameLabel') }}
          </label>
          <input
            id="consent-nickname"
            v-model="nickname"
            class="nick-input"
            type="text"
            maxlength="12"
            :aria-label="t('parent.consent.nicknameLabel')"
            autocomplete="off"
          >

          <label class="agree-row">
            <input v-model="agreed" type="checkbox" class="agree-check">
            <span>{{ t('parent.consent.agreeCheckbox') }}</span>
          </label>

          <p v-if="errorMessage" class="error-line">{{ errorMessage }}</p>

          <button
            type="button"
            :disabled="!agreed || submitting"
            class="submit-button"
            @click="onAccept"
          >
            {{ submitting ? t('parent.consent.submitting') : t('parent.consent.submit') }}
          </button>
        </template>
      </template>
    </section>
  </main>
</template>

<style scoped>
.consent-page {
  min-height: 100vh;
  display: flex;
  align-items: flex-start;
  justify-content: center;
  padding: 40px 20px 64px;
  background: var(--color-page);
  color: var(--color-body);
  font-family: var(--font-sans);
  box-sizing: border-box;
}

.consent-shell {
  width: 100%;
  max-width: 760px;
  display: grid;
  justify-items: stretch;
}

/* d08/m05: the serif wordmark sits centered above the page title. */
.consent-topbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 12px;
}

.consent-topbar .brand-wordmark {
  margin: 0;
}

.brand-wordmark {
  margin: 0 0 18px;
  text-align: center;
  font-family: var(--font-serif);
  font-size: 30px;
  font-weight: 500;
  letter-spacing: 0.01em;
  color: var(--color-wordmark);
}

.consent-title {
  margin: 0 0 26px;
  text-align: center;
  font-size: var(--text-title);
  color: var(--color-heading);
  font-weight: 600;
}

.state-line {
  margin: 0;
  text-align: center;
  font-size: var(--text-note);
  color: var(--color-secondary);
}

/* ---- three reference cards (d08/m05) ---- */
.ref-cards {
  display: grid;
  gap: 14px;
}

.ref-card {
  display: flex;
  align-items: flex-start;
  gap: 18px;
  border-radius: var(--radius-card);
  background: var(--color-card);
  box-shadow: var(--shadow-card);
  padding: 22px 20px;
}

.card-icon {
  flex: none;
  width: 56px;
  height: 56px;
  object-fit: contain;
}

.card-copy {
  min-width: 0;
}

.card-title {
  margin: 2px 0 8px;
  font-size: 18px;
  color: var(--color-primary);
  font-weight: 600;
}

.card-body {
  margin: 0;
  font-size: 15px;
  line-height: 1.75;
  color: var(--color-body);
}

/* ---- nickname (称呼) input ---- */
.nick-label {
  margin: 26px 0 12px;
  font-size: 17px;
  font-weight: 600;
  color: var(--color-primary);
}

.nick-input {
  width: 100%;
  box-sizing: border-box;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-pill);
  background: var(--color-panel);
  padding: 12px 20px;
  font-size: 16px;
  font-family: inherit;
  color: var(--color-heading);
  outline: none;
}

.nick-input:focus {
  border-color: var(--color-primary);
}

/* ---- agree checkbox ---- */
.agree-row {
  margin-top: 20px;
  display: flex;
  align-items: flex-start;
  gap: 10px;
  font-size: 15px;
  line-height: 1.6;
  color: var(--color-heading);
  cursor: pointer;
}

.agree-check {
  margin-top: 3px;
  flex: none;
  width: 18px;
  height: 18px;
  accent-color: var(--color-primary);
}

.error-line {
  margin: 12px 0 0;
  font-size: 13px;
  color: var(--color-urgent);
}

/* ---- submit + accepted-card ---- */
.submit-button {
  margin-top: 22px;
  width: 100%;
  border: none;
  border-radius: var(--radius-pill);
  padding: 14px 20px;
  font-size: 17px;
  font-family: inherit;
  color: var(--color-footer-text);
  background: var(--color-primary);
  cursor: pointer;
}

.submit-button:disabled {
  opacity: 0.45;
  cursor: default;
}

.submit-button:active {
  background: var(--color-primary-active);
}

.accepted-card {
  display: grid;
  justify-items: center;
  gap: 14px;
  border-radius: var(--radius-card);
  background: var(--color-card);
  box-shadow: var(--shadow-card);
  padding: 30px 24px;
}

.accepted-card .submit-button {
  margin-top: 0;
  width: auto;
  min-width: 220px;
}
</style>
