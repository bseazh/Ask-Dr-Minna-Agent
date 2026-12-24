<script setup lang="ts">
// A2 全站页脚（UI 对齐 07_WEBSITE d05 桌面 / m02 移动）：深绿底、衬线字标、
// 「联系 Dr Minna」+ 电话/WhatsApp、认识 Dr Minna 与退出登录链接、紧急一行。
// 文案逐字取自参考 approved strings（texts/d05-home-footer.json、m02-home-lower.json）；
// 紧急一行与 parent.home.footerEmergency 同源（参考两稿逐字一致），直接复用。
// variant 由 App.vue 按视口给出：desktop ≥900px（深绿 --color-footer），
// mobile <900px（更浅一档的 --color-footer-mobile，内容全部居中堆叠）。
// R3：桌/移页脚保持参考原样；「退出登录」按 brief 落到 /login（先清 token，
// 让「退出」名副其实）。
import { useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { clearParentToken } from '../../services/parentAuth'
import leafUrl from '../../assets/ref/logo-leaf.png'

defineProps<{
  variant: 'desktop' | 'mobile'
}>()

const { t } = useI18n()
const router = useRouter()

function goAbout(): void {
  void router.push('/parent/about')
}

function signOut(): void {
  clearParentToken()
  void router.push('/login')
}
</script>

<template>
  <footer class="site-footer" :class="`site-footer--${variant}`" data-testid="site-footer">
    <div class="sf-main">
      <p class="sf-wordmark">
        <template v-if="variant === 'desktop'">
          <span class="sf-wm-line">
            Ask
            <img class="sf-leaf" :src="leafUrl" alt="" aria-hidden="true" />
          </span>
          <span class="sf-wm-line">Dr Minna</span>
        </template>
        <template v-else>Ask Dr Minna</template>
      </p>

      <div class="sf-rule sf-rule--vertical" role="presentation"></div>

      <div class="sf-contact">
        <h2 class="sf-contact-title">{{ t('parent.footer.contactTitle') }}</h2>
        <p class="sf-phone">
          <span>{{ t('parent.footer.phone').split('\n')[0] }}</span>
          <span>{{ t('parent.footer.phone').split('\n')[1] }}</span>
        </p>
      </div>

      <div class="sf-rule sf-rule--vertical" role="presentation"></div>

      <nav class="sf-links" :aria-label="t('parent.footer.contactTitle')">
        <button type="button" class="sf-link" @click="goAbout">
          {{ t('parent.footer.aboutLink') }}
        </button>
        <button type="button" class="sf-link" @click="signOut">
          {{ t('parent.footer.signOutLink') }}
        </button>
      </nav>
    </div>

    <div class="sf-rule sf-rule--horizontal" role="presentation"></div>

    <p class="sf-emergency">{{ t('parent.home.footerEmergency') }}</p>
  </footer>
</template>

<style scoped>
.site-footer {
  background: var(--color-footer);
  color: var(--color-footer-text);
  padding: 56px 48px 36px;
  box-sizing: border-box;
}

/* d05：三栏（字标 ｜ 联系 ｜ 链接），竖线分隔，底部横线 + 居中紧急一行。 */
.sf-main {
  max-width: 1344px;
  margin: 0 auto;
  display: flex;
  align-items: center;
  gap: 56px;
  padding: 0 0 36px;
}

.sf-wordmark {
  margin: 0;
  display: flex;
  flex-direction: column;
  font-family: var(--font-serif);
  font-size: 62px;
  line-height: 60px;
  font-weight: 400;
  color: var(--color-footer-text);
  white-space: nowrap;
}

.sf-wm-line {
  display: inline-flex;
  align-items: baseline;
  gap: 10px;
}

.sf-leaf {
  width: 0.62em;
  height: auto;
  align-self: flex-start;
}

.sf-rule--vertical {
  width: 2px;
  align-self: stretch;
  min-height: 120px;
  background: var(--color-border);
  opacity: 0.75;
  flex: none;
}

.sf-contact {
  min-width: 0;
}

.sf-contact-title {
  margin: 0 0 18px;
  font-family: var(--font-serif);
  font-size: 34px;
  font-weight: 600;
  line-height: 48px;
  color: var(--color-footer-text);
}

.sf-phone {
  margin: 0;
  display: flex;
  flex-direction: column;
  gap: 2px;
  font-family: var(--font-serif);
  font-size: 27px;
  font-weight: 400;
  line-height: 41px;
  color: var(--color-footer-text);
}

.sf-links {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.sf-link {
  border: none;
  background: transparent;
  text-align: left;
  font-family: var(--font-serif);
  font-size: 28px;
  line-height: 40px;
  color: var(--color-footer-text);
  padding: 0;
  cursor: pointer;
}

.sf-link:hover {
  text-decoration: underline;
  text-underline-offset: 4px;
}

.sf-rule--horizontal {
  max-width: 1344px;
  margin: 0 auto;
  height: 2px;
  background: var(--color-border);
  opacity: 0.6;
}

.sf-emergency {
  max-width: 1344px;
  margin: 30px auto 0;
  text-align: center;
  font-family: var(--font-serif);
  font-size: 26px;
  line-height: 40px;
  color: var(--color-footer-text);
}

/* m02：更浅一档的深绿，全部居中堆叠，紧凑一档。 */
.site-footer--mobile {
  background: var(--color-footer-mobile);
  padding: 22px 16px 16px;
}

.site-footer--mobile .sf-main {
  flex-direction: column;
  align-items: center;
  gap: 12px;
  padding-bottom: 12px;
}

.site-footer--mobile .sf-wordmark {
  flex-direction: row;
  font-size: 24px;
  line-height: 29px;
  gap: 8px;
}

.site-footer--mobile .sf-rule--vertical {
  display: none;
}

.site-footer--mobile .sf-contact {
  display: flex;
  flex-direction: column;
  align-items: center;
}

.site-footer--mobile .sf-contact-title {
  margin: 0 0 4px;
  font-size: 15px;
  line-height: 17px;
}

.site-footer--mobile .sf-phone {
  align-items: center;
  font-size: 12.5px;
  line-height: 18px;
}

.site-footer--mobile .sf-links {
  flex-direction: row;
  align-items: center;
  gap: 10px;
}

.site-footer--mobile .sf-link {
  font-size: 14px;
  line-height: 17px;
}

/* m02 链接之间的细竖线。 */
.site-footer--mobile .sf-link + .sf-link {
  border-left: 1px solid var(--color-border);
  padding-left: 10px;
}

.site-footer--mobile .sf-rule--horizontal {
  width: 62%;
  margin: 0 auto;
}

.site-footer--mobile .sf-emergency {
  margin-top: 10px;
  font-size: 11px;
  line-height: 15px;
}
</style>
