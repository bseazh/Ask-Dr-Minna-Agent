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

const { locale } = useI18n()
const router = useRouter()
const zh = computed(() => locale.value.startsWith('zh'))

const policy = ref<ConsentLatest | null>(null)
const agreed = ref(false)
const loading = ref(true)
const submitting = ref(false)
const errorMessage = ref('')

const items = computed<string[]>(() => {
  if (!policy.value) return []
  const zhItems = policy.value.body_zh ?? []
  const enItems = policy.value.body_en ?? []
  return zh.value ? zhItems : enItems.length ? enItems : zhItems
})

onMounted(async () => {
  try {
    policy.value = await getLatestConsent()
  } catch {
    errorMessage.value = zh.value
      ? '无法获取最新免责声明，请稍后重试。'
      : 'Could not load the latest disclaimer. Please try again.'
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
        ? zh.value ? '免责声明已更新，请刷新后重新阅读。' : 'The disclaimer was updated. Please refresh and read it again.'
        : zh.value ? '提交失败，请稍后再试。' : 'Submission failed. Please try again later.'
  } finally {
    submitting.value = false
  }
}
</script>

<template>
  <main class="min-h-screen flex items-start justify-center px-4 py-10">
    <section class="w-full max-w-2xl border border-[color:var(--color-cv-border)] bg-[color:var(--color-cv-surface)] p-8">
      <p class="cv-mono text-xs uppercase tracking-widest text-[color:var(--color-cv-text-secondary)]">
        {{ zh ? '版本' : 'Version' }} · {{ policy?.policy_version ?? '—' }}
      </p>
      <h1 class="cv-display-title mt-2 text-2xl text-[color:var(--color-cv-text)]">
        {{ policy ? (zh ? policy.title_zh : policy.title_en) : zh ? '使用说明与免责声明' : 'Disclaimer & Informed Consent' }}
      </h1>

      <p v-if="loading" class="mt-4 text-sm text-[color:var(--color-cv-text-secondary)]">
        {{ zh ? '加载中…' : 'Loading…' }}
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
            {{ zh
              ? '我已阅读并理解以上内容，同意 Dr Minna 团队在脱敏后复核对话以保障服务质量。'
              : 'I have read and understood the above and consent to the Dr Minna team reviewing desensitised conversations for quality assurance.' }}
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
            {{ submitting ? (zh ? '提交中…' : 'Submitting…') : zh ? '同意并进入' : 'Agree & continue' }}
          </button>
          <span class="cv-mono text-xs text-[color:var(--color-cv-text-muted)]">
            {{ zh ? '撤回同意会立即删除对话并注销登录。' : 'Withdrawing consent deletes conversations and signs you out.' }}
          </span>
        </div>
      </template>
    </section>
  </main>
</template>
