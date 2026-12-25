<script setup lang="ts">
// My plan page, restyled B8 to the client-approved 「我的计划」 layout
// (07_WEBSITE d16 desktop / m12 mobile): a serif nickname greeting +
// monthly-minutes line, the 「上次保存的计划」 card (latest plan, inline edit /
// delete, two outline pills), and the portrait card (「你开始说话时才计时。」
// caption + 「和 Dr Minna 聊聊」 CTA). The complete plans list and the recap
// notes history survive (Constraint 7) folded under 「全部计划与复盘」.
//
// The greeting is 「你好，{nickname}。」 with the nickname B3 stored on
// consent/accept (GET /consent/latest hands it back); without one it falls
// back to 「你好。」. Site header/footer stay (d16/m12 carry the same shell).
//
// 人像卡 CTA「和 Dr Minna 聊聊」：先弹模式选择框（TalkModeChooser，产品负责人定案
// 2026-12-25，全站四个同名按钮共用同一个），选完再跳转；剩余分钟取账本的
// remainingSeconds（拿不到为 null = 未知，不置灰）。
import { computed, onMounted, ref } from 'vue'
import ParentHeader from '../../components/parent/ParentHeader.vue'
import TalkModeChooser from '../../components/parent/TalkModeChooser.vue'
import { useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { talkModeTarget, type TalkMode } from '../../utils/talkMode'
// 参考资产（A1 拷入 src/assets/ref，保留参考原名）：d16/m12 人像 + 装饰叶。
import portraitDesktopUrl from '../../assets/ref/d16-portrait.jpg'
import portraitMobileUrl from '../../assets/ref/m12-portrait.jpg'
import decorLeavesUrl from '../../assets/ref/decor-leaves.png'
import planLeafUrl from '../../assets/ref/icon-plan-leaf.png'
import type { ParentApiError } from '../../services/parentAuth'
import { getLatestConsent } from '../../services/parentAuth'
import {
  deletePlan,
  fetchMyLedger,
  listPlans,
  listReports,
  returnGreeting,
  updatePlan,
  type ActionPlan,
  type SessionReportListItem,
} from '../../services/plans'

type LoadState = 'loading' | 'ready' | 'error'

const { t } = useI18n()
const router = useRouter()

const state = ref<LoadState>('loading')
const errorMessage = ref('')
const plans = ref<ActionPlan[]>([])
const reports = ref<SessionReportListItem[]>([])
const remainingSeconds = ref<number | null>(null)
const nickname = ref('')
const returnGreetingText = ref('')
const latestPlanId = ref('')

const editingId = ref('')
const editTitle = ref('')
const editDetail = ref('')
const confirmDeleteId = ref('')
const busyPlanId = ref('')
const notice = ref('')

/** 「上次保存的计划」卡 = 最新一条行动方案（优先用问候接口给的 plan_id）。 */
const latestPlan = computed<ActionPlan | null>(() => {
  if (plans.value.length === 0) return null
  return plans.value.find(plan => plan.id === latestPlanId.value) ?? plans.value[0]
})

/** 参考稿计划卡只有一句话：详情优先（B5 保存的一句话就存在 detail）。 */
const latestPlanLine = computed(() => {
  const plan = latestPlan.value
  if (!plan) return ''
  return plan.detail || plan.title
})

const quotaMinutes = computed(() => {
  if (remainingSeconds.value === null) return null
  return Math.max(0, Math.round(remainingSeconds.value / 60))
})

const greetLine = computed(() =>
  nickname.value ? t('parent.plan.greetNickname', { nickname: nickname.value }) : t('parent.plan.greetPlain'),
)

function friendlyError(error: unknown): string {
  const apiError = error as ParentApiError
  if (apiError?.status === 0) return t('u.netOffline')
  return t('u.loadFailed')
}

async function load(): Promise<void> {
  state.value = 'loading'
  errorMessage.value = ''
  try {
    const [planRes, reportRes, greetingRes, ledgerRes, consentRes] = await Promise.all([
      listPlans(),
      listReports(),
      returnGreeting().catch(() => null),
      fetchMyLedger().catch(() => null),
      // B3 的昵称链：GET /consent/latest（bearer）带回 consent 时填的称呼。
      getLatestConsent().catch(() => null),
    ])
    plans.value = planRes.plans
    reports.value = reportRes.reports
    latestPlanId.value = greetingRes?.plan_id ?? ''
    returnGreetingText.value = greetingRes?.greeting_zh ?? ''
    remainingSeconds.value = ledgerRes?.remaining_seconds ?? null
    nickname.value = (consentRes?.nickname ?? '').trim()
    state.value = 'ready'
  } catch (error) {
    errorMessage.value = friendlyError(error)
    state.value = 'error'
  }
}

function beginEdit(plan: ActionPlan): void {
  editingId.value = plan.id
  editTitle.value = plan.title
  editDetail.value = plan.detail
  notice.value = ''
  confirmDeleteId.value = ''
}

function cancelEdit(): void {
  editingId.value = ''
  editTitle.value = ''
  editDetail.value = ''
}

async function saveEdit(): Promise<void> {
  const planId = editingId.value
  if (!planId || !editTitle.value.trim()) {
    notice.value = t('parent.plan.nameRequired')
    return
  }
  busyPlanId.value = planId
  try {
    await updatePlan(planId, { title: editTitle.value.trim(), detail: editDetail.value.trim() })
    notice.value = t('parent.plan.saved')
    cancelEdit()
    const res = await listPlans()
    plans.value = res.plans
    await refreshGreeting()
  } catch (error) {
    notice.value = friendlyError(error)
  } finally {
    busyPlanId.value = ''
  }
}

async function refreshGreeting(): Promise<void> {
  try {
    const greetingRes = await returnGreeting()
    latestPlanId.value = greetingRes.plan_id ?? latestPlanId.value
    returnGreetingText.value = greetingRes.greeting_zh ?? ''
  } catch {
    returnGreetingText.value = ''
  }
}

function askDelete(planId: string): void {
  confirmDeleteId.value = planId
  cancelEdit()
  notice.value = ''
}

function cancelDelete(): void {
  confirmDeleteId.value = ''
}

async function confirmDelete(): Promise<void> {
  const planId = confirmDeleteId.value
  if (!planId) return
  busyPlanId.value = planId
  try {
    await deletePlan(planId)
    plans.value = plans.value.filter(plan => plan.id !== planId)
    notice.value = t('parent.plan.deleted')
    await refreshGreeting()
  } catch (error) {
    notice.value = friendlyError(error)
  } finally {
    busyPlanId.value = ''
    confirmDeleteId.value = ''
  }
}

function reportTitle(report: SessionReportListItem): string {
  if (report.status === 'ready') return t('parent.plan.notesReady')
  if (report.status === 'pending') return t('parent.plan.notesPending')
  return t('parent.plan.notesFailed')
}

const talkOpen = ref(false)

// 不再直接去 /parent/call-prep：先让家长在「数字人视频通话 / 语音对话」里选。
function openTalk(): void {
  talkOpen.value = true
}

function onTalkSelect(mode: TalkMode): void {
  void router.push(talkModeTarget(mode))
}

onMounted(() => {
  void load()
})
</script>

<template>
  <ParentHeader />
  <main class="plan-page">
    <!-- 参考稿装饰叶（d16 左下镜像 / m12 右上淡叶），纯装饰。 -->
    <div class="decor is-desktop" aria-hidden="true">
      <img :src="decorLeavesUrl" alt="">
    </div>
    <div class="decor is-mobile" aria-hidden="true">
      <img :src="decorLeavesUrl" alt="">
    </div>

    <div v-if="state === 'loading'" class="state-block" aria-busy="true">
      <div class="skeleton line-skeleton"></div>
      <div class="skeleton line-skeleton short"></div>
    </div>

    <div v-else-if="state === 'error'" class="state-block">
      <p class="state-text">{{ errorMessage }}</p>
      <button type="button" class="ghost-button" @click="load">{{ t('u.retry') }}</button>
    </div>

    <template v-else>
      <div class="plan-grid">
        <div class="main-col">
          <h1 class="greet">{{ greetLine }}</h1>
          <p v-if="quotaMinutes !== null" class="minutes">
            {{ t('parent.plan.minutesLeft', { n: quotaMinutes }) }}
          </p>

          <!-- 上次保存的计划（最新一条）：展示 / inline 编辑 / 删除确认 三态。 -->
          <section class="plan-card" data-testid="last-plan-card">
            <div class="plan-head">
              <img class="plan-leaf" :src="planLeafUrl" alt="" aria-hidden="true">
              <p class="plan-label">{{ t('parent.plan.lastSaved') }}</p>
            </div>

            <template v-if="latestPlan">
              <template v-if="editingId === latestPlan.id">
                <label class="field-label" for="edit-title">{{ t('parent.plan.nameLabel') }}</label>
                <input id="edit-title" v-model="editTitle" class="field-input" type="text" :maxlength="40" />
                <label class="field-label" for="edit-detail">{{ t('parent.plan.howLabel') }}</label>
                <textarea id="edit-detail" v-model="editDetail" class="field-input area" rows="3" :maxlength="120"></textarea>
                <div class="row-actions">
                  <button type="button" class="pill-button solid" :disabled="busyPlanId === latestPlan.id" @click="saveEdit">
                    {{ t('parent.plan.saveEdit') }}
                  </button>
                  <button type="button" class="pill-button outline" @click="cancelEdit">{{ t('parent.plan.cancelEdit') }}</button>
                </div>
              </template>

              <template v-else-if="confirmDeleteId === latestPlan.id">
                <p class="plan-line">{{ latestPlanLine }}</p>
                <p class="confirm-copy">{{ t('parent.plan.deleteConfirm') }}</p>
                <div class="row-actions">
                  <button type="button" class="pill-button solid danger" :disabled="busyPlanId === latestPlan.id" @click="confirmDelete">
                    {{ t('parent.plan.confirmDelete') }}
                  </button>
                  <button type="button" class="pill-button outline" @click="cancelDelete">{{ t('parent.plan.keepIt') }}</button>
                </div>
              </template>

              <template v-else>
                <p class="plan-line">{{ latestPlanLine }}</p>
                <hr class="plan-divider" aria-hidden="true">
                <div class="row-actions">
                  <button type="button" class="pill-button outline" @click="beginEdit(latestPlan)">
                    {{ t('parent.plan.editPill') }}
                  </button>
                  <button type="button" class="pill-button outline" @click="askDelete(latestPlan.id)">
                    {{ t('parent.plan.deletePill') }}
                  </button>
                </div>
              </template>
            </template>

            <p v-else class="plan-line plan-line--empty">{{ t('parent.plan.plansEmpty') }}</p>

            <p v-if="notice" class="notice calm">{{ notice }}</p>
          </section>
        </div>

        <!-- 人像卡：d16 竖照片卡 / m12 圆照片 + 同卡说明与 CTA。 -->
        <aside class="portrait-card">
          <div class="portrait-frame">
            <img class="portrait is-desktop" :src="portraitDesktopUrl" alt="">
            <img class="portrait is-mobile" :src="portraitMobileUrl" alt="">
          </div>
          <p class="portrait-caption">{{ t('parent.plan.caption') }}</p>
          <button type="button" class="chat-cta" @click="openTalk">
            {{ t('parent.audio.guideTalk') }}
          </button>
        </aside>
      </div>

      <!-- 「和 Dr Minna 聊聊」模式选择框：全站四个同名按钮共用的同一个组件（遮罩居中）。 -->
      <TalkModeChooser
        :open="talkOpen"
        :remaining-seconds="remainingSeconds"
        @close="talkOpen = false"
        @select="onTalkSelect"
      />

      <!-- 现有完整行动方案列表 + 复盘笔记历史（约束 7 保留），折叠收起。 -->
      <details class="archive">
        <summary class="archive-summary">
          <span>{{ t('parent.plan.allArchive') }}</span>
          <span class="archive-caret" aria-hidden="true"></span>
        </summary>
        <div class="archive-body">
          <p v-if="plans.length === 0" class="empty-text">
            {{ t('parent.plan.plansEmpty') }}
          </p>

          <ul v-else class="plan-list">
            <li v-for="plan in plans" :key="plan.id" class="plan-item">
              <!-- B8M1: the latest plan's edit/delete interactive states render
                   in the last-plan card above; the fold shows a plain read-only
                   copy so the form / delete-confirm never renders twice (twin
                   v-model bindings, twin save/confirm buttons). -->
              <template v-if="plan.id === latestPlan?.id && (editingId === plan.id || confirmDeleteId === plan.id)">
                <p class="item-title">{{ plan.title }}</p>
                <p class="item-detail">{{ plan.detail }}</p>
              </template>

              <template v-else-if="editingId === plan.id">
                <label class="field-label" for="archive-edit-title">{{ t('parent.plan.nameLabel') }}</label>
                <input id="archive-edit-title" v-model="editTitle" class="field-input" type="text" :maxlength="40" />
                <label class="field-label" for="archive-edit-detail">{{ t('parent.plan.howLabel') }}</label>
                <textarea id="archive-edit-detail" v-model="editDetail" class="field-input area" rows="3" :maxlength="120"></textarea>
                <div class="row-actions">
                  <button type="button" class="pill-button solid" :disabled="busyPlanId === plan.id" @click="saveEdit">
                    {{ t('parent.plan.saveEdit') }}
                  </button>
                  <button type="button" class="pill-button outline" @click="cancelEdit">{{ t('parent.plan.cancelEdit') }}</button>
                </div>
              </template>

              <template v-else-if="confirmDeleteId === plan.id">
                <p class="item-title">{{ plan.title }}</p>
                <p class="item-detail">{{ plan.detail }}</p>
                <p class="confirm-copy">{{ t('parent.plan.deleteConfirm') }}</p>
                <div class="row-actions">
                  <button type="button" class="pill-button solid danger" :disabled="busyPlanId === plan.id" @click="confirmDelete">
                    {{ t('parent.plan.confirmDelete') }}
                  </button>
                  <button type="button" class="pill-button outline" @click="cancelDelete">{{ t('parent.plan.keepIt') }}</button>
                </div>
              </template>

              <template v-else>
                <p class="item-title">{{ plan.title }}</p>
                <p class="item-detail">{{ plan.detail }}</p>
                <div class="row-actions">
                  <button type="button" class="pill-button outline" @click="beginEdit(plan)">{{ t('u.edit') }}</button>
                  <button type="button" class="pill-button outline danger" @click="askDelete(plan.id)">{{ t('u.delete') }}</button>
                </div>
              </template>
            </li>
          </ul>

          <p v-if="returnGreetingText" class="greeting-block">
            <span class="greeting-label">{{ t('parent.plan.greetingLabel') }}</span>
            <span class="greeting-text">{{ returnGreetingText }}</span>
          </p>

          <h2 class="notes-title">{{ t('parent.plan.notesTitle') }}</h2>

          <p v-if="reports.length === 0" class="empty-text">
            {{ t('parent.plan.notesEmpty') }}
          </p>

          <ul v-else class="report-list">
            <li v-for="report in reports" :key="report.report_id" class="report-item">
              <div class="report-head">
                <span class="report-status">{{ reportTitle(report) }}</span>
                <span
                  class="style-badge"
                  :class="{ ok: report.status === 'ready' && report.style_check_passed, off: report.status !== 'ready' }"
                >
                  {{
                    report.status === 'ready'
                      ? report.style_check_passed
                        ? t('parent.plan.stylePassed')
                        : t('parent.plan.styleReview')
                      : t('parent.plan.preparingBadge')
                  }}
                </span>
              </div>

              <template v-if="report.status === 'ready'">
                <p class="report-line"><span class="line-label">{{ t('parent.plan.coreConcern') }}</span>{{ report.core_concern || '—' }}</p>
                <p class="report-line"><span class="line-label">{{ t('parent.plan.empathy') }}</span>{{ report.empathy_affirmation || '—' }}</p>
                <p class="report-line"><span class="line-label">{{ t('parent.plan.nextStep') }}</span>{{ report.next_step_try || '—' }}</p>
              </template>
              <p v-else-if="report.status === 'pending'" class="report-line">
                {{ t('parent.plan.pendingLine') }}
              </p>
              <p v-else class="report-line">
                {{ t('parent.plan.failedLine') }}
              </p>
            </li>
          </ul>
        </div>
      </details>
    </template>
  </main>
</template>

<style scoped>
/* 手机版式（m12，780×1560@2x 逐层几何）在前；≥1280 切 d16 桌面版式（1440×810）。 */
.plan-page {
  position: relative;
  min-height: 100vh;
  box-sizing: border-box;
  padding: 20px 13.5px 48px;
  background: var(--color-myplan-page-mobile);
  color: var(--color-heading);
  font-family: var(--font-sans);
  overflow: hidden;
}

.decor.is-desktop {
  display: none;
}

/* m12.leaves：右上淡叶（opacity .22，110×160）。 */
.decor.is-mobile {
  position: absolute;
  top: 70px;
  right: 0;
  width: 110px;
  height: 160px;
  overflow: hidden;
  pointer-events: none;
}

.decor.is-mobile img {
  width: 100%;
  height: 100%;
  object-fit: cover;
  opacity: 0.22;
}

.plan-grid {
  position: relative;
  z-index: 1;
  max-width: 363px;
  margin: 0 auto;
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  gap: 24px;
}

.greet {
  margin: 46px 0 0;
  padding-left: 9.5px;
  font-family: var(--font-serif);
  font-size: 33px;
  font-weight: 600;
  line-height: 44px;
  color: var(--color-myplan-greet-mobile);
}

.minutes {
  margin: 16px 0 0;
  padding-left: 9.5px;
  font-size: 19px;
  line-height: 26px;
  color: var(--color-myplan-minutes-mobile);
}

/* ---- 上次保存的计划卡（m12：363 宽 r28 白卡；圆叶 52 + 右侧标题/一句话） ---- */
.plan-card {
  margin-top: 27px;
  box-sizing: border-box;
  border-radius: 28px;
  background: var(--color-myplan-card-mobile);
  box-shadow: var(--shadow-myplan-card-mobile);
  padding: 25px 22px 22px;
}

.plan-head {
  display: flex;
  align-items: center;
  gap: 17px;
}

.plan-leaf {
  flex: none;
  width: 52px;
  height: 57px;
  object-fit: contain;
}

.plan-label {
  margin: 0;
  font-family: var(--font-serif);
  font-size: 20px;
  font-weight: 600;
  line-height: 27px;
  color: var(--color-myplan-label-mobile);
}

.plan-line {
  margin: 6px 0 0 69px;
  font-size: 14px;
  line-height: 20px;
  color: var(--color-myplan-line-mobile);
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}

.plan-line--empty {
  margin-left: 0;
  color: var(--color-secondary);
}

.plan-divider {
  display: none;
}

.row-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
  margin-top: 16px;
}

/* 参考双胶囊：修改计划 / 删除计划（m12 306×87@2x → 153×44 r22 描边）。 */
.pill-button {
  flex: 1 1 0;
  min-width: 120px;
  box-sizing: border-box;
  border: 1.5px solid var(--color-myplan-pill-border-mobile);
  border-radius: 22px;
  background: transparent;
  color: var(--color-myplan-pill-text-mobile);
  font-family: inherit;
  font-size: 15px;
  font-weight: 500;
  padding: 11px 10px;
  cursor: pointer;
}

.pill-button:active {
  background: var(--color-mint-panel);
}

.pill-button.solid {
  border: none;
  background: var(--color-primary);
  color: var(--color-call-on-green);
}

.pill-button.solid:active {
  background: var(--color-primary-active);
}

.pill-button.solid.danger {
  background: var(--color-urgent);
}

.pill-button:disabled {
  opacity: 0.6;
  cursor: default;
}

.pill-button.outline.danger {
  border-color: var(--color-urgent);
  color: var(--color-urgent);
}

/* ---- 人像卡（m12：圆照片 153 + 右侧三行说明 + 同卡 CTA） ---- */
.portrait-card {
  box-sizing: border-box;
  border-radius: 28px;
  background: var(--color-myplan-card-mobile);
  box-shadow: var(--shadow-myplan-card-mobile);
  padding: 19px 16px 16px;
  display: grid;
  grid-template-columns: 153px minmax(0, 1fr);
  column-gap: 13px;
  align-items: center;
  row-gap: 16px;
}

.portrait-frame {
  width: 153px;
  height: 153px;
  border-radius: 50%;
  overflow: hidden;
}

.portrait {
  width: 100%;
  height: 100%;
  object-fit: cover;
  display: block;
}

.portrait.is-desktop {
  display: none;
}

.portrait-caption {
  margin: 0;
  font-size: 16.5px;
  line-height: 29.5px;
  color: var(--color-myplan-caption-mobile);
  white-space: pre-line;
}

.chat-cta {
  grid-column: 1 / -1;
  width: 100%;
  height: 56px;
  border: none;
  border-radius: 28px;
  background: var(--color-myplan-cta-mobile);
  box-shadow: var(--shadow-myplan-cta-mobile);
  color: var(--color-call-on-green);
  font-family: var(--font-serif);
  font-size: 21px;
  font-weight: 500;
  cursor: pointer;
}

.chat-cta:active {
  background: var(--color-primary-active);
}

/* ---- 折叠「全部计划与复盘」（现有列表/笔记历史的家） ---- */
.archive {
  position: relative;
  z-index: 1;
  max-width: 363px;
  margin: 24px auto 0;
  border: 1px solid var(--color-border);
  border-radius: 20px;
  background: var(--color-myplan-card-mobile);
  padding: 4px 16px;
}

.archive-summary {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 12px 0;
  font-size: 15px;
  font-weight: 600;
  color: var(--color-heading);
  cursor: pointer;
  list-style: none;
}

.archive-summary::-webkit-details-marker {
  display: none;
}

.archive-caret {
  width: 8px;
  height: 8px;
  border-right: 2px solid var(--color-secondary);
  border-bottom: 2px solid var(--color-secondary);
  transform: rotate(45deg);
  transition: transform 0.15s ease;
}

.archive[open] .archive-caret {
  transform: rotate(225deg);
}

.archive-body {
  padding: 2px 0 14px;
}

.plan-list,
.report-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: grid;
  gap: 10px;
}

.plan-item,
.report-item {
  border: 1px solid var(--color-border);
  border-radius: 14px;
  background: var(--color-page-alt);
  padding: 12px 13px;
  display: grid;
  gap: 8px;
}

.item-title {
  margin: 0;
  font-size: 15px;
  color: var(--color-heading);
  font-weight: 600;
}

.item-detail,
.report-line,
.confirm-copy {
  margin: 0;
  font-size: 13px;
  line-height: 1.7;
  color: var(--color-secondary);
  white-space: pre-wrap;
}

.confirm-copy {
  color: var(--color-urgent);
}

.notes-title {
  margin: 18px 0 10px;
  font-size: 17px;
  color: var(--color-heading);
  font-weight: 600;
}

.greeting-block {
  margin: 14px 0;
  border-radius: 14px;
  background: var(--color-mint-panel);
  padding: 12px 14px;
  display: grid;
  gap: 6px;
}

.greeting-label {
  font-size: 12px;
  color: var(--color-secondary);
}

.greeting-text {
  font-size: 14px;
  line-height: 1.7;
  color: var(--color-heading);
}

.report-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
}

.report-status {
  font-size: 13px;
  font-weight: 600;
  color: var(--color-heading);
}

.style-badge {
  border-radius: var(--radius-pill);
  font-size: 11px;
  padding: 3px 10px;
  background: var(--color-mint-panel);
  color: var(--color-primary-active);
  white-space: nowrap;
}

.style-badge.off {
  background: var(--color-page-alt);
  color: var(--color-secondary);
}

.line-label {
  display: block;
  font-size: 11px;
  letter-spacing: 0.08em;
  color: var(--color-secondary);
  margin-bottom: 2px;
}

.report-line + .report-line {
  border-top: 1px solid var(--color-border);
  padding-top: 8px;
}

.field-label {
  font-size: 12px;
  color: var(--color-secondary);
}

.field-input {
  width: 100%;
  border: 1px solid var(--color-border);
  border-radius: 12px;
  background: var(--color-panel);
  padding: 10px 12px;
  font-family: inherit;
  font-size: 14px;
  color: var(--color-heading);
  box-sizing: border-box;
}

.field-input.area {
  resize: vertical;
  line-height: 1.6;
}

.notice.calm {
  margin: 0 0 10px;
  font-size: 13px;
  line-height: 1.6;
  border-radius: 12px;
  padding: 9px 12px;
  background: var(--color-mint-panel);
  color: var(--color-primary-active);
}

.empty-text {
  margin: 0;
  font-size: 13px;
  line-height: 1.7;
  color: var(--color-secondary);
}

/* ---- loading / error 兜底态 ---- */
.state-block {
  max-width: 363px;
  margin: 0 auto;
  padding: 48px 0;
  text-align: center;
}

.state-text {
  margin: 0 0 16px;
  font-size: 15px;
  line-height: 1.7;
  color: var(--color-secondary);
}

.ghost-button {
  border: 1px solid var(--color-primary);
  border-radius: var(--radius-pill);
  background: transparent;
  color: var(--color-primary);
  font-family: inherit;
  font-size: 14px;
  padding: 9px 18px;
  cursor: pointer;
}

.skeleton {
  border-radius: 12px;
  background: var(--color-border);
  animation: pulse 1.4s ease-in-out infinite;
}

.line-skeleton {
  height: 14px;
  margin: 8px auto;
  width: 70%;
}

.line-skeleton.short {
  width: 45%;
}

@keyframes pulse {
  0%,
  100% {
    opacity: 1;
  }
  50% {
    opacity: 0.55;
  }
}

/* ============================== 桌面 d16（≥1280） ============================== */
@media (min-width: 1280px) {
  .plan-page {
    padding: 0 69px 72px;
    background: var(--color-page);
  }

  /* d16.leaves：左下镜像装饰叶（模糊低透明）。 */
  .decor.is-desktop {
    display: block;
    position: absolute;
    left: 0;
    bottom: 0;
    width: 200px;
    height: 270px;
    overflow: hidden;
    pointer-events: none;
  }

  .decor.is-desktop img {
    width: 100%;
    height: 100%;
    object-fit: cover;
    transform: scaleX(-1);
    opacity: 0.4;
    filter: blur(1.5px) saturate(0.6);
  }

  .plan-grid {
    max-width: 1302px;
    grid-template-columns: minmax(0, 1fr) 438px;
    column-gap: 59px;
    align-items: start;
  }

  .main-col {
    padding-top: 80px;
  }

  .greet {
    margin: 0;
    padding-left: 7px;
    font-size: 76px;
    line-height: 90px;
    letter-spacing: 6.5px;
    color: var(--color-myplan-greet);
  }

  .minutes {
    margin: 22px 0 0;
    padding-left: 7px;
    font-size: 42.8px;
    line-height: 50px;
    color: var(--color-myplan-greet);
  }

  /* d16.plan-card：863×333 r30；叶图标行 + 一句话 + 分隔线 + 双胶囊。 */
  .plan-card {
    max-width: 863px;
    margin-top: 55px;
    border-radius: 30px;
    background: var(--color-myplan-card);
    box-shadow: var(--shadow-myplan-card);
    padding: 39px 41px 34px;
  }

  .plan-head {
    gap: 24px;
  }

  .plan-leaf {
    width: 48px;
    height: 43px;
  }

  .plan-label {
    font-family: var(--font-sans);
    font-size: 33.5px;
    font-weight: 400;
    line-height: 44px;
    color: var(--color-myplan-label);
  }

  .plan-line {
    margin: 24px 0 0;
    font-size: 40px;
    line-height: 52px;
    color: var(--color-myplan-line);
  }

  .plan-divider {
    display: block;
    border: none;
    height: 1.5px;
    background: var(--color-myplan-divider);
    margin: 24px 0 0;
  }

  .row-actions {
    margin-top: 30px;
    gap: 24px;
  }

  /* d16 双胶囊 246×74 r37，描边 2px。 */
  .pill-button {
    flex: 0 1 246px;
    min-width: 0;
    border: 2px solid var(--color-myplan-pill-border);
    border-radius: 37px;
    color: var(--color-myplan-pill-text);
    font-size: 28px;
    font-weight: 400;
    padding: 16px 10px;
  }

  /* d16.portrait-card：438×600 r30，照片 415×368 r22 + 居中说明 + CTA。 */
  .portrait-card {
    margin-top: 34px;
    border-radius: 30px;
    background: var(--color-myplan-card);
    box-shadow: var(--shadow-myplan-card);
    padding: 12px 12px 22px;
    display: block;
  }

  .portrait-frame {
    width: 100%;
    height: auto;
    aspect-ratio: 415 / 368;
    border-radius: 22px;
  }

  .portrait.is-desktop {
    display: block;
  }

  .portrait.is-mobile {
    display: none;
  }

  .portrait-caption {
    margin: 28px auto 0;
    max-width: 400px;
    text-align: center;
    font-size: 25.8px;
    line-height: 38px;
    color: var(--color-myplan-caption);
  }

  .chat-cta {
    margin-top: 22px;
    height: 68px;
    border-radius: 34px;
    background: var(--color-myplan-cta);
    font-family: var(--font-sans);
    font-size: 27.5px;
    font-weight: 500;
  }

  .archive {
    max-width: 863px;
    margin-top: 40px;
    border-radius: 30px;
    padding: 4px 24px;
  }

  .archive-summary {
    font-size: 17px;
    padding: 14px 0;
  }

  .state-block {
    max-width: 863px;
  }
}

@media (prefers-reduced-motion: reduce) {
  .skeleton {
    animation: none;
  }

  .archive-caret {
    transition: none;
  }
}
</style>
