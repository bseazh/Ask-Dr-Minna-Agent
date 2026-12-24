<script setup lang="ts">
// B9（2026-12-24）：紧急求助页按客户参考稿重排（07_WEBSITE m13 手机 / d18 桌面）。
// 移动顺序（m13 逐层）：①砖红描边卡「如有即时危险，请马上拨打」+ 三枚实心砖红
// 胶囊（tel: 保留）②情绪支援热线白卡 ③砖红「这段对话已经标记…」行（沿用现有
// 上报逻辑：只有上报成功、alert 落库后才显示）④可以联系描边卡（三条转介）
// ⑤继续聊（实心）/ 返回首页（描边）；「上报值班台」保留为③槽位的描边砖红按钮。
// 桌面（d18）：转介卡在左 + 紧急卡在右的双栏。
// Redline unchanged: nothing on this page can claim that staff have been
// notified BEFORE a report is filed — the marked line renders only when a real
// alert id exists (the filed alert is what marks the conversation); the honest
// queue-state lines keep saying the page shows no delivery marks.
import { computed, onMounted, ref } from 'vue'
import ParentHeader from '../../components/parent/ParentHeader.vue'
import { useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import {
  fetchEmergencyResources,
  triggerEmergency,
  type EmergencyResources,
  type Hotline,
  type SafetyApiError,
} from '../../services/safetyAdmin'

const { t } = useI18n()
const router = useRouter()

const resources = ref<EmergencyResources | null>(null)
const loading = ref(true)
const loadError = ref('')

// Split the seeded list the way the prototype draws it: immediate-danger
// numbers first, emotional-support lines below.
const urgentLines = computed(() =>
  (resources.value?.hotlines ?? []).filter((line) => !/^\+|12356/.test(line.number)),
)
const supportLines = computed(() =>
  (resources.value?.hotlines ?? []).filter((line) => /^\+|12356/.test(line.number)),
)

// m13.b1-b3 逐字标签来自真实种子数据：「香港 / 澳门 · 999」「内地 · 报警 110」
// 「内地 · 急救 120」——name 已含「内地 · 」前缀时不重复加间隔点。
function pillLabel(line: Hotline): string {
  return line.name.includes('·') ? `${line.name} ${line.number}` : `${line.name} · ${line.number}`
}

function backHome(): void {
  void router.push('/parent')
}

// m13 「继续聊」to="chat"：映射到 D3 保留的文字聊天页。
function continueChat(): void {
  void router.push('/parent/chat')
}

const confirming = ref(false)
const submitting = ref(false)
const submittedAlertId = ref('')
const submitError = ref('')

const reasonCode = 'self_harm_or_abuse'

onMounted(async () => {
  try {
    resources.value = await fetchEmergencyResources()
  } catch (error) {
    const apiError = error as SafetyApiError
    loadError.value =
      apiError?.status === 0 ? t('u.netOffline') : t('parent.emergency.resLoadFailed')
  } finally {
    loading.value = false
  }
})

function onReportPress(): void {
  if (submitting.value) return
  if (!confirming.value) {
    confirming.value = true
    return
  }
  void submitReport()
}

async function submitReport(): Promise<void> {
  submitting.value = true
  submitError.value = ''
  try {
    const result = await triggerEmergency(undefined, reasonCode)
    submittedAlertId.value = result.alert_id
    confirming.value = false
  } catch (error) {
    const apiError = error as SafetyApiError
    submitError.value =
      apiError.code === 'CONSENT_REQUIRED'
        ? t('parent.emergency.errConsent')
        : t('parent.emergency.errReport')
  } finally {
    submitting.value = false
  }
}
</script>

<template>
  <main class="emergency-page">
    <ParentHeader />

    <div class="emergency-body">
      <p v-if="loading" class="state-line" aria-busy="true">{{ t('u.loading') }}</p>
      <p v-else-if="loadError" class="warn-line" role="alert">{{ loadError }}</p>

      <div class="emergency-grid">
        <!-- ①②③（m13）/ 桌面右卡（d18.card-r）：紧急求助列 -->
        <section class="urgent-card" aria-labelledby="emergency-danger-title">
          <div class="danger-block">
            <h1 id="emergency-danger-title" class="danger-title">
              {{ t('parent.emergency.callNow') }}
            </h1>
            <div class="pill-list">
              <a
                v-for="line in urgentLines"
                :key="`u-${line.region}-${line.number}`"
                class="danger-pill"
                :href="`tel:${line.tel}`"
              >
                {{ pillLabel(line) }}
              </a>
            </div>
          </div>

          <div class="hotline-block">
            <h2 class="hotline-title">{{ t('parent.emergency.supportTitle') }}</h2>
            <ul class="support-list">
              <li v-for="line in supportLines" :key="`s-${line.region}-${line.number}`">
                <span class="support-name">{{ line.name }}</span>
                <a class="support-number" :href="`tel:${line.tel}`">{{ line.number }}</a>
              </li>
            </ul>
            <p class="hotline-note">{{ t('parent.emergency.dialNote') }}</p>
            <p class="hotline-note">{{ t('parent.emergency.hotlineNote') }}</p>
            <p class="hotline-note">{{ t('parent.emergency.timerPaused') }}</p>
          </div>

          <!-- ③（m13.flag）：只在 alert 真实落库后显示（沿用现有上报逻辑） -->
          <p v-if="submittedAlertId" class="marked-line">
            {{ t('parent.emergency.markedLine') }}
          </p>

          <!-- ③ 槽位下方：值班台上报（描边砖红按钮；两步确认红线不变） -->
          <div class="report-block">
            <p class="report-copy">{{ t('parent.emergency.reportCopy') }}</p>

            <template v-if="!submittedAlertId">
              <button
                type="button"
                class="report-button"
                :class="{ 'report-button--confirm': confirming }"
                :disabled="submitting"
                @click="onReportPress"
              >
                {{
                  submitting
                    ? t('parent.emergency.reporting')
                    : confirming
                      ? t('parent.emergency.reportConfirm')
                      : t('parent.emergency.reportBtn')
                }}
              </button>
              <p v-if="confirming" class="hotline-note">
                {{ t('parent.emergency.confirmHint') }}
              </p>
              <p v-if="submitError" class="warn-line" role="alert">{{ submitError }}</p>
            </template>

            <template v-else>
              <div class="state-card">
                <p class="state-line">{{ t('parent.emergency.queuedLine') }}</p>
                <p class="state-meta">{{ t('parent.emergency.reportRef') }}: {{ submittedAlertId }}</p>
                <p class="state-meta">{{ t('parent.emergency.queuedMeta') }}</p>
              </div>
              <button type="button" class="report-button" @click="submittedAlertId = ''">
                {{ t('parent.emergency.reportAgain') }}
              </button>
            </template>
          </div>
        </section>

        <!-- ④⑤（m13）/ 桌面左卡（d18.card-l）：可以联系（转介）列 -->
        <section class="referral-card" aria-labelledby="emergency-referral-title">
          <h2 id="emergency-referral-title" class="referral-title">
            {{ t('parent.emergency.contactTitle') }}
          </h2>
          <p v-if="resources?.emergency_copy_zh" class="referral-msg">
            {{ resources.emergency_copy_zh }}
          </p>
          <div class="referral-panel">
            <p class="referral-line">{{ t('parent.emergency.referralHk') }}</p>
            <p class="referral-line">{{ t('parent.emergency.referralMo') }}</p>
            <p class="referral-line">{{ t('parent.emergency.referralCn') }}</p>
          </div>
          <div class="card-actions">
            <button type="button" class="go-button" @click="continueChat">
              {{ t('parent.emergency.continueChat') }}
            </button>
            <button type="button" class="home-button" @click="backHome">
              {{ t('parent.prep.backHome') }}
            </button>
          </div>
        </section>
      </div>
    </div>
  </main>
</template>

<style scoped>
/* 手机版式（m13，780×1560@2x 逐层几何 ÷2）在前；≥1280 切 d18（1440×810）。 */
.emergency-page {
  min-height: 100vh;
  background: var(--color-emergency-page);
  color: var(--color-heading);
  font-family: var(--font-sans);
}

.emergency-body {
  max-width: 390px;
  margin: 0 auto;
  box-sizing: border-box;
  padding: 20px 15px 32px;
}

/* ---- ① 砖红描边卡（m13.danger [29,69,722,486]÷2） ---- */
.danger-block {
  box-sizing: border-box;
  border: 1px solid var(--color-emergency-danger-border);
  border-radius: 17px;
  padding: 18px 17px;
}

.danger-title {
  margin: 0 0 16px;
  font-size: 22px;
  line-height: 30px;
  font-weight: 600;
  color: var(--color-emergency-title);
}

.pill-list {
  display: grid;
  gap: 8px;
}

.danger-pill {
  display: flex;
  align-items: center;
  justify-content: center;
  height: 48px;
  border-radius: 15px;
  background: var(--color-emergency-pill);
  box-shadow: var(--shadow-emergency-pill);
  color: var(--color-on-brick);
  font-size: 23px;
  font-weight: 500;
  line-height: 31px;
  text-decoration: none;
}

.danger-pill:active {
  background: var(--color-urgent-active);
}

/* ---- ② 情绪支援热线白卡（m13.hotline [30,594,720,240]÷2） ---- */
.hotline-block {
  margin-top: 20px;
  box-sizing: border-box;
  border-radius: 17px;
  background: var(--color-emergency-hotline-card);
  box-shadow: var(--shadow-emergency-hotline);
  padding: 15px 17px 16px;
}

.hotline-title {
  margin: 0 0 11px;
  font-size: 22px;
  line-height: 30px;
  font-weight: 700;
  color: var(--color-emergency-support-title);
}

.support-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: grid;
  gap: 10px;
}

.support-list li {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 12px;
}

.support-name {
  font-size: 15px;
  line-height: 21px;
  font-weight: 500;
  color: var(--color-emergency-hotline-text);
}

.support-number {
  font-size: 15px;
  line-height: 21px;
  font-weight: 500;
  color: var(--color-emergency-hotline-text);
  text-decoration: none;
  white-space: nowrap;
}

.hotline-note {
  margin: 10px 0 0;
  font-size: 12px;
  line-height: 1.7;
  color: var(--color-body);
}

/* ---- ③ 已标记行（m13.flag [30,886,720,114]÷2；有真实 alert 才渲染） ---- */
.marked-line {
  margin: 26px 0 0;
  font-size: 19px;
  line-height: 1.5;
  font-weight: 700;
  text-align: center;
  color: var(--color-emergency-title);
}

/* ---- ③ 槽位下方：值班台上报（描边砖红按钮） ---- */
.report-block {
  margin-top: 24px;
}

.report-copy {
  margin: 0 0 10px;
  font-size: 13px;
  line-height: 1.7;
  color: var(--color-body);
}

.report-button {
  width: 100%;
  height: 48px;
  box-sizing: border-box;
  border: 1.5px solid var(--color-brick);
  border-radius: 15px;
  background: transparent;
  padding: 0 16px;
  font-family: inherit;
  font-size: 17px;
  font-weight: 600;
  color: var(--color-brick);
  cursor: pointer;
}

.report-button--confirm {
  background: var(--color-brick);
  color: var(--color-on-brick);
}

.report-button:disabled {
  opacity: 0.55;
  cursor: default;
}

.state-card {
  border-radius: 12px;
  background: var(--color-mint-panel);
  padding: 12px 14px;
  margin-bottom: 14px;
}

.state-line {
  margin: 0;
  font-size: 14px;
  line-height: 1.7;
  color: var(--color-heading);
}

.state-meta {
  margin: 6px 0 0;
  font-family: var(--font-mono);
  font-size: 11px;
  color: var(--color-body);
  word-break: break-all;
}

.warn-line {
  margin: 10px 0 0;
  font-size: 12px;
  line-height: 1.7;
  color: var(--color-urgent);
}

/* ---- ④ 可以联系描边卡（m13.contact [29,1051,722,307]÷2） ---- */
.referral-card {
  margin-top: 26px;
  box-sizing: border-box;
  border: 1px solid var(--color-emergency-contact-border);
  border-radius: 17px;
  background: var(--color-emergency-contact-bg);
  padding: 13px 19px 22px;
}

.referral-title {
  margin: 0 0 9px;
  font-size: 20px;
  line-height: 28px;
  font-weight: 700;
  color: var(--color-emergency-support-title);
}

.referral-msg {
  margin: 0 0 10px;
  font-size: 13px;
  line-height: 1.7;
  color: var(--color-emergency-msg-text);
}

.referral-panel {
  border-radius: 8px;
  background: var(--color-emergency-referral-panel);
  padding: 8px 2px;
}

.referral-line {
  margin: 0;
  padding: 8px 19px;
  font-size: 16px;
  line-height: 22px;
  font-weight: 500;
  color: var(--color-emergency-referral-text);
}

.referral-line + .referral-line {
  border-top: 1px solid var(--color-emergency-rule);
}

/* ---- ⑤ 继续聊 / 返回首页（m13 [29,1394] 双钮 ÷2） ---- */
.card-actions {
  margin-top: 18px;
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 10px;
}

.go-button {
  height: 49px;
  border: none;
  border-radius: 25px;
  background: var(--color-emergency-go);
  font-family: inherit;
  font-size: 18px;
  font-weight: 600;
  color: var(--color-on-brick);
  cursor: pointer;
}

.go-button:active {
  background: var(--color-primary-active);
}

.home-button {
  height: 49px;
  box-sizing: border-box;
  border: 1px solid var(--color-emergency-contact-border);
  border-radius: 25px;
  background: var(--color-emergency-home-bg);
  font-family: inherit;
  font-size: 18px;
  font-weight: 600;
  color: var(--color-primary);
  cursor: pointer;
}

/* ============================== 桌面 d18（≥1280） ============================== */
/* d18（1440×810，dpr=1 逐层几何）：转介卡在左（灰绿 4px 描边）+ 紧急卡在右
   （砖红 4px 描边），间距 30px。 */
@media (min-width: 1280px) {
  .emergency-page {
    background: var(--color-emergency-page-desktop);
  }

  .emergency-body {
    max-width: 1440px;
    padding: 48px 38px 64px;
  }

  .emergency-grid {
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 30px;
    align-items: stretch;
  }

  /* 桌面：转介列排左（DOM 顺序保持移动优先的 ①②③④⑤） */
  .referral-card {
    order: -1;
    margin-top: 0;
    border: 4px solid var(--color-emergency-card-border-sage);
    border-radius: 22px;
    background: var(--color-emergency-card-desktop);
    padding: 32px 40px 36px;
  }

  .referral-title {
    margin: 0;
    font-size: 40px;
    line-height: 50px;
  }

  .referral-msg {
    margin: 20px 0 0;
    max-width: 620px;
    font-size: 25.5px;
    line-height: 1.63;
  }

  .referral-panel {
    margin-top: 25px;
    border-radius: 16px;
    padding: 14px 21px;
  }

  .referral-line {
    padding: 22px 0;
    font-size: 24px;
    line-height: 34px;
    font-weight: 400;
  }

  .card-actions {
    margin-top: 56px;
    display: flex;
    gap: 28px;
  }

  /* d18.l-btn1 283×75 r38 / l-btn2 282×75 r38 描边 3px */
  .go-button {
    flex: 0 1 283px;
    height: 75px;
    border-radius: 38px;
    background: var(--color-emergency-go-desktop);
    font-size: 26px;
    font-weight: 500;
  }

  .home-button {
    flex: 0 1 282px;
    height: 75px;
    border: 3px solid var(--color-emergency-card-border-sage);
    border-radius: 38px;
    background: transparent;
    font-size: 26px;
    font-weight: 400;
    color: var(--color-emergency-home-text-desktop);
  }

  /* 桌面：紧急列合为一张卡（d18.card-r 砖红 4px 描边） */
  .urgent-card {
    box-sizing: border-box;
    border: 4px solid var(--color-emergency-card-border-brick);
    border-radius: 22px;
    background: var(--color-emergency-card-desktop);
    padding: 32px 38px 36px;
  }

  .danger-block {
    border: none;
    border-radius: 0;
    padding: 0;
  }

  .danger-title {
    margin: 0;
    font-size: 35px;
    line-height: 48px;
    font-weight: 600;
    color: var(--color-emergency-title-desktop);
  }

  .pill-list {
    margin-top: 20px;
    gap: 13px;
  }

  /* d18.r-btn1-3 594×77 r12（桌面是圆角矩形，不是胶囊） */
  .danger-pill {
    height: 77px;
    border-radius: 12px;
    background: var(--color-emergency-pill-desktop);
    box-shadow: none;
    font-size: 30px;
    line-height: 40px;
  }

  .hotline-block {
    margin-top: 33px;
    border-radius: 0;
    background: transparent;
    box-shadow: none;
    padding: 0;
  }

  .hotline-title {
    margin: 0;
    font-size: 30px;
    line-height: 40px;
    font-weight: 600;
    color: var(--color-emergency-title-desktop);
  }

  .support-list {
    margin-top: 13px;
    gap: 0;
  }

  .support-list li {
    display: block;
    padding: 13px 0;
  }

  .support-list li + li {
    border-top: 1.5px solid var(--color-emergency-rule-desktop);
  }

  /* d18.r-l1/l2：机构名 + 号码连排一行 */
  .support-name {
    font-size: 25px;
    line-height: 34px;
    font-weight: 400;
    color: var(--color-emergency-hotline-text-desktop);
  }

  .support-number {
    margin-left: 8px;
    font-size: 25px;
    line-height: 34px;
    font-weight: 400;
    color: var(--color-emergency-hotline-text-desktop);
  }

  .hotline-block .hotline-note {
    font-size: 13px;
  }

  /* d18.r-note 位置：已标记行（有真实 alert 才渲染） */
  .marked-line {
    margin: 26px 0 0;
    font-size: 25px;
    line-height: 1.6;
    text-align: left;
    letter-spacing: 0.02em;
    color: var(--color-emergency-title-desktop);
  }

  .report-block {
    margin-top: 20px;
  }

  .report-copy {
    font-size: 14px;
    max-width: 560px;
  }

  .report-button {
    max-width: 420px;
    height: 60px;
    border: 2px solid var(--color-brick);
    border-radius: 30px;
    font-size: 22px;
  }

  .state-card {
    max-width: 560px;
    margin-bottom: 16px;
  }

  .state-line {
    font-size: 15px;
  }
}

@media (prefers-reduced-motion: reduce) {
  .danger-pill:active,
  .go-button:active {
    transition: none;
  }
}
</style>
