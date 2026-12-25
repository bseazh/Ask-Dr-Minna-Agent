<script setup lang="ts">
// 「和 Dr Minna 聊聊」模式选择框（产品负责人定案，2026-12-25）。
// 全站四个同名「和 Dr Minna 聊聊」按钮（首页分钟卡 / 视频库提示卡与看完引导卡 / 我的计划
// 人像卡 / 音频页 quota 条与听完引导卡）不再直接跳转，先弹这一个选择框：
//   · 数字人视频通话 = 实心主按钮（用面对面分钟）→ 宿主跳 /parent/call-prep
//   · 语音对话       = 描边次按钮（免费，不扣分钟）→ 宿主跳 /parent/voice
// 本月面对面分钟用完（已知且 ≤ 0）时选择框照常弹出：数字人置灰并写明原因，语音恒可点；
// 分钟数未知（null）不置灰。判定见 utils/talkMode.ts，这里不重复写规则。
// 弹层形态与 ParentHeader 的「改密码 / 撤回知情同意」弹层同款（深色遮罩 + 居中圆角卡片，
// 桌面手机都居中）；遮罩色与投影走 tokens.css 的 --color-veil / --shadow-sheet，组件里
// 不写色值。关闭：点遮罩、点「取消」、按 Esc；打开时焦点进弹层并在弹层内打圈，关闭后
// 焦点还给原来的按钮、body 滚动恢复。组件只发事件不跳转。
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { talkModeOptions, type TalkMode } from '../../utils/talkMode'

const props = defineProps<{
  /** 受控开关：true 时渲染遮罩 + 居中卡片。 */
  open: boolean
  /** 本月面对面剩余秒数；null = 未知（不置灰）。 */
  remainingSeconds: number | null
}>()

const emit = defineEmits<{
  /** 请求关闭（遮罩 / 取消 / Esc；选中选项时也会先发一次，宿主只需在这一处收起）。 */
  close: []
  /** 选中某个模式；跳不跳、跳哪里由宿主页面决定（router.push(talkModeTarget(mode))）。 */
  select: [mode: TalkMode]
}>()

const { t } = useI18n()
const dialogRef = ref<HTMLElement | null>(null)

const options = computed(() => talkModeOptions(props.remainingSeconds))

function requestClose(): void {
  emit('close')
}

function choose(mode: TalkMode): void {
  emit('close')
  emit('select', mode)
}

// 打开前记下焦点与 body 滚动状态，关闭时原样还回去（移动抽屉若正锁着滚动不会被误清）。
let lastFocused: HTMLElement | null = null
let restoreOverflow: string | null = null

// aria-modal 的键盘承诺：Esc 关闭；Tab / Shift+Tab 在弹层内可点的按钮之间打圈。
function onKeydown(event: KeyboardEvent): void {
  if (event.key === 'Escape') {
    event.preventDefault()
    emit('close')
    return
  }
  if (event.key !== 'Tab') return
  const focusables = dialogRef.value?.querySelectorAll<HTMLElement>('button:not(:disabled)')
  if (!focusables || focusables.length === 0) return
  const first = focusables.item(0)
  const last = focusables.item(focusables.length - 1)
  if (!first || !last) return
  const active = document.activeElement
  if (event.shiftKey && (active === first || active === dialogRef.value)) {
    event.preventDefault()
    last.focus()
  } else if (!event.shiftKey && active === last) {
    event.preventDefault()
    first.focus()
  }
}

watch(
  () => props.open,
  async open => {
    if (!open) {
      document.removeEventListener('keydown', onKeydown)
      if (restoreOverflow !== null) {
        document.body.style.overflow = restoreOverflow
        restoreOverflow = null
      }
      lastFocused?.focus()
      lastFocused = null
      return
    }
    lastFocused = document.activeElement instanceof HTMLElement ? document.activeElement : null
    restoreOverflow = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    document.addEventListener('keydown', onKeydown)
    // 等卡片渲染出来再把焦点移进去。
    await nextTick()
    dialogRef.value?.focus()
  },
  { immediate: true },
)

onBeforeUnmount(() => {
  document.removeEventListener('keydown', onKeydown)
  if (restoreOverflow !== null) document.body.style.overflow = restoreOverflow
})
</script>

<template>
  <Teleport to="body">
    <div v-if="open" class="tm-backdrop" data-testid="talk-mode-chooser" @click.self="requestClose">
      <div
        ref="dialogRef"
        class="tm-card"
        role="dialog"
        aria-modal="true"
        aria-labelledby="talk-mode-title"
        aria-describedby="talk-mode-kicker"
        tabindex="-1"
      >
        <p id="talk-mode-title" class="tm-title">{{ t('parent.talkMode.title') }}</p>
        <p id="talk-mode-kicker" class="tm-kicker">{{ t('parent.talkMode.kicker') }}</p>

        <div class="tm-options">
          <div
            v-for="option in options"
            :key="option.mode"
            class="tm-option"
            :class="{ 'tm-option--disabled': option.disabled }"
          >
            <button
              type="button"
              class="tm-choice"
              :class="option.mode === 'avatar' ? 'tm-choice--solid' : 'tm-choice--outline'"
              :disabled="option.disabled"
              :aria-describedby="option.disabled ? 'talk-mode-used-up' : undefined"
              :data-testid="`talk-mode-${option.mode}`"
              @click="choose(option.mode)"
            >
              <!-- 线性小图标随按钮文字取色（currentColor）。 -->
              <svg class="tm-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
                <template v-if="option.mode === 'avatar'">
                  <!-- 数字人：画框里的人像。 -->
                  <rect x="3" y="4.5" width="18" height="15" rx="3" />
                  <circle cx="12" cy="10" r="2.4" />
                  <path d="M7.5 17.5c.7-2.2 2.4-3.4 4.5-3.4s3.8 1.2 4.5 3.4" />
                </template>
                <template v-else>
                  <!-- 语音：对话气泡里的声波。 -->
                  <path d="M12 4.5c4.7 0 8 3 8 6.8 0 3.9-3.3 6.8-8 6.8-.8 0-1.6-.1-2.3-.3L6 19.5l.7-2.9c-1.6-1.2-2.7-3-2.7-5.3 0-3.8 3.3-6.8 8-6.8Z" />
                  <path d="M9.5 10.2v2.2M12 9v4.6M14.5 10.6v1.4" />
                </template>
              </svg>
              <span class="tm-text">
                <span class="tm-choice-title">{{ t(option.labelKey) }}</span>
                <span class="tm-choice-sub">{{ t(option.subKey) }}</span>
              </span>
            </button>
            <!-- 分钟用完的原因紧挨着置灰的数字人选项，提醒色。 -->
            <p v-if="option.disabled" id="talk-mode-used-up" class="tm-used-up">
              {{ t('parent.talkMode.usedUp') }}
            </p>
          </div>
        </div>

        <div class="tm-actions">
          <button type="button" class="tm-cancel" data-testid="talk-mode-cancel" @click="requestClose">
            {{ t('u.cancel') }}
          </button>
        </div>
      </div>
    </div>
  </Teleport>
</template>

<style scoped>
/* 遮罩 + 居中卡片：与 ParentHeader 的弹层同款，颜色 / 投影一律 token。
   遮罩用 flex + 卡片 margin:auto 居中：矮屏（横屏手机）卡片比视口高时仍能从顶部滚起，
   不会被 place-items:center 切掉上半截。 */
.tm-backdrop {
  position: fixed;
  inset: 0;
  z-index: 140;
  display: flex;
  padding: 20px;
  box-sizing: border-box;
  background: var(--color-veil);
  overflow-y: auto;
}

.tm-card {
  width: 100%;
  max-width: 400px;
  margin: auto;
  box-sizing: border-box;
  border: 1px solid var(--color-border);
  border-radius: 20px;
  background: var(--color-card);
  padding: 20px 18px;
  box-shadow: var(--shadow-sheet);
  font-family: var(--font-sans);
  color: var(--color-heading);
  /* 打开时整卡收焦点（tabindex=-1）：读屏先报弹层标题，Tab 再进第一个选项。 */
  outline: none;
}

.tm-title {
  margin: 0 0 4px;
  font-size: 16px;
  font-weight: 700;
  line-height: 1.4;
  color: var(--color-heading);
}

.tm-kicker {
  margin: 0 0 14px;
  font-size: 13px;
  line-height: 1.7;
  color: var(--color-secondary);
}

.tm-options {
  display: grid;
  gap: 10px;
}

.tm-option {
  border-radius: 14px;
}

.tm-choice {
  display: flex;
  align-items: center;
  gap: 12px;
  width: 100%;
  min-height: 64px;
  box-sizing: border-box;
  border-radius: 14px;
  padding: 12px 14px;
  font-family: inherit;
  text-align: left;
  cursor: pointer;
}

/* 数字人视频通话：实心主按钮。 */
.tm-choice--solid {
  border: none;
  background: var(--color-primary);
  color: var(--color-card);
}

.tm-choice--solid:not(:disabled):active {
  background: var(--color-primary-active);
}

/* 语音对话：描边次按钮。 */
.tm-choice--outline {
  border: 1.5px solid var(--color-primary);
  background: transparent;
  color: var(--color-primary-active);
}

/* 数字人置灰：中性灰（浅底 + 细边 + 灰字，文字对比度 ≥ 4.5:1），不用「色压色」。
   灰色卡片由外层 .tm-option--disabled 承担，按钮自身透明。 */
.tm-option--disabled {
  border: 1px solid var(--color-border);
  background: var(--color-page-alt);
}

.tm-choice:disabled {
  background: transparent;
  color: var(--color-secondary);
  cursor: not-allowed;
}

.tm-icon {
  flex: none;
  width: 26px;
  height: 26px;
}

.tm-text {
  display: grid;
  gap: 2px;
  min-width: 0;
}

.tm-choice-title {
  font-size: 16px;
  font-weight: 600;
  line-height: 1.35;
}

.tm-choice-sub {
  font-size: 12.5px;
  line-height: 1.5;
}

.tm-used-up {
  margin: 0;
  /* 与按钮文字列左缘对齐（14 内边距 + 26 图标 + 12 间距）。 */
  padding: 0 14px 10px 52px;
  font-size: 12.5px;
  line-height: 1.5;
  color: var(--color-warn);
}

.tm-actions {
  display: flex;
  justify-content: flex-end;
  margin-top: 16px;
}

/* 「取消」：与 ParentHeader 弹层的幽灵按钮同款描边胶囊。 */
.tm-cancel {
  border: 1px solid var(--color-border);
  border-radius: 999px;
  background: transparent;
  padding: 9px 18px;
  font-family: inherit;
  font-size: 13px;
  font-weight: 600;
  color: var(--color-secondary);
  cursor: pointer;
}
</style>
