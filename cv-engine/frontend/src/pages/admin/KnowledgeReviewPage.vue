<script setup lang="ts">
// Admin review desk (Spec 03 / M11): reviewer-facing preview with
// approve/reject/unpublish actions. Separation of duties (D-3) is enforced
// server-side; 403 SELF_APPROVAL_FORBIDDEN is surfaced verbatim here.
import { computed, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import AppHeader from '../../components/AppHeader.vue'

const MINNA_API_BASE =
  (import.meta.env.VITE_MINNA_API_BASE as string | undefined) || 'http://127.0.0.1:18110/api/v1'

interface ReviewRecord {
  reviewer_id: string
  decision: string
  comment: string
  created_at: string
}

interface KnowledgeVersionPreview {
  version_id: string
  asset_id: string
  title: string
  asset_type: string
  version_no: number
  parse_status: string
  publish_status: string
  license_source: string
  original_filename: string
  checksum_sha256: string
  storage_backend: string
  ov_resource_uri: string | null
  extracted_preview: string
  size_bytes: number | null
  pipeline_warnings: string[]
  reviews: ReviewRecord[]
}

interface KnowledgeVersionRow {
  version_id: string
  title: string
  asset_type: string
  parse_status: string
  publish_status: string
  license_source: string
  checksum_sha256: string
  uploader_id: string
  created_at: string
}

const { locale } = useI18n()
const zh = computed(() => (locale.value as string).toLowerCase().startsWith('zh'))
const t = (zhText: string, enText: string) => (zh.value ? zhText : enText)

const token = ref(sessionStorage.getItem('minna.admin.token') ?? '')
const role = ref(sessionStorage.getItem('minna.admin.role') ?? '')
const phone = ref('+8613800000002')
const loginRole = ref<'reviewer' | 'ops'>('reviewer')
const loginError = ref('')
const loggedInAs = ref('')

const versions = ref<KnowledgeVersionRow[]>([])
const statusFilter = ref('')
const loadingList = ref(false)
const listError = ref('')
const preview = ref<KnowledgeVersionPreview | null>(null)
const previewError = ref('')
const actionError = ref('')
const comment = ref('')
const acting = ref(false)

async function devLogin(): Promise<void> {
  loginError.value = ''
  try {
    const res = await fetch(`${MINNA_API_BASE}/auth/sms/verify`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        phone_e164: phone.value,
        otp_code: '123456',
        school_id: 'sz_pilot',
        role: loginRole.value,
      }),
    })
    if (!res.ok) throw new Error(`login failed: ${res.status}`)
    const body = (await res.json()) as { access_token: string; user_id: string }
    token.value = body.access_token
    role.value = loginRole.value
    loggedInAs.value = body.user_id
    sessionStorage.setItem('minna.admin.token', body.access_token)
    sessionStorage.setItem('minna.admin.role', loginRole.value)
    await refreshVersions()
  } catch (error) {
    loginError.value = error instanceof Error ? error.message : String(error)
  }
}

async function refreshVersions(): Promise<void> {
  if (!token.value) return
  listError.value = ''
  loadingList.value = true
  try {
    const query = statusFilter.value ? `?publish_status=${statusFilter.value}` : ''
    const res = await fetch(`${MINNA_API_BASE}/admin/knowledge/versions${query}`, {
      headers: { Authorization: `Bearer ${token.value}` },
    })
    if (!res.ok) throw new Error(`list failed: ${res.status}`)
    const body = (await res.json()) as { versions: KnowledgeVersionRow[] }
    versions.value = body.versions
  } catch (error) {
    listError.value = error instanceof Error ? error.message : String(error)
  } finally {
    loadingList.value = false
  }
}

async function openPreview(versionId: string): Promise<void> {
  previewError.value = ''
  preview.value = null
  actionError.value = ''
  try {
    const res = await fetch(
      `${MINNA_API_BASE}/admin/knowledge/versions/${versionId}/preview`,
      { headers: { Authorization: `Bearer ${token.value}` } },
    )
    if (!res.ok) throw new Error(`preview failed: ${res.status}`)
    preview.value = (await res.json()) as KnowledgeVersionPreview
  } catch (error) {
    previewError.value = error instanceof Error ? error.message : String(error)
  }
}

async function decide(decision: 'approved' | 'rejected' | 'unpublished'): Promise<void> {
  if (!preview.value) return
  actionError.value = ''
  acting.value = true
  const versionId = preview.value.version_id
  try {
    const res = await fetch(
      `${MINNA_API_BASE}/admin/knowledge/versions/${versionId}/review`,
      {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          Authorization: `Bearer ${token.value}`,
        },
        body: JSON.stringify({ decision, comment: comment.value.trim() }),
      },
    )
    const payload: unknown = await res.json()
    const detail = (payload as { detail?: { code?: string } })?.detail
    if (res.status === 403 && detail?.code === 'SELF_APPROVAL_FORBIDDEN') {
      actionError.value = t(
        '上传人不能审批自己上传的版本（D-3 审发分离）。',
        'Uploaders cannot review their own uploads (D-3 separation of duties).',
      )
      return
    }
    if (!res.ok) {
      throw new Error(detail?.code ? `${detail.code} (${res.status})` : `review failed: ${res.status}`)
    }
    comment.value = ''
    await refreshVersions()
    await openPreview(versionId)
  } catch (error) {
    actionError.value = error instanceof Error ? error.message : String(error)
  } finally {
    acting.value = false
  }
}

const statusTone = computed(() => {
  const map: Record<string, string> = {
    draft: 'text-cv-text-secondary',
    transcribing: 'text-cv-warning',
    parsing: 'text-cv-warning',
    pending_review: 'text-cv-accent',
    published: 'text-cv-success',
    rejected: 'text-cv-danger',
    unpublished: 'text-cv-text-secondary',
  }
  return (status: string): string => map[status] ?? 'text-cv-text-secondary'
})

const decisionLabel = computed(() => {
  const map: Record<string, [string, string]> = {
    approved: ['批准发布', 'approved'],
    rejected: ['驳回', 'rejected'],
    unpublished: ['下架', 'unpublished'],
  }
  return (decision: string): string => {
    const pair = map[decision]
    if (!pair) return decision
    return zh.value ? pair[0] : pair[1]
  }
})

onMounted(() => {
  if (token.value) void refreshVersions()
})
</script>

<template>
  <div class="min-h-screen bg-cv-base text-cv-text">
    <AppHeader />
    <main class="mx-auto max-w-6xl px-6 py-8 space-y-8">
      <header>
        <h1 class="text-2xl font-bold">🧐 {{ t('知识审核台', 'Knowledge Review Desk') }}</h1>
        <p class="mt-1 text-sm text-cv-text-secondary">
          {{
            t(
              '独立审核人批准后才进入 Dr Minna 检索白名单；下架即时移出白名单并异步删除 OpenViking 资源（≤60 秒）。',
              'Only independent reviewer approval puts a version into the Dr Minna retrieval whitelist; unpublish removes it instantly and deletes the OpenViking resource asynchronously (≤60s).',
            )
          }}
        </p>
      </header>

      <!-- Dev login -->
      <section class="rounded-xl border border-cv-border bg-cv-surface p-5">
        <h2 class="text-sm font-semibold text-cv-text-secondary">
          {{ t('审核登录（开发模式 OTP）', 'Reviewer sign-in (dev OTP)') }}
        </h2>
        <div class="mt-3 flex flex-wrap items-center gap-3">
          <input
            v-model="phone"
            class="w-48 rounded-lg border border-cv-border bg-cv-elevated px-3 py-2 text-sm"
            placeholder="+8613800000002"
          />
          <select
            v-model="loginRole"
            class="rounded-lg border border-cv-border bg-cv-elevated px-3 py-2 text-sm"
          >
            <option value="reviewer">reviewer</option>
            <option value="ops">ops</option>
          </select>
          <button
            class="rounded-lg bg-cv-accent px-4 py-2 text-sm font-medium text-white hover:bg-cv-accent-hover"
            @click="devLogin"
          >
            {{ t('登录', 'Sign in') }}
          </button>
          <span v-if="loggedInAs" class="text-xs text-cv-success">
            {{ t('已登录', 'Signed in') }}: {{ loggedInAs }} ({{ role }})
          </span>
          <span v-else-if="loginError" class="text-xs text-cv-danger">{{ loginError }}</span>
        </div>
      </section>

      <div class="grid gap-6 lg:grid-cols-5">
        <!-- Version list -->
        <section class="lg:col-span-2 rounded-xl border border-cv-border bg-cv-surface p-5">
          <div class="flex items-center justify-between gap-2">
            <h2 class="text-sm font-semibold text-cv-text-secondary">{{ t('待审与已发布', 'Queue & published') }}</h2>
            <select
              v-model="statusFilter"
              class="rounded-lg border border-cv-border bg-cv-elevated px-2 py-1 text-xs"
              @change="refreshVersions"
            >
              <option value="">{{ t('全部状态', 'All statuses') }}</option>
              <option value="pending_review">pending_review</option>
              <option value="published">published</option>
              <option value="rejected">rejected</option>
              <option value="unpublished">unpublished</option>
            </select>
          </div>
          <p v-if="listError" class="mt-3 text-xs text-cv-danger">{{ listError }}</p>
          <ul class="mt-3 space-y-2">
            <li v-for="row in versions" :key="row.version_id">
              <button
                class="w-full rounded-lg border px-3 py-2 text-left text-xs hover:bg-cv-hover"
                :class="
                  preview?.version_id === row.version_id
                    ? 'border-cv-accent bg-cv-accent-muted'
                    : 'border-cv-border-subtle'
                "
                @click="openPreview(row.version_id)"
              >
                <p class="font-medium">{{ row.title }}</p>
                <p class="mt-0.5 text-cv-text-secondary">
                  {{ row.asset_type }} ·
                  <span :class="statusTone(row.publish_status)">{{ row.publish_status }}</span>
                </p>
              </button>
            </li>
            <li v-if="!versions.length && !loadingList" class="py-6 text-center text-xs text-cv-text-secondary">
              {{ t('暂无版本', 'No versions yet') }}
            </li>
          </ul>
        </section>

        <!-- Preview + actions -->
        <section class="lg:col-span-3 rounded-xl border border-cv-border bg-cv-surface p-5">
          <template v-if="preview">
            <div class="flex flex-wrap items-start justify-between gap-3">
              <div>
                <h2 class="text-lg font-bold">{{ preview.title }}</h2>
                <p class="mt-1 text-xs text-cv-text-secondary">
                  {{ preview.asset_type }} · v{{ preview.version_no }} ·
                  <span :class="statusTone(preview.publish_status)">{{ preview.publish_status }}</span>
                </p>
              </div>
              <span class="rounded bg-cv-elevated px-2 py-1 font-mono text-[10px] text-cv-text-secondary">
                {{ preview.checksum_sha256.slice(0, 12) }}…
              </span>
            </div>

            <dl class="mt-4 grid grid-cols-2 gap-x-4 gap-y-2 text-xs">
              <div>
                <dt class="text-cv-text-secondary">{{ t('授权来源', 'License source') }}</dt>
                <dd class="break-all">{{ preview.license_source }}</dd>
              </div>
              <div>
                <dt class="text-cv-text-secondary">OV URI</dt>
                <dd class="break-all">{{ preview.ov_resource_uri ?? '—' }}</dd>
              </div>
            </dl>

            <div class="mt-4 max-h-72 overflow-y-auto rounded-lg border border-cv-border-subtle bg-cv-base p-4">
              <pre class="whitespace-pre-wrap font-sans text-xs leading-relaxed">{{ preview.extracted_preview || t('（解析中，暂无预览）', '(Parsing, no preview yet)') }}</pre>
            </div>
            <p v-if="preview.pipeline_warnings.length" class="mt-2 text-xs text-cv-warning">
              {{ t('降级提示', 'Degradation') }}: {{ preview.pipeline_warnings.join('; ') }}
            </p>

            <div class="mt-4 flex flex-wrap items-center gap-3">
              <input
                v-model="comment"
                class="flex-1 rounded-lg border border-cv-border bg-cv-elevated px-3 py-2 text-sm"
                :placeholder="t('审核意见（可选）', 'Review comment (optional)')"
              />
              <button
                v-if="preview.publish_status === 'pending_review'"
                :disabled="acting"
                class="rounded-lg bg-cv-success px-4 py-2 text-sm font-medium text-white disabled:opacity-50"
                @click="decide('approved')"
              >
                {{ t('批准发布', 'Approve & publish') }}
              </button>
              <button
                v-if="preview.publish_status === 'pending_review'"
                :disabled="acting"
                class="rounded-lg bg-cv-danger px-4 py-2 text-sm font-medium text-white disabled:opacity-50"
                @click="decide('rejected')"
              >
                {{ t('驳回', 'Reject') }}
              </button>
              <button
                v-if="preview.publish_status === 'published'"
                :disabled="acting"
                class="rounded-lg border border-cv-danger px-4 py-2 text-sm font-medium text-cv-danger hover:bg-cv-danger-muted disabled:opacity-50"
                @click="decide('unpublished')"
              >
                {{ t('下架（60 秒内生效）', 'Unpublish (≤60s)') }}
              </button>
            </div>
            <p v-if="actionError" class="mt-2 text-xs text-cv-danger">{{ actionError }}</p>

            <div v-if="preview.reviews.length" class="mt-5">
              <h3 class="text-xs font-semibold text-cv-text-secondary">{{ t('审核历史', 'Review history') }}</h3>
              <ul class="mt-2 space-y-1 text-xs">
                <li v-for="(record, index) in preview.reviews" :key="index" class="text-cv-text-secondary">
                  {{ record.created_at.slice(0, 19).replace('T', ' ') }} ·
                  {{ decisionLabel(record.decision) }} · {{ record.reviewer_id }}
                  <span v-if="record.comment">· “{{ record.comment }}”</span>
                </li>
              </ul>
            </div>
          </template>
          <div v-else class="py-16 text-center text-sm text-cv-text-secondary">
            <p v-if="previewError" class="text-cv-danger">{{ previewError }}</p>
            <p v-else>{{ t('从左侧选择一个版本进行审核预览。', 'Pick a version on the left to preview and review.') }}</p>
          </div>
        </section>
      </div>
    </main>
  </div>
</template>
