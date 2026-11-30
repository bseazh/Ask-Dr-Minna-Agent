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
    void router.push('/parent/chat')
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
  <main class="min-h-screen flex items-start justify-center px-4 py-10">
    <section class="w-full max-w-2xl border border-[color:var(--color-cv-border)] bg-[color:var(--color-cv-surface)] p-8">
      <p class="cv-mono text-xs uppercase tracking-widest text-[color:var(--color-cv-text-secondary)]">
        {{ t('parent.consent.versionLabel') }} · {{ policy?.policy_version ?? '—' }}
      </p>
      <h1 class="cv-display-title mt-2 text-2xl text-[color:var(--color-cv-text)]">
        {{ policy ? (locale.startsWith('zh') ? policy.title_zh : policy.title_en) : t('parent.consent.title') }}
      </h1>

      <p v-if="loading" class="mt-4 text-sm text-[color:var(--color-cv-text-secondary)]">
        {{ t('u.loading') }}
      </p>

      <template v-else>
        <div class="mt-4 space-y-4">
          <blockquote class="border-l-2 border-[color:var(--color-cv-accent)] pl-3 text-sm leading-relaxed text-[color:var(--color-cv-text)]">
            {{ policy?.summary_zh }}
          </blockquote>
          <blockquote class="border-l-2 border-[color:var(--color-cv-border)] pl-3 text-sm leading-relaxed text-[color:var(--color-cv-text-secondary)]">
            {{ policy?.summary_en }}
          </blockquote>
        </div>

        <ol v-if="items.length" class="mt-6 list-decimal space-y-2 pl-5 text-sm leading-relaxed text-[color:var(--color-cv-text)]">
          <li v-for="(item, index) in items" :key="index">{{ item }}</li>
        </ol>

        <label class="mt-8 flex items-start gap-3 text-sm text-[color:var(--color-cv-text)]">
          <input v-model="agreed" type="checkbox" class="mt-1 size-4 accent-[color:var(--color-cv-accent)]">
          <span>
            {{ t('parent.consent.agreeCheckbox') }}
          </span>
        </label>

        <p v-if="errorMessage" class="mt-4 text-xs text-[color:var(--color-cv-danger)]">{{ errorMessage }}</p>

        <div class="mt-6 flex items-center gap-3">
          <button
            type="button"
            :disabled="!agreed || submitting"
            class="cv-pi-button !text-sm disabled:opacity-40"
            @click="onAccept"
          >
            {{ submitting ? t('parent.consent.submitting') : t('parent.consent.submit') }}
          </button>
          <span class="cv-mono text-xs text-[color:var(--color-cv-text-muted)]">
            {{ t('parent.consent.withdrawNote') }}
          </span>
        </div>
      </template>
    </section>
  </main>
</template>
