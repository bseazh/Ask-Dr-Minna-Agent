<script setup lang="ts">
// 访客入口（2026-12-25，客户演示）：公开路由 /guest。打开即调用 POST /auth/guest 换一个
// **独立的**访客家长账号（不需要手机号/邮箱/密码/邀请码），然后沿现有漏斗进数字人
// 通话准备页：
//   未签知情同意 → /disclaimer?redirect=/parent/call-prep → /consent → 目标页
//   已签（复用的访客会话）→ 直达 /parent/call-prep
// 访客只免账号信息，不绕过同意门：后端对未同意的家长一律 403 CONSENT_REQUIRED，
// 本页也不替访客点「同意」。
// 会话复用规则见 utils/guestEntry.ts（仍是访客且分钟没用完才复用；分钟用完换新访客，
// 客户第二次打开链接永远是完整体验）。探测旧会话用 probeParentSession：过期的残留
// 令牌安静清掉，不触发 401 → /login 漏斗（那会把访客送去要手机号的登录页）。
// 失败留在本页内联说明——开关未开（404）/ 今日名额已满（429）/ 网络或服务异常：
// 都给「用账号登录」的去向，异常类再多一个「重试」。
// 版式沿用确认书页的外壳：字标 + 居中卡片；本页不挂站点 Header/Footer（未登录）。
import { onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import LocaleSwitcher from '../../components/parent/LocaleSwitcher.vue'
import {
  enterAsGuest,
  getLatestConsent,
  probeParentSession,
  setParentToken,
  type ParentApiError,
} from '../../services/parentAuth'
import { GUEST_TARGET, decideGuestSession, guestNextStep } from '../../utils/guestEntry'

const { t } = useI18n()
const router = useRouter()

type State = 'entering' | 'error'
const state = ref<State>('entering')
const errorKey = ref('parent.guest.errDefault')
/** 瞬时类失败（网络 / 服务异常）才给「重试」；未开放、名额已满重试没有意义。 */
const canRetry = ref(false)

async function enter(): Promise<void> {
  state.value = 'entering'
  try {
    // 浏览器里已有可复用的访客会话就接着用，否则新建一个访客。
    const current = await probeParentSession()
    let consented = false
    if (decideGuestSession(current) === 'reuse') {
      try {
        consented = (await getLatestConsent()).accepted === true
      } catch {
        // 读不到就按未同意走：最多再看一次确认书，绝不放行未同意的访客。
        consented = false
      }
    } else {
      const guest = await enterAsGuest()
      setParentToken(guest.access_token)
    }
    if (guestNextStep(consented) === 'call-prep') {
      void router.replace(GUEST_TARGET)
      return
    }
    // redirect 提示随链透传：确认书 → 同意 → 数字人通话准备页（与登录漏斗同一条链）。
    void router.replace({ path: '/disclaimer', query: { redirect: GUEST_TARGET } })
  } catch (error) {
    const apiError = error as ParentApiError
    state.value = 'error'
    if (apiError?.code === 'GUEST_ENTRY_DISABLED') {
      errorKey.value = 'parent.guest.errDisabled'
      canRetry.value = false
    } else if (apiError?.code === 'GUEST_DAILY_LIMIT_REACHED') {
      errorKey.value = 'parent.guest.errLimit'
      canRetry.value = false
    } else if (apiError?.status === 0) {
      errorKey.value = 'u.netOffline'
      canRetry.value = true
    } else {
      errorKey.value = 'parent.guest.errDefault'
      canRetry.value = true
    }
  }
}

function goSignIn(): void {
  void router.replace('/login')
}

onMounted(() => {
  void enter()
})
</script>

<template>
  <main class="guest-page">
    <!-- 字标（与确认书页同款：衬线两行 + 深绿），右侧常驻三语切换。 -->
    <div class="guest-topbar">
      <p class="guest-brand">Ask Dr Minna</p>
      <LocaleSwitcher />
    </div>

    <section class="guest-card" role="status" aria-live="polite" data-testid="guest-entry-card">
      <template v-if="state === 'entering'">
        <h1 class="guest-title">{{ t('parent.guest.title') }}</h1>
        <p class="guest-sub">{{ t('parent.guest.preparing') }}</p>
        <p class="guest-note">{{ t('parent.guest.preparingSub') }}</p>
      </template>

      <template v-else>
        <h1 class="guest-title">{{ t('parent.guest.title') }}</h1>
        <p class="guest-sub" role="alert">{{ t(errorKey) }}</p>
        <div class="guest-actions">
          <button v-if="canRetry" type="button" class="guest-btn" @click="enter">
            {{ t('u.retry') }}
          </button>
          <button type="button" class="guest-btn guest-btn--line" @click="goSignIn">
            {{ t('parent.guest.signIn') }}
          </button>
        </div>
      </template>
    </section>
  </main>
</template>

<style scoped>
.guest-page {
  min-height: 100dvh;
  box-sizing: border-box;
  display: flex;
  flex-direction: column;
  align-items: center;
  padding: 28px 20px 40px;
  background: var(--color-page);
  color: var(--color-heading);
  font-family: var(--font-sans);
}

.guest-topbar {
  width: 100%;
  max-width: 420px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 40px;
}

.guest-brand {
  margin: 0;
  font-family: var(--font-serif);
  font-size: 26px;
  line-height: 32px;
  color: var(--color-wordmark);
}

.guest-card {
  width: 100%;
  max-width: 420px;
  box-sizing: border-box;
  padding: 30px 26px 28px;
  text-align: center;
  background: var(--color-card);
  border-radius: var(--radius-card);
  box-shadow: var(--shadow-login-card);
}

.guest-title {
  margin: 0;
  font-family: var(--font-serif);
  font-size: 28px;
  line-height: 36px;
  font-weight: 600;
  color: var(--color-heading);
}

.guest-sub {
  margin: 14px 0 0;
  font-size: 16px;
  line-height: 1.6;
  color: var(--color-body);
}

.guest-note {
  margin: 10px 0 0;
  font-size: 13px;
  line-height: 1.6;
  color: var(--color-secondary);
}

.guest-actions {
  display: flex;
  flex-wrap: wrap;
  justify-content: center;
  gap: 10px;
  margin-top: 22px;
}

.guest-btn {
  height: 44px;
  padding: 0 26px;
  border: none;
  border-radius: var(--radius-pill);
  background: var(--color-primary);
  color: var(--color-card);
  font-family: inherit;
  font-size: 15px;
  font-weight: 600;
  cursor: pointer;
}

.guest-btn--line {
  background: transparent;
  border: 1.5px solid var(--color-login-line);
  color: var(--color-primary-active);
}

@media (min-width: 1280px) {
  .guest-page {
    padding-top: 56px;
  }

  .guest-brand {
    font-size: 32px;
  }

  .guest-card {
    padding: 40px 44px 38px;
  }
}
</style>
