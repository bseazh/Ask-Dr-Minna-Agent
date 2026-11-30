<script setup lang="ts">
// Admin knowledge upload console (Spec 03 / M11): license-mandatory upload,
// transcribe/parse pipeline status, and version listing. Talks to the
// minna-core business API (:18110), not the Go engine API.
import { computed, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import AppHeader from '../../components/AppHeader.vue'

const MINNA_API_BASE =
  (import.meta.env.VITE_MINNA_API_BASE as string | undefined) || 'http://127.0.0.1:18110/api/v1'

interface KnowledgeVersion {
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
  uploader_id: string
  pipeline_warnings: string[]
  created_at: string
}

interface UploadResult {
  asset_id: string
  version_id: string
  publish_status: string
  parse_status: string
  checksum_sha256: string
  storage_backend: string
  ov_resource_uri: string | null
  warnings: string[]
}

const { locale } = useI18n()
const zh = computed(() => (locale.value as string).toLowerCase().startsWith('zh'))
const t = (zhText: string, enText: string) => (zh.value ? zhText : enText)

const token = ref(sessionStorage.getItem('minna.admin.token') ?? '')
const role = ref(sessionStorage.getItem('minna.admin.role') ?? '')
const phone = ref('+8613800000001')
const loginRole = ref<'uploader' | 'ops'>('uploader')
const loginError = ref('')
const loggedInAs = ref('')

const uploadFile = ref<File | null>(null)
const title = ref('')
const licenseSource = ref('')
const uploading = ref(false)
const uploadResult = ref<UploadResult | null>(null)
const uploadError = ref('')
const versions = ref<KnowledgeVersion[]>([])
const loadingList = ref(false)
const listError = ref('')

function onFileChange(event: Event): void {
  const input = event.target as HTMLInputElement
  uploadFile.value = input.files?.[0] ?? null
}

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

function apiErrorDetail(payload: unknown): string {
  const detail = (payload as { detail?: { code?: string } })?.detail
  return detail?.code ?? ''
}

async function uploadAsset(): Promise<void> {
  uploadError.value = ''
  uploadResult.value = null
  if (!uploadFile.value || !title.value.trim() || !licenseSource.value.trim()) {
    uploadError.value = t('请完整填写文件、标题与授权来源。', 'File, title and license source are all required.')
    return
  }
  uploading.value = true
  try {
    const form = new FormData()
    form.append('file', uploadFile.value)
    form.append('title', title.value.trim())
    form.append('license_source', licenseSource.value.trim())
    const res = await fetch(`${MINNA_API_BASE}/admin/knowledge/upload`, {
      method: 'POST',
      headers: { Authorization: `Bearer ${token.value}` },
      body: form,
    })
    const payload: unknown = await res.json()
    if (res.status === 400 && apiErrorDetail(payload) === 'LICENSE_REQUIRED') {
      uploadError.value = t('授权来源必填（C11）。', 'License source is required (C11).')
      return
    }
    if (!res.ok) {
      const code = apiErrorDetail(payload)
      throw new Error(code ? `${code} (${res.status})` : `upload failed: ${res.status}`)
    }
    uploadResult.value = payload as UploadResult
    await refreshVersions()
  } catch (error) {
    uploadError.value = error instanceof Error ? error.message : String(error)
  } finally {
    uploading.value = false
  }
}

async function refreshVersions(): Promise<void> {
  if (!token.value) return
  listError.value = ''
  loadingList.value = true
  try {
    const res = await fetch(`${MINNA_API_BASE}/admin/knowledge/versions`, {
      headers: { Authorization: `Bearer ${token.value}` },
    })
    if (!res.ok) throw new Error(`list failed: ${res.status}`)
    const body = (await res.json()) as { versions: KnowledgeVersion[] }
    versions.value = body.versions
  } catch (error) {
    listError.value = error instanceof Error ? error.message : String(error)
  } finally {
    loadingList.value = false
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

onMounted(() => {
  if (token.value) void refreshVersions()
})
</script>

<template>
  <div class="min-h-screen bg-cv-base text-cv-text">
    <AppHeader />
    <main class="mx-auto max-w-5xl px-6 py-8 space-y-8">
      <header class="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 class="text-2xl font-bold">📚 {{ t('知识库管理', 'Knowledge Management') }}</h1>
          <p class="mt-1 text-sm text-cv-text-secondary">
            {{
              t(
                '上传 PDF/DOCX/音视频与工具文档，必须记录授权来源（C11）；转写与解析完成后进入待审。',
                'Upload PDF/DOCX/AV/tool assets with mandatory license provenance (C11); assets enter review after transcription and parsing.',
              )
            }}
          </p>
        </div>
        <router-link
          to="/admin/review"
          class="rounded-lg border border-cv-border px-4 py-2 text-sm text-cv-accent hover:bg-cv-accent-muted"
        >
          {{ t('前往审核台 →', 'Open Review Desk →') }}
        </router-link>
      </header>

      <!-- Dev login (minna-core dev OTP flow) -->
      <section class="rounded-xl border border-cv-border bg-cv-surface p-5">
        <h2 class="text-sm font-semibold text-cv-text-secondary">
          {{ t('后台登录（开发模式 OTP）', 'Admin sign-in (dev OTP)') }}
        </h2>
        <div class="mt-3 flex flex-wrap items-center gap-3">
          <input
            v-model="phone"
            class="w-48 rounded-lg border border-cv-border bg-cv-elevated px-3 py-2 text-sm"
            placeholder="+8613800000001"
          />
          <select
            v-model="loginRole"
            class="rounded-lg border border-cv-border bg-cv-elevated px-3 py-2 text-sm"
          >
            <option value="uploader">uploader</option>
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

      <!-- Upload form -->
      <section class="rounded-xl border border-cv-border bg-cv-surface p-5">
        <h2 class="text-sm font-semibold text-cv-text-secondary">
          {{ t('上传知识素材', 'Upload knowledge asset') }}
        </h2>
        <div class="mt-4 space-y-4">
          <div>
            <label class="mb-1 block text-xs text-cv-text-secondary">
              {{ t('文件（pdf/docx/md/mp3/mp4…）', 'File (pdf/docx/md/mp3/mp4…)') }}
            </label>
            <input
              type="file"
              class="w-full rounded-lg border border-cv-border bg-cv-elevated px-3 py-2 text-sm"
              @change="onFileChange"
            />
          </div>
          <div class="grid gap-4 md:grid-cols-2">
            <div>
              <label class="mb-1 block text-xs text-cv-text-secondary">{{ t('标题', 'Title') }}</label>
              <input
                v-model="title"
                class="w-full rounded-lg border border-cv-border bg-cv-elevated px-3 py-2 text-sm"
                :placeholder="t('例：晨间流程语音课', 'e.g. Morning Routine Voice Lesson')"
              />
            </div>
            <div>
              <label class="mb-1 block text-xs text-cv-danger">
                {{ t('授权来源（必填，C11）', 'License source (required, C11)') }}
              </label>
              <input
                v-model="licenseSource"
                class="w-full rounded-lg border border-cv-border bg-cv-elevated px-3 py-2 text-sm"
                :placeholder="t('例：Dr Minna Official Teaching Pack 2026', 'e.g. Dr Minna Official Teaching Pack 2026')"
              />
            </div>
          </div>
          <div class="flex items-center gap-4">
            <button
              :disabled="uploading || !token"
              class="rounded-lg bg-cv-accent px-5 py-2 text-sm font-medium text-white hover:bg-cv-accent-hover disabled:opacity-50"
              @click="uploadAsset"
            >
              {{ uploading ? t('上传中…', 'Uploading…') : t('上传', 'Upload') }}
            </button>
            <span v-if="uploadError" class="text-xs text-cv-danger">{{ uploadError }}</span>
          </div>
        </div>

        <div v-if="uploadResult" class="mt-5 rounded-lg border border-cv-border-subtle bg-cv-elevated p-4 text-xs space-y-1">
          <p><span class="text-cv-text-secondary">version_id:</span> {{ uploadResult.version_id }}</p>
          <p>
            <span class="text-cv-text-secondary">{{ t('发布状态', 'Publish status') }}:</span>
            <span :class="statusTone(uploadResult.publish_status)">{{ uploadResult.publish_status }}</span>
            · <span class="text-cv-text-secondary">{{ t('解析状态', 'Parse status') }}:</span>
            {{ uploadResult.parse_status }}
          </p>
          <p class="break-all"><span class="text-cv-text-secondary">sha256:</span> {{ uploadResult.checksum_sha256 }}</p>
          <p><span class="text-cv-text-secondary">{{ t('存储', 'Storage') }}:</span> {{ uploadResult.storage_backend }}</p>
          <p v-if="uploadResult.ov_resource_uri" class="break-all">OV: {{ uploadResult.ov_resource_uri }}</p>
          <p v-if="uploadResult.warnings.length" class="text-cv-warning">
            {{ t('降级提示', 'Degradation') }}: {{ uploadResult.warnings.join('; ') }}
          </p>
        </div>
      </section>

      <!-- Version list -->
      <section class="rounded-xl border border-cv-border bg-cv-surface p-5">
        <div class="flex items-center justify-between">
          <h2 class="text-sm font-semibold text-cv-text-secondary">
            {{ t('版本列表', 'Versions') }}
          </h2>
          <button
            class="rounded-lg border border-cv-border px-3 py-1.5 text-xs text-cv-text hover:bg-cv-hover"
            :disabled="loadingList"
            @click="refreshVersions"
          >
            {{ t('刷新', 'Refresh') }}
          </button>
        </div>
        <p v-if="listError" class="mt-3 text-xs text-cv-danger">{{ listError }}</p>
        <div class="mt-3 overflow-x-auto">
          <table class="w-full text-left text-xs">
            <thead class="text-cv-text-secondary">
              <tr>
                <th class="px-2 py-2">{{ t('标题', 'Title') }}</th>
                <th class="px-2 py-2">{{ t('类型', 'Type') }}</th>
                <th class="px-2 py-2">{{ t('解析', 'Parse') }}</th>
                <th class="px-2 py-2">{{ t('发布状态', 'Publish') }}</th>
                <th class="px-2 py-2">sha256</th>
                <th class="px-2 py-2">{{ t('授权来源', 'License') }}</th>
              </tr>
            </thead>
            <tbody>
              <tr
                v-for="row in versions"
                :key="row.version_id"
                class="border-t border-cv-border-subtle"
              >
                <td class="px-2 py-2">{{ row.title }}</td>
                <td class="px-2 py-2">{{ row.asset_type }}</td>
                <td class="px-2 py-2">{{ row.parse_status }}</td>
                <td class="px-2 py-2" :class="statusTone(row.publish_status)">{{ row.publish_status }}</td>
                <td class="px-2 py-2 font-mono">{{ row.checksum_sha256.slice(0, 12) }}…</td>
                <td class="max-w-52 truncate px-2 py-2" :title="row.license_source">{{ row.license_source }}</td>
              </tr>
              <tr v-if="!versions.length && !loadingList">
                <td colspan="6" class="px-2 py-6 text-center text-cv-text-secondary">
                  {{ t('暂无版本', 'No versions yet') }}
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>
    </main>
  </div>
</template>
