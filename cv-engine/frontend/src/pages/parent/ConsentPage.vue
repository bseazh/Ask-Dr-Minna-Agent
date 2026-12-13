<script setup lang="ts">
// Disclaimer & informed consent gate (Spec 02 M2). Both language summaries are
// always rendered so the parent can read either version before accepting.
// WP4.1 (customer mockup mobile-consent.png): the policy body renders as three
// explainer cards (avatar / data / names) when the backend groups it; a flat
// numbered list remains the fallback so reworded copy can never misplace a line.
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import {
  acceptConsent,
  getLatestConsent,
  type ConsentGroup,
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

const zh = computed(() => locale.value.startsWith('zh'))

const groups = computed<ConsentGroup[]>(() => policy.value?.groups ?? [])

const items = computed<string[]>(() => {
  if (!policy.value) return []
  const zhItems = policy.value.body_zh ?? []
  const enItems = policy.value.body_en ?? []
  return zh.value ? zhItems : enItems.length ? enItems : zhItems
})

function groupTitle(group: ConsentGroup): string {
  return zh.value ? group.title_zh : group.title_en || group.title_zh
}

function groupItems(group: ConsentGroup): string[] {
  return zh.value ? group.items_zh : group.items_en.length ? group.items_en : group.items_zh
}

/** Line-drawing icon per card, matching the customer mockup set. */
function groupIcon(group: ConsentGroup): string {
  return group.key
}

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
      <p class="brand-wordmark">Ask Dr Minna</p>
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

        <!-- Three explainer cards (customer mockup): icon + heading + lines. -->
        <div v-if="groups.length" class="consent-groups">
          <article v-for="group in groups" :key="group.key" class="consent-group">
            <span class="group-icon" aria-hidden="true">
              <!-- Head + spark: the avatar itself -->
              <svg v-if="groupIcon(group) === 'avatar'" viewBox="0 0 48 48" fill="none">
                <path d="M14 40v-6.5C10.8 30.7 9 26.6 9 22.2 9 14.4 15.7 8 24 8s15 6.4 15 14.2c0 4.4-1.8 8.5-5 11.3V40" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"/>
                <path d="M24 17l1.9 4.1 4.1 1.9-4.1 1.9L24 29l-1.9-4.1-4.1-1.9 4.1-1.9L24 17z" stroke="currentColor" stroke-width="2.2" stroke-linejoin="round"/>
              </svg>
              <!-- Shield + lock: how the data is kept -->
              <svg v-else-if="groupIcon(group) === 'data'" viewBox="0 0 48 48" fill="none">
                <path d="M24 6l14 5.5v10.2c0 8.8-5.8 15.6-14 20.3-8.2-4.7-14-11.5-14-20.3V11.5L24 6z" stroke="currentColor" stroke-width="2.6" stroke-linejoin="round"/>
                <rect x="18" y="22" width="12" height="9" rx="2" stroke="currentColor" stroke-width="2.2"/>
                <path d="M20.5 22v-3a3.5 3.5 0 017 0v3" stroke="currentColor" stroke-width="2.2"/>
              </svg>
              <!-- Two people: what to call each other -->
              <svg v-else viewBox="0 0 48 48" fill="none">
                <circle cx="17" cy="17" r="6" stroke="currentColor" stroke-width="2.6"/>
                <path d="M7 38c0-5.5 4.5-10 10-10s10 4.5 10 10" stroke="currentColor" stroke-width="2.6" stroke-linecap="round"/>
                <circle cx="33" cy="15" r="5" stroke="currentColor" stroke-width="2.6"/>
                <path d="M31 27.5c5-.9 10 2.7 10 8.5" stroke="currentColor" stroke-width="2.6" stroke-linecap="round"/>
              </svg>
            </span>
            <div class="group-body">
              <h2 class="group-title">{{ groupTitle(group) }}</h2>
              <p v-for="(item, index) in groupItems(group)" :key="index" class="group-item">{{ item }}</p>
            </div>
          </article>
        </div>

        <!-- Fallback: flat list (grouping unavailable — never misplace a line). -->
        <ol v-else-if="items.length" class="consent-items">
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

/* Customer mockup: the three explainer cards sit directly on the page
   background, so this shell is a plain container rather than a card. */
.consent-card {
  width: 100%;
  max-width: 375px;
  padding: 8px 4px 20px;
}

.brand-wordmark {
  margin: 0 0 12px;
  text-align: center;
  font-size: 26px;
  font-weight: 700;
  letter-spacing: 0.01em;
  color: var(--color-primary);
}

.page-mark {
  margin: 0 0 10px;
  text-align: center;
  font-family: 'Azeret Mono', ui-monospace, monospace;
  font-size: 11px;
  letter-spacing: 0.18em;
  text-transform: uppercase;
  color: var(--color-secondary);
}

.consent-title {
  margin: 0 0 14px;
  text-align: center;
  font-size: 24px;
  color: var(--color-heading);
  font-weight: 700;
}

/* ---- three explainer cards (customer mockup mobile-consent.png) ---- */
.consent-groups {
  margin-top: 16px;
  display: grid;
  gap: 12px;
}

.consent-group {
  display: flex;
  align-items: flex-start;
  gap: 14px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-card);
  background: var(--color-card);
  padding: 16px 14px;
}

.group-icon {
  flex: none;
  width: 44px;
  height: 44px;
  color: var(--color-primary);
}

.group-icon svg {
  width: 100%;
  height: 100%;
}

.group-body {
  min-width: 0;
}

.group-title {
  margin: 2px 0 6px;
  font-size: 15px;
  color: var(--color-heading);
  font-weight: 700;
}

.group-item {
  margin: 0 0 6px;
  font-size: 13px;
  line-height: 1.7;
  color: var(--color-body);
}

.group-item:last-child {
  margin-bottom: 0;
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
