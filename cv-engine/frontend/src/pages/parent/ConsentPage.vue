<script setup lang="ts">
// Disclaimer & informed consent gate (Spec 02 M2). Both language summaries are
// always rendered so the parent can read either version before accepting.
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import {
  acceptConsent,
  getLatestConsent,
  type ConsentLatest,
  type ParentApiError,
} from '../../services/parentAuth'

const { locale, t } = useI18n()
const router = useRouter()

const policy = ref<ConsentLatest | null>(null)
const agreed = ref(false)
const loading = ref(true)
const submitting = ref(false)
const errorMessage = ref('')

const items = computed<string[]>(() => {
  if (!policy.value) return []
  const zhItems = policy.value.body_zh ?? []
  const enItems = policy.value.body_en ?? []
  return locale.value.startsWith('zh') ? zhItems : enItems.length ? enItems : zhItems
})

onMounted(async () => {
  try {
    policy.value = await getLatestConsent()
  } catch (error) {
    const apiError = error as ParentApiError
    errorMessage.value =
      apiError?.status === 0 ? t('u.netOffline') : t('parent.consent.loadFailed')
  } finally {
    loading.value = false
  }
})

async function onAccept() {
  if (!agreed.value || submitting.value) return
  submitting.value = true
  errorMessage.value = ''
  try {
    await acceptConsent()
    // Spec 12: after agreeing, land on the parent home (the redirect hint
    // wins when the gate was hit mid-navigation).
    const redirect = typeof router.currentRoute.value.query.redirect === 'string'
      ? router.currentRoute.value.query.redirect
      : ''
    void router.push(redirect || '/parent')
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
    <section class="consent-card">
      <p class="page-mark">
        {{ t('parent.consent.versionLabel') }} · {{ policy?.policy_version ?? '—' }}
      </p>
      <h1 class="consent-title">
        {{ policy ? (locale.startsWith('zh') ? policy.title_zh : policy.title_en) : t('parent.consent.title') }}
      </h1>

      <p v-if="loading" class="state-line">{{ t('u.loading') }}</p>

      <template v-else>
        <blockquote class="summary-line">{{ policy?.summary_zh }}</blockquote>
        <blockquote class="summary-line alt">{{ policy?.summary_en }}</blockquote>

        <ol v-if="items.length" class="consent-items">
          <li v-for="(item, index) in items" :key="index">{{ item }}</li>
        </ol>

        <label class="agree-row">
          <input v-model="agreed" type="checkbox" class="agree-check">
          <span>{{ t('parent.consent.agreeCheckbox') }}</span>
        </label>

        <p v-if="errorMessage" class="error-line">{{ errorMessage }}</p>

        <div class="submit-row">
          <button
            type="button"
            :disabled="!agreed || submitting"
            class="submit-button"
            @click="onAccept"
          >
            {{ submitting ? t('parent.consent.submitting') : t('parent.consent.submit') }}
          </button>
          <span class="withdraw-note">{{ t('parent.consent.withdrawNote') }}</span>
        </div>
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
  padding: 24px 16px 40px;
  background: var(--color-page);
  color: var(--color-body);
  font-family: 'Noto Serif SC', 'Songti SC', serif;
  box-sizing: border-box;
}

.consent-card {
  width: 100%;
  max-width: 375px;
  background: var(--color-card);
  border: 1px solid var(--color-border);
  border-radius: 18px;
  padding: 22px 18px 20px;
}

.page-mark {
  margin: 0 0 10px;
  font-family: 'Azeret Mono', ui-monospace, monospace;
  font-size: 11px;
  letter-spacing: 0.18em;
  text-transform: uppercase;
  color: var(--color-secondary);
}

.consent-title {
  margin: 0 0 14px;
  font-size: 22px;
  color: var(--color-heading);
  font-weight: 600;
}

.state-line {
  margin: 12px 0;
  font-size: 13px;
  color: var(--color-secondary);
}

.summary-line {
  margin: 0 0 10px;
  border-left: 2px solid var(--color-primary);
  padding-left: 10px;
  font-size: 13px;
  line-height: 1.7;
  color: var(--color-body);
}

.summary-line.alt {
  border-left-color: var(--color-border);
  color: var(--color-secondary);
}

.consent-items {
  margin: 14px 0 0;
  padding-left: 20px;
  display: grid;
  gap: 8px;
  font-size: 13px;
  line-height: 1.7;
  color: var(--color-body);
}

.agree-row {
  margin-top: 18px;
  display: flex;
  align-items: flex-start;
  gap: 10px;
  font-size: 13px;
  line-height: 1.6;
  color: var(--color-body);
}

.agree-check {
  margin-top: 3px;
  width: 16px;
  height: 16px;
  accent-color: var(--color-primary);
}

.error-line {
  margin: 12px 0 0;
  font-size: 12px;
  color: var(--color-urgent);
}

.submit-row {
  margin-top: 18px;
  display: grid;
  gap: 8px;
}

.submit-button {
  border: none;
  border-radius: 999px;
  padding: 12px 20px;
  font-size: 15px;
  font-family: inherit;
  color: var(--color-card);
  background: var(--color-primary);
  cursor: pointer;
}

.submit-button:disabled {
  opacity: 0.45;
}

.submit-button:active {
  background: var(--color-primary-active);
}

.withdraw-note {
  font-size: 11px;
  line-height: 1.6;
  color: var(--color-secondary);
}
</style>
