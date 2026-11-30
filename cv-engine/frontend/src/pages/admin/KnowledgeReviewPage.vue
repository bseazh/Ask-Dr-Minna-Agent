<script setup lang="ts">
// Knowledge review backoffice (Spec 03 D-3 separation of duties). Reviewers see
// pending versions, read the extracted preview, then approve / reject / unpublish
// with the full decision history per version.
import { computed, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import {
  adminLogin,
  clearAdminToken,
  fetchPreview,
  fetchWhitelist,
  getAdminToken,
  listVersions,
  reviewVersion,
  type AdminApiError,
  type AdminRole,
  type KnowledgePreview,
  type KnowledgeVersionRow,
} from '../../services/adminKnowledge'

const { locale } = useI18n()
const zh = computed(() => locale.value.startsWith('zh'))

const ROLES: AdminRole[] = ['reviewer', 'ops', 'uploader']
const DECISIONS = ['approved', 'rejected', 'unpublished'] as const
type Decision = (typeof DECISIONS)[number]

// --- sign-in state ---
const signedIn = ref(false)
const phone = ref('')
const otp = ref('123456')
const role = ref<AdminRole>('reviewer')
const signingIn = ref(false)
const loginError = ref('')

// --- review workspace state ---
const pending = ref<KnowledgeVersionRow[]>([])
const loadingQueue = ref(false)
const queueError = ref('')
const preview = ref<KnowledgePreview | null>(null)
const comment = ref('')
const acting = ref(false)
const actionMessage = ref('')
const actionError = ref('')
const whitelist = ref<string[]>([])

const decisionLabel = (decision: string): string =>
  zh.value
    ? { approved: '批准', rejected: '驳回', unpublished: '下架' }[decision] ?? decision
    : { approved: 'Approved', rejected: 'Rejected', unpublished: 'Unpublished' }[decision] ?? decision

onMounted(async () => {
  if (getAdminToken()) {
    signedIn.value = true
    await refreshQueue()
  }
})

async function onLogin() {
  if (signingIn.value) return
  signingIn.value = true
  loginError.value = ''
  try {
    await adminLogin(phone.value.trim(), otp.value.trim(), role.value)
    signedIn.value = true
    await refreshQueue()
  } catch (error) {
    const apiError = error as AdminApiError
    loginError.value =
      apiError.code === 'INVALID_OTP'
        ? zh.value ? '验证码无效（开发环境固定 123456）。' : 'Invalid code (dev environment uses 123456).'
        : zh.value ? `登录失败：${apiError.message}` : `Sign-in failed: ${apiError.message}`
  } finally {
    signingIn.value = false
  }
}

async function refreshQueue() {
  loadingQueue.value = true
  queueError.value = ''
  try {
    pending.value = (await listVersions('all', 'pending_review')).versions
    whitelist.value = (await fetchWhitelist()).published_uris
  } catch (error) {
    const apiError = error as AdminApiError
    queueError.value = apiError.status === 401
      ? zh.value ? '登录状态已失效，请重新登录。' : 'Session expired, please sign in again.'
      : zh.value ? `队列加载失败：${apiError.message}` : `Failed to load the queue: ${apiError.message}`
  } finally {
    loadingQueue.value = false
  }
}

async function openPreview(row: KnowledgeVersionRow) {
  actionError.value = ''
  actionMessage.value = ''
  try {
    preview.value = await fetchPreview(row.version_id)
  } catch (error) {
    const apiError = error as AdminApiError
    actionError.value = zh.value ? `预览失败：${apiError.message}` : `Preview failed: ${apiError.message}`
  }
}

async function decide(decision: Decision) {
  if (!preview.value || acting.value) return
  acting.value = true
  actionError.value = ''
  actionMessage.value = ''
  try {
    const result = await reviewVersion(preview.value.version_id, decision, comment.value.trim())
    actionMessage.value = zh.value
      ? `${decisionLabel(decision)}成功，当前状态：${result.publish_status}${result.ov_delete_queued ? '，已排期删除远端知识' : ''}`
      : `${decisionLabel(decision)} done, status: ${result.publish_status}${result.ov_delete_queued ? ', remote knowledge delete queued' : ''}`
    comment.value = ''
    preview.value = await fetchPreview(preview.value.version_id)
    await refreshQueue()
  } catch (error) {
    const apiError = error as AdminApiError
    actionError.value =
      apiError.code === 'SELF_APPROVAL_FORBIDDEN'
        ? zh.value ? '上传者不能审核自己的版本。' : 'Uploaders cannot review their own versions.'
        : zh.value ? `操作失败：${apiError.message}` : `Action failed: ${apiError.message}`
  } finally {
    acting.value = false
  }
}

async function signOut() {
  clearAdminToken()
  signedIn.value = false
  pending.value = []
  preview.value = null
  whitelist.value = []
}
</script>

<template>
  <main class="min-h-screen px-4 py-10">
    <section class="mx-auto w-full max-w-5xl space-y-8">
      <header class="flex items-start justify-between gap-4">
        <div>
          <p class="cv-mono text-xs uppercase tracking-widest text-[color:var(--color-cv-text-secondary)]">
            {{ zh ? '知识库 · 审核发布' : 'Knowledge base · Review & publish' }}
          </p>
          <h1 class="cv-display-title mt-1 text-2xl text-[color:var(--color-cv-text)]">
            {{ zh ? '知识审核台' : 'Knowledge Review Desk' }}
          </h1>
        </div>
        <button v-if="signedIn" type="button" class="cv-pi-button cv-pi-button--compact !text-sm" @click="signOut">
          {{ zh ? '退出' : 'Sign out' }}
        </button>
      </header>

      <!-- Sign-in card -->
      <section v-if="!signedIn" class="border border-[color:var(--color-cv-border)] bg-[color:var(--color-cv-surface)] p-6">
        <h2 class="text-sm font-semibold text-[color:var(--color-cv-text)]">
          {{ zh ? '审核员登录' : 'Reviewer sign-in' }}
        </h2>
        <div class="mt-4 grid gap-4 sm:grid-cols-3">
          <label class="block">
            <span class="text-[13px] text-[color:var(--color-cv-text-secondary)]">{{ zh ? '手机号' : 'Phone' }}</span>
            <input
              v-model="phone"
              type="tel"
              placeholder="+8613800000000"
              class="mt-1.5 h-[42px] w-full border border-[color:var(--color-cv-border)] bg-[color:var(--color-cv-surface)] px-3 text-sm text-[color:var(--color-cv-text)] placeholder:text-[color:var(--color-cv-text-muted)] focus:border-[color:var(--color-cv-accent)] focus:outline-none"
            />
          </label>
          <label class="block">
            <span class="text-[13px] text-[color:var(--color-cv-text-secondary)]">{{ zh ? '验证码' : 'OTP code' }}</span>
            <input
              v-model="otp"
              type="text"
              class="mt-1.5 h-[42px] w-full border border-[color:var(--color-cv-border)] bg-[color:var(--color-cv-surface)] px-3 text-sm text-[color:var(--color-cv-text)] focus:border-[color:var(--color-cv-accent)] focus:outline-none"
            />
          </label>
          <label class="block">
            <span class="text-[13px] text-[color:var(--color-cv-text-secondary)]">{{ zh ? '角色' : 'Role' }}</span>
            <select
              v-model="role"
              class="mt-1.5 h-[42px] w-full border border-[color:var(--color-cv-border)] bg-[color:var(--color-cv-surface)] px-3 text-sm text-[color:var(--color-cv-text)] focus:border-[color:var(--color-cv-accent)] focus:outline-none"
            >
              <option v-for="item in ROLES" :key="item" :value="item">{{ item }}</option>
            </select>
          </label>
        </div>
        <p v-if="loginError" class="mt-3 text-xs text-[color:var(--color-cv-danger)]">{{ loginError }}</p>
        <button type="button" :disabled="signingIn || !phone.trim()" class="cv-pi-button mt-4 !text-sm disabled:opacity-40" @click="onLogin">
          {{ signingIn ? (zh ? '登录中…' : 'Signing in…') : zh ? '进入审核台' : 'Enter review desk' }}
        </button>
      </section>

      <template v-else>
        <div class="grid gap-8 lg:grid-cols-[minmax(260px,340px)_1fr]">
          <!-- Pending queue -->
          <section class="border border-[color:var(--color-cv-border)] bg-[color:var(--color-cv-surface)] p-5">
            <div class="flex items-center justify-between">
              <h2 class="text-sm font-semibold text-[color:var(--color-cv-text)]">
                {{ zh ? '待审核队列' : 'Pending review' }}
              </h2>
              <button type="button" class="cv-pi-button cv-pi-button--compact !text-xs" :disabled="loadingQueue" @click="refreshQueue">
                {{ zh ? '刷新' : 'Refresh' }}
              </button>
            </div>

            <p v-if="queueError" class="mt-3 text-xs text-[color:var(--color-cv-danger)]">{{ queueError }}</p>
            <p v-else-if="loadingQueue" class="mt-3 text-sm text-[color:var(--color-cv-text-secondary)]">
              {{ zh ? '加载中…' : 'Loading…' }}
            </p>
            <p v-else-if="!pending.length" class="mt-3 text-sm text-[color:var(--color-cv-text-secondary)]">
              {{ zh ? '队列为空。' : 'Queue is empty.' }}
            </p>

            <ul v-else class="mt-3 divide-y divide-[color:var(--color-cv-border)]">
              <li v-for="row in pending" :key="row.version_id" class="py-3">
                <button
                  type="button"
                  class="block w-full text-left"
                  :class="preview?.version_id === row.version_id ? 'text-[color:var(--color-cv-accent)]' : 'text-[color:var(--color-cv-text)]'"
                  @click="openPreview(row)"
                >
                  <span class="text-sm font-medium">{{ row.title || row.version_id }}</span>
                  <span class="cv-mono mt-1 block text-xs text-[color:var(--color-cv-text-muted)]">
                    {{ row.asset_type }} · {{ row.parse_status }} · {{ row.uploader_id.slice(0, 10) }}
                  </span>
                </button>
              </li>
            </ul>

            <div class="mt-5 border-t border-[color:var(--color-cv-border)] pt-4">
              <p class="cv-mono text-xs uppercase tracking-widest text-[color:var(--color-cv-text-secondary)]">
                {{ zh ? '当前白名单' : 'Brain whitelist' }}
              </p>
              <p class="mt-1 text-sm text-[color:var(--color-cv-text)]">
                {{ whitelist.length }} {{ zh ? '条已发布资源' : 'published resources' }}
              </p>
              <ul class="cv-mono mt-2 space-y-1 text-[11px] text-[color:var(--color-cv-text-muted)]">
                <li v-for="uri in whitelist.slice(0, 6)" :key="uri" class="truncate">{{ uri }}</li>
              </ul>
            </div>
          </section>

          <!-- Preview & decisions -->
          <section class="border border-[color:var(--color-cv-border)] bg-[color:var(--color-cv-surface)] p-6">
            <template v-if="!preview">
              <p class="text-sm text-[color:var(--color-cv-text-secondary)]">
                {{ zh ? '从左侧队列选择一个版本查看正文预览。' : 'Pick a version from the queue to read its extracted preview.' }}
              </p>
            </template>

            <template v-else>
              <h2 class="cv-display-title text-lg text-[color:var(--color-cv-text)]">
                {{ preview.title || preview.version_id }}
              </h2>
              <dl class="mt-3 grid gap-x-6 gap-y-1 text-xs sm:grid-cols-2">
                <div class="flex gap-2">
                  <dt class="text-[color:var(--color-cv-text-secondary)]">{{ zh ? '发布状态' : 'Publish status' }}</dt>
                  <dd class="text-[color:var(--color-cv-text)]">{{ preview.publish_status }}</dd>
                </div>
                <div class="flex gap-2">
                  <dt class="text-[color:var(--color-cv-text-secondary)]">{{ zh ? '解析状态' : 'Parse status' }}</dt>
                  <dd class="text-[color:var(--color-cv-text)]">{{ preview.parse_status }}</dd>
                </div>
                <div class="flex gap-2">
                  <dt class="text-[color:var(--color-cv-text-secondary)]">{{ zh ? '授权来源' : 'License source' }}</dt>
                  <dd class="text-[color:var(--color-cv-text)]">{{ preview.license_source }}</dd>
                </div>
                <div class="flex gap-2">
                  <dt class="text-[color:var(--color-cv-text-secondary)]">{{ zh ? '知识 URI' : 'Knowledge URI' }}</dt>
                  <dd class="cv-mono truncate text-[color:var(--color-cv-text)]">{{ preview.ov_resource_uri || '—' }}</dd>
                </div>
              </dl>

              <pre
                class="mt-4 max-h-72 overflow-auto whitespace-pre-wrap border border-[color:var(--color-cv-border)] p-3 text-[13px] leading-relaxed text-[color:var(--color-cv-text)]"
              >{{ preview.extracted_preview || (zh ? '（暂无本地文本，等待解析）' : '(No local text yet, waiting for parsing)') }}</pre>

              <label class="mt-4 block">
                <span class="text-[13px] text-[color:var(--color-cv-text-secondary)]">{{ zh ? '审核意见' : 'Review comment' }}</span>
                <textarea
                  v-model="comment"
                  rows="2"
                  class="mt-1.5 w-full border border-[color:var(--color-cv-border)] bg-[color:var(--color-cv-surface)] p-3 text-sm text-[color:var(--color-cv-text)] focus:border-[color:var(--color-cv-accent)] focus:outline-none"
                />
              </label>

              <div class="mt-3 flex flex-wrap items-center gap-3">
                <button
                  type="button"
                  class="cv-pi-button cv-pi-button--primary !text-sm disabled:opacity-40"
                  :disabled="acting"
                  @click="decide('approved')"
                >
                  {{ zh ? '批准发布' : 'Approve & publish' }}
                </button>
                <button type="button" class="cv-pi-button !text-sm disabled:opacity-40" :disabled="acting" @click="decide('rejected')">
                  {{ zh ? '驳回' : 'Reject' }}
                </button>
                <button
                  type="button"
                  class="cv-pi-button cv-pi-button--danger !text-sm disabled:opacity-40"
                  :disabled="acting"
                  @click="decide('unpublished')"
                >
                  {{ zh ? '下架' : 'Unpublish' }}
                </button>
              </div>

              <p v-if="actionMessage" class="mt-3 text-xs text-[color:var(--color-cv-accent)]">{{ actionMessage }}</p>
              <p v-if="actionError" class="mt-3 text-xs text-[color:var(--color-cv-danger)]">{{ actionError }}</p>

              <div class="mt-6 border-t border-[color:var(--color-cv-border)] pt-4">
                <p class="cv-mono text-xs uppercase tracking-widest text-[color:var(--color-cv-text-secondary)]">
                  {{ zh ? '审核历史' : 'Review history' }}
                </p>
                <p v-if="!preview.reviews.length" class="mt-2 text-sm text-[color:var(--color-cv-text-secondary)]">
                  {{ zh ? '还没有审核记录。' : 'No review decisions yet.' }}
                </p>
                <ul v-else class="mt-2 space-y-2 text-xs text-[color:var(--color-cv-text)]">
                  <li v-for="entry in preview.reviews" :key="entry.id" class="flex flex-wrap gap-x-3 gap-y-1">
                    <span class="cv-mono text-[color:var(--color-cv-text-muted)]">{{ entry.created_at?.slice(0, 19) }}</span>
                    <span class="font-medium">{{ decisionLabel(entry.decision) }}</span>
                    <span class="cv-mono text-[color:var(--color-cv-text-muted)]">{{ entry.reviewer_id.slice(0, 10) }}</span>
                    <span v-if="entry.comment" class="text-[color:var(--color-cv-text-secondary)]">{{ entry.comment }}</span>
                  </li>
                </ul>
              </div>
            </template>
          </section>
        </div>
      </template>
    </section>
  </main>
</template>
