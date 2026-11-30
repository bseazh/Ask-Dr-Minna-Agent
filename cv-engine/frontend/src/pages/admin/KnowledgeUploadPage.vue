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

const { t } = useI18n()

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
        ? t('admin.alerts.errInvalidOtp')
        : t('admin.alerts.errLogin', { msg: apiError.message })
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
        ? t('admin.upload.errLicenseRequired')
        : t('admin.upload.errUpload', { msg: apiError.message })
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
      ? t('u.sessionExpired')
      : t('admin.upload.errList', { msg: apiError.message })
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
  <!-- Warm-green/cream theme: local cv-* variable overrides match the parent pages. -->
  <main class="knowledge-theme min-h-screen px-4 py-10">
    <section class="mx-auto w-full max-w-4xl space-y-8">
      <header>
        <p class="cv-mono text-xs uppercase tracking-widest text-[color:var(--color-cv-text-secondary)]">
          {{ t('admin.upload.kicker') }}
        </p>
        <h1 class="cv-display-title mt-1 text-2xl text-[color:var(--color-cv-text)]">
          {{ t('admin.upload.title') }}
        </h1>
        <p class="mt-2 text-sm text-[color:var(--color-cv-text-secondary)]">
          {{ t('admin.upload.copy') }}
        </p>
      </header>

      <!-- Sign-in card -->
      <section v-if="!signedIn" class="border border-[color:var(--color-cv-border)] bg-[color:var(--color-cv-surface)] p-6">
        <h2 class="text-sm font-semibold text-[color:var(--color-cv-text)]">
          {{ t('admin.upload.signInTitle') }}
        </h2>
        <div class="mt-4 grid gap-4 sm:grid-cols-3">
          <label class="block">
            <span class="text-[13px] text-[color:var(--color-cv-text-secondary)]">{{ t('u.phone') }}</span>
            <input
              v-model="phone"
              type="tel"
              placeholder="+8613800000000"
              class="mt-1.5 h-[42px] w-full border border-[color:var(--color-cv-border)] bg-[color:var(--color-cv-surface)] px-3 text-sm text-[color:var(--color-cv-text)] placeholder:text-[color:var(--color-cv-text-muted)] focus:border-[color:var(--color-cv-accent)] focus:outline-none"
            />
          </label>
          <label class="block">
            <span class="text-[13px] text-[color:var(--color-cv-text-secondary)]">{{ t('u.otpCode') }}</span>
            <input
              v-model="otp"
              type="text"
              class="mt-1.5 h-[42px] w-full border border-[color:var(--color-cv-border)] bg-[color:var(--color-cv-surface)] px-3 text-sm text-[color:var(--color-cv-text)] focus:border-[color:var(--color-cv-accent)] focus:outline-none"
            />
          </label>
          <label class="block">
            <span class="text-[13px] text-[color:var(--color-cv-text-secondary)]">{{ t('u.role') }}</span>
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
          {{ signingIn ? t('admin.alerts.signingIn') : t('admin.upload.signIn') }}
        </button>
      </section>

      <template v-else>
        <!-- Upload form -->
        <section class="border border-[color:var(--color-cv-border)] bg-[color:var(--color-cv-surface)] p-6">
          <h2 class="text-sm font-semibold text-[color:var(--color-cv-text)]">
            {{ t('admin.upload.newUploadTitle') }}
          </h2>
          <div class="mt-4 grid gap-4">
            <label class="block">
              <span class="text-[13px] text-[color:var(--color-cv-text-secondary)]">{{ t('u.titleLabel') }}</span>
              <input
                v-model="title"
                type="text"
                class="mt-1.5 h-[42px] w-full border border-[color:var(--color-cv-border)] bg-[color:var(--color-cv-surface)] px-3 text-sm text-[color:var(--color-cv-text)] focus:border-[color:var(--color-cv-accent)] focus:outline-none"
              />
            </label>

            <div class="grid gap-4 sm:grid-cols-2">
              <label class="block">
                <span class="text-[13px] text-[color:var(--color-cv-text-secondary)]">{{ t('admin.upload.assetType') }}</span>
                <select
                  v-model="assetType"
                  class="mt-1.5 h-[42px] w-full border border-[color:var(--color-cv-border)] bg-[color:var(--color-cv-surface)] px-3 text-sm text-[color:var(--color-cv-text)] focus:border-[color:var(--color-cv-accent)] focus:outline-none"
                >
                  <option v-for="item in ASSET_TYPES" :key="item" :value="item">{{ item }}</option>
                </select>
              </label>
              <label class="block">
                <span class="text-[13px] text-[color:var(--color-cv-text-secondary)]">
                  {{ t('admin.upload.licenseSource') }}
                </span>
                <input
                  v-model="licenseSource"
                  type="text"
                  :placeholder="t('admin.upload.licensePlaceholder')"
                  class="mt-1.5 h-[42px] w-full border border-[color:var(--color-cv-border)] bg-[color:var(--color-cv-surface)] px-3 text-sm text-[color:var(--color-cv-text)] placeholder:text-[color:var(--color-cv-text-muted)] focus:border-[color:var(--color-cv-accent)] focus:outline-none"
                />
              </label>
            </div>

            <label class="block">
              <span class="text-[13px] text-[color:var(--color-cv-text-secondary)]">
                {{ t('admin.upload.pickFile') }}
              </span>
              <input
                type="file"
                class="mt-1.5 w-full border border-dashed border-[color:var(--color-cv-border)] px-3 py-2 text-sm text-[color:var(--color-cv-text-secondary)]"
                @change="onFileChange"
              />
            </label>

            <label class="block">
              <span class="text-[13px] text-[color:var(--color-cv-text-secondary)]">
                {{ t('admin.upload.pasteText') }}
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
              {{ uploading ? t('admin.upload.uploading') : t('admin.upload.uploadAndParse') }}
            </button>
            <button type="button" class="cv-pi-button cv-pi-button--compact !text-sm" @click="runTick().then(refreshVersions)">
              {{ t('admin.upload.processQueue') }}
            </button>
            <button type="button" class="cv-pi-button cv-pi-button--compact !text-sm" @click="refreshVersions">
              {{ t('admin.upload.refreshList') }}
            </button>
            <span v-if="pendingJobs" class="cv-mono text-xs text-[color:var(--color-cv-text-muted)]">
              {{ t('admin.upload.jobsPending', { n: pendingJobs }) }}
            </span>
          </div>

          <p v-if="uploadResult" class="cv-mono mt-4 text-xs text-[color:var(--color-cv-text-secondary)]">
            {{ t('admin.upload.versionCreated') }}: {{ uploadResult.version_id }} ·
            {{ t('admin.upload.parseShort') }} {{ uploadResult.parse_status }} ·
            {{ t('admin.upload.publishShort') }} {{ uploadResult.publish_status }} ·
            {{ t('admin.upload.storage') }} {{ uploadResult.storage?.backend ?? '—' }}
          </p>
        </section>

        <!-- My versions -->
        <section class="border border-[color:var(--color-cv-border)] bg-[color:var(--color-cv-surface)] p-6">
          <div class="flex items-center justify-between">
            <h2 class="text-sm font-semibold text-[color:var(--color-cv-text)]">
              {{ t('admin.upload.myUploads') }}
            </h2>
            <span class="cv-mono text-xs text-[color:var(--color-cv-text-muted)]">{{ versions.length }}</span>
          </div>

          <p v-if="listError" class="mt-3 text-xs text-[color:var(--color-cv-danger)]">{{ listError }}</p>
          <p v-else-if="loadingVersions" class="mt-3 text-sm text-[color:var(--color-cv-text-secondary)]">
            {{ t('u.loading') }}
          </p>
          <p v-else-if="!versions.length" class="mt-3 text-sm text-[color:var(--color-cv-text-secondary)]">
            {{ t('admin.upload.uploadsEmpty') }}
          </p>

          <ul v-else class="mt-4 divide-y divide-[color:var(--color-cv-border)]">
            <li v-for="row in versions" :key="row.version_id" class="py-3 text-sm">
              <div class="flex flex-wrap items-baseline justify-between gap-2">
                <span class="font-medium text-[color:var(--color-cv-text)]">{{ row.title || row.version_id }}</span>
                <span class="cv-mono text-xs text-[color:var(--color-cv-text-muted)]">{{ row.asset_type }} · v{{ row.version_no ?? 1 }}</span>
              </div>
              <div class="mt-1 flex flex-wrap gap-x-4 gap-y-1 text-xs">
                <span :class="statusTone(row.parse_status)">
                  {{ t('admin.upload.parseShort') }}: {{ row.parse_status }}
                </span>
                <span :class="statusTone(row.publish_status)">
                  {{ t('admin.upload.publishShort') }}: {{ row.publish_status }}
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

<style scoped>
/* Warm green on cream white so the desk matches the parent-facing screens. */
.knowledge-theme {
  --color-cv-surface: #fffdf5;
  --color-cv-elevated: #fafbf6;
  --color-cv-text: #294d39;
  --color-cv-text-secondary: #6b7a6f;
  --color-cv-text-muted: #7d8b80;
  --color-cv-border: #dfe5d9;
  --color-cv-border-subtle: #e4e9dd;
  --color-cv-accent: #3d5d49;
  --color-cv-accent-hover: #2f4d3a;
  --color-cv-accent-muted: #dbead7;
  background: #f7f6ee;
  color: #294d39;
  font-family: 'Noto Serif SC', 'Songti SC', serif;
}
</style>
