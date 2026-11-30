<script setup lang="ts">
// Knowledge upload backoffice (Spec 03). Admin sign-in + multipart upload with a
// mandatory license source, then a live list of the caller's own versions so the
// uploader can watch parse_status / publish_status move.
import { computed, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import {
  adminLogin,
  getAdminToken,
  listVersions,
  tickJobs,
  uploadKnowledge,
  type AdminApiError,
  type AdminRole,
  type KnowledgeUploadResult,
  type KnowledgeVersionRow,
} from '../../services/adminKnowledge'

const { locale } = useI18n()
const zh = computed(() => locale.value.startsWith('zh'))

const ASSET_TYPES = ['pdf', 'docx', 'text', 'audio', 'video', 'tool'] as const
const ROLES: AdminRole[] = ['uploader', 'reviewer', 'ops']

// --- sign-in state ---
const signedIn = ref(false)
const phone = ref('')
const otp = ref('123456')
const role = ref<AdminRole>('uploader')
const signingIn = ref(false)
const loginError = ref('')

// --- upload form state ---
const title = ref('')
const assetType = ref<string>('text')
const licenseSource = ref('')
const pickedFile = ref<File | null>(null)
const pastedText = ref('')
const uploading = ref(false)
const uploadResult = ref<KnowledgeUploadResult | null>(null)
const uploadError = ref('')

// --- my versions state ---
const versions = ref<KnowledgeVersionRow[]>([])
const loadingVersions = ref(false)
const listError = ref('')
const pendingJobs = ref(0)

const canSubmit = computed(() =>
  Boolean(title.value.trim() && licenseSource.value.trim() && (pickedFile.value || pastedText.value.trim())),
)

onMounted(async () => {
  if (getAdminToken()) {
    signedIn.value = true
    await refreshVersions()
  }
})

async function onLogin() {
  if (signingIn.value) return
  signingIn.value = true
  loginError.value = ''
  try {
    await adminLogin(phone.value.trim(), otp.value.trim(), role.value)
    signedIn.value = true
    await refreshVersions()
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

function onFileChange(event: Event) {
  const files = (event.target as HTMLInputElement).files
  pickedFile.value = files && files.length ? files[0] : null
}

function guessAssetType(file: File | null): string {
  const suffix = file?.name.split('.').pop()?.toLowerCase() ?? ''
  if (['mp3', 'wav', 'm4a', 'aac'].includes(suffix)) return 'audio'
  if (['mp4', 'mov'].includes(suffix)) return 'video'
  if (suffix === 'pdf') return 'pdf'
  if (['doc', 'docx'].includes(suffix)) return 'docx'
  if (['txt', 'md', 'markdown'].includes(suffix)) return 'text'
  return assetType.value
}

async function onUpload() {
  if (!canSubmit.value || uploading.value) return
  uploading.value = true
  uploadError.value = ''
  uploadResult.value = null
  try {
    const file = pickedFile.value
    if (file) assetType.value = guessAssetType(file)
    uploadResult.value = await uploadKnowledge({
      title: title.value.trim(),
      assetType: assetType.value,
      licenseSource: licenseSource.value.trim(),
      file,
      text: file ? undefined : pastedText.value,
    })
    title.value = ''
    pickedFile.value = null
    pastedText.value = ''
    await runTick()
    await refreshVersions()
  } catch (error) {
    const apiError = error as AdminApiError
    uploadError.value =
      apiError.code === 'LICENSE_REQUIRED'
        ? zh.value ? '授权来源必填，请补充后再上传。' : 'License source is required before uploading.'
        : zh.value ? `上传失败：${apiError.message}` : `Upload failed: ${apiError.message}`
  } finally {
    uploading.value = false
  }
}

/** One inline worker tick so the version leaves `transcribing`/`parsing` right away. */
async function runTick() {
  try {
    pendingJobs.value = (await tickJobs()).pending
  } catch {
    // Non-blocking: a worker process picks the job up later in production.
  }
}

async function refreshVersions() {
  loadingVersions.value = true
  listError.value = ''
  try {
    versions.value = (await listVersions('mine')).versions
  } catch (error) {
    const apiError = error as AdminApiError
    listError.value = apiError.status === 401
      ? zh.value ? '登录状态已失效，请重新登录。' : 'Session expired, please sign in again.'
      : zh.value ? `列表加载失败：${apiError.message}` : `Failed to load versions: ${apiError.message}`
  } finally {
    loadingVersions.value = false
  }
}

const statusTone = (status: string): string =>
  status === 'published'
    ? 'text-[color:var(--color-cv-accent)]'
    : status === 'unpublished' || status === 'rejected' || status === 'failed'
      ? 'text-[color:var(--color-cv-danger)]'
      : 'text-[color:var(--color-cv-text-secondary)]'
</script>

<template>
  <main class="min-h-screen px-4 py-10">
    <section class="mx-auto w-full max-w-4xl space-y-8">
      <header>
        <p class="cv-mono text-xs uppercase tracking-widest text-[color:var(--color-cv-text-secondary)]">
          {{ zh ? '知识库 · 上传与解析' : 'Knowledge base · Upload & parse' }}
        </p>
        <h1 class="cv-display-title mt-1 text-2xl text-[color:var(--color-cv-text)]">
          {{ zh ? '知识资产上传' : 'Knowledge Asset Upload' }}
        </h1>
        <p class="mt-2 text-sm text-[color:var(--color-cv-text-secondary)]">
          {{ zh
            ? '授权来源必填；音视频会先转写，再进入独立审核，审核通过才会进入 Dr Minna 检索白名单。'
            : 'License source is mandatory. Audio/video is transcribed first, then reviewed independently before Dr Minna may retrieve it.' }}
        </p>
      </header>

      <!-- Sign-in card -->
      <section v-if="!signedIn" class="border border-[color:var(--color-cv-border)] bg-[color:var(--color-cv-surface)] p-6">
        <h2 class="text-sm font-semibold text-[color:var(--color-cv-text)]">
          {{ zh ? '管理员登录' : 'Admin sign-in' }}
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
          {{ signingIn ? (zh ? '登录中…' : 'Signing in…') : zh ? '登录后台' : 'Sign in' }}
        </button>
      </section>

      <template v-else>
        <!-- Upload form -->
        <section class="border border-[color:var(--color-cv-border)] bg-[color:var(--color-cv-surface)] p-6">
          <h2 class="text-sm font-semibold text-[color:var(--color-cv-text)]">
            {{ zh ? '新建上传' : 'New upload' }}
          </h2>
          <div class="mt-4 grid gap-4">
            <label class="block">
              <span class="text-[13px] text-[color:var(--color-cv-text-secondary)]">{{ zh ? '标题' : 'Title' }}</span>
              <input
                v-model="title"
                type="text"
                class="mt-1.5 h-[42px] w-full border border-[color:var(--color-cv-border)] bg-[color:var(--color-cv-surface)] px-3 text-sm text-[color:var(--color-cv-text)] focus:border-[color:var(--color-cv-accent)] focus:outline-none"
              />
            </label>

            <div class="grid gap-4 sm:grid-cols-2">
              <label class="block">
                <span class="text-[13px] text-[color:var(--color-cv-text-secondary)]">{{ zh ? '资产类型' : 'Asset type' }}</span>
                <select
                  v-model="assetType"
                  class="mt-1.5 h-[42px] w-full border border-[color:var(--color-cv-border)] bg-[color:var(--color-cv-surface)] px-3 text-sm text-[color:var(--color-cv-text)] focus:border-[color:var(--color-cv-accent)] focus:outline-none"
                >
                  <option v-for="item in ASSET_TYPES" :key="item" :value="item">{{ item }}</option>
                </select>
              </label>
              <label class="block">
                <span class="text-[13px] text-[color:var(--color-cv-text-secondary)]">
                  {{ zh ? '授权来源（必填）' : 'License source (required)' }}
                </span>
                <input
                  v-model="licenseSource"
                  type="text"
                  :placeholder="zh ? '例如：Dr Minna 官方教学包 2026' : 'e.g. Dr Minna Official Teaching Pack 2026'"
                  class="mt-1.5 h-[42px] w-full border border-[color:var(--color-cv-border)] bg-[color:var(--color-cv-surface)] px-3 text-sm text-[color:var(--color-cv-text)] placeholder:text-[color:var(--color-cv-text-muted)] focus:border-[color:var(--color-cv-accent)] focus:outline-none"
                />
              </label>
            </div>

            <label class="block">
              <span class="text-[13px] text-[color:var(--color-cv-text-secondary)]">
                {{ zh ? '选择文件（PDF / DOCX / MP3 / MP4 / TXT）' : 'Pick a file (PDF / DOCX / MP3 / MP4 / TXT)' }}
              </span>
              <input
                type="file"
                class="mt-1.5 w-full border border-dashed border-[color:var(--color-cv-border)] px-3 py-2 text-sm text-[color:var(--color-cv-text-secondary)]"
                @change="onFileChange"
              />
            </label>

            <label class="block">
              <span class="text-[13px] text-[color:var(--color-cv-text-secondary)]">
                {{ zh ? '或直接粘贴文本（无文件时生效）' : 'Or paste text (used when no file is picked)' }}
              </span>
              <textarea
                v-model="pastedText"
                rows="4"
                class="mt-1.5 w-full border border-[color:var(--color-cv-border)] bg-[color:var(--color-cv-surface)] p-3 text-sm text-[color:var(--color-cv-text)] focus:border-[color:var(--color-cv-accent)] focus:outline-none"
              />
            </label>
          </div>

          <p v-if="uploadError" class="mt-3 text-xs text-[color:var(--color-cv-danger)]">{{ uploadError }}</p>

          <div class="mt-4 flex items-center gap-3">
            <button type="button" :disabled="!canSubmit || uploading" class="cv-pi-button !text-sm disabled:opacity-40" @click="onUpload">
              {{ uploading ? (zh ? '上传中…' : 'Uploading…') : zh ? '上传并进入解析' : 'Upload & parse' }}
            </button>
            <button type="button" class="cv-pi-button cv-pi-button--compact !text-sm" @click="runTick().then(refreshVersions)">
              {{ zh ? '处理解析队列' : 'Process queue' }}
            </button>
            <button type="button" class="cv-pi-button cv-pi-button--compact !text-sm" @click="refreshVersions">
              {{ zh ? '刷新列表' : 'Refresh list' }}
            </button>
            <span v-if="pendingJobs" class="cv-mono text-xs text-[color:var(--color-cv-text-muted)]">
              {{ zh ? `待处理任务 ${pendingJobs}` : `${pendingJobs} jobs pending` }}
            </span>
          </div>

          <p v-if="uploadResult" class="cv-mono mt-4 text-xs text-[color:var(--color-cv-text-secondary)]">
            {{ zh ? '已创建版本' : 'Version created' }}: {{ uploadResult.version_id }} ·
            {{ zh ? '解析状态' : 'parse' }} {{ uploadResult.parse_status }} ·
            {{ zh ? '发布状态' : 'publish' }} {{ uploadResult.publish_status }} ·
            {{ zh ? '存储' : 'storage' }} {{ uploadResult.storage?.backend ?? '—' }}
          </p>
        </section>

        <!-- My versions -->
        <section class="border border-[color:var(--color-cv-border)] bg-[color:var(--color-cv-surface)] p-6">
          <div class="flex items-center justify-between">
            <h2 class="text-sm font-semibold text-[color:var(--color-cv-text)]">
              {{ zh ? '我上传的版本' : 'My uploads' }}
            </h2>
            <span class="cv-mono text-xs text-[color:var(--color-cv-text-muted)]">{{ versions.length }}</span>
          </div>

          <p v-if="listError" class="mt-3 text-xs text-[color:var(--color-cv-danger)]">{{ listError }}</p>
          <p v-else-if="loadingVersions" class="mt-3 text-sm text-[color:var(--color-cv-text-secondary)]">
            {{ zh ? '加载中…' : 'Loading…' }}
          </p>
          <p v-else-if="!versions.length" class="mt-3 text-sm text-[color:var(--color-cv-text-secondary)]">
            {{ zh ? '还没有上传记录。' : 'No uploads yet.' }}
          </p>

          <ul v-else class="mt-4 divide-y divide-[color:var(--color-cv-border)]">
            <li v-for="row in versions" :key="row.version_id" class="py-3 text-sm">
              <div class="flex flex-wrap items-baseline justify-between gap-2">
                <span class="font-medium text-[color:var(--color-cv-text)]">{{ row.title || row.version_id }}</span>
                <span class="cv-mono text-xs text-[color:var(--color-cv-text-muted)]">{{ row.asset_type }} · v{{ row.version_no ?? 1 }}</span>
              </div>
              <div class="mt-1 flex flex-wrap gap-x-4 gap-y-1 text-xs">
                <span :class="statusTone(row.parse_status)">
                  {{ zh ? '解析' : 'parse' }}: {{ row.parse_status }}
                </span>
                <span :class="statusTone(row.publish_status)">
                  {{ zh ? '发布' : 'publish' }}: {{ row.publish_status }}
                </span>
                <span class="text-[color:var(--color-cv-text-muted)]">{{ row.license_source }}</span>
                <span class="cv-mono text-[color:var(--color-cv-text-muted)]">{{ row.version_id }}</span>
              </div>
            </li>
          </ul>
        </section>
      </template>
    </section>
  </main>
</template>
