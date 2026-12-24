<script setup lang="ts">
// C2「认识 Dr Minna」正式页（UI 对齐 07_WEBSITE d07 桌面 / m04 移动），替换 A2 占位页。
// 结构（参考稿逐项）：人像（d07 竖裁 / m04 横裁两份资产，断点切换）+ 大衬线名 +
// 专长卡 + 资历卡 + 联系条（桌面浅灰绿条 / 移动深绿卡，电话+WhatsApp 同 Footer）+
// 「返回」按钮（参考 Link to home → /parent）；移动端另有 m04 顶部 返回箭头+小标题行。
// 文案逐字取自 approved strings（texts/d07-about.json、m04-about.json，二者 zh 值一致），
// 经 i18n parent.about.* 下发（三语同构，繁/EN 按现有翻译惯例）。颜色全部走 token
// （d07 采样的联系条/返回钮两色已入 tokens.css），照片用 A1 拷入的 d07/m04-portrait 资产。
// 断点与外壳一致：<1280 移动版式（m04），≥1280 桌面版式（d07，1280-1439 笔记本档
// 显示字号按比例收缩一档，保证大标题不换行）。
import { useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import ParentHeader from '../../components/parent/ParentHeader.vue'
import d07PortraitUrl from '../../assets/ref/d07-portrait.jpg'
import m04PortraitUrl from '../../assets/ref/m04-portrait.jpg'

const { t } = useI18n()
const router = useRouter()

function goHome(): void {
  void router.push('/parent')
}
</script>

<template>
  <main class="about-page" data-testid="about-page">
    <ParentHeader />

    <div class="about-body">
      <!-- m04 顶部：返回箭头 + 小标题（仅移动版式出现；移动端由它当 h1，
           桌面端整行隐藏、由下方 80px 大标题当 h1 —— 两端各暴露一个 h1）。 -->
      <div class="about-toprow">
        <button type="button" class="about-toprow-back" data-testid="about-toprow-back" :aria-label="t('parent.about.back')" @click="goHome">
          <svg viewBox="0 0 28 28" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
            <path d="M17 5 8 14l9 9" />
          </svg>
        </button>
        <h1 class="about-toprow-title">{{ t('parent.about.title') }}</h1>
      </div>

      <div class="about-grid">
        <!-- d07 竖裁（桌面）/ m04 横裁（移动）两份照片，按断点显隐。 -->
        <div class="about-portrait" data-testid="about-portrait">
          <img class="about-photo about-photo--desktop" :src="d07PortraitUrl" :alt="t('parent.about.name')" />
          <img class="about-photo about-photo--mobile" :src="m04PortraitUrl" :alt="t('parent.about.name')" />
        </div>

        <div class="about-content">
          <h1 class="about-h1">{{ t('parent.about.title') }}</h1>
          <h2 class="about-name">{{ t('parent.about.name') }}</h2>
          <p class="about-sub">{{ t('parent.about.sub') }}</p>
          <p class="about-para">{{ t('parent.about.para') }}</p>

          <div class="about-cards">
            <section class="about-card">
              <h3 class="about-cardtitle">{{ t('parent.about.specialtyTitle') }}</h3>
              <p class="about-item">{{ t('parent.about.specialty1') }}</p>
              <p class="about-item">{{ t('parent.about.specialty2') }}</p>
              <p class="about-item">{{ t('parent.about.specialty3') }}</p>
            </section>

            <section class="about-card">
              <h3 class="about-cardtitle">{{ t('parent.about.credentialTitle') }}</h3>
              <p class="about-item">{{ t('parent.about.credential1') }}</p>
              <p class="about-item">{{ t('parent.about.credential2') }}</p>
              <p class="about-item">{{ t('parent.about.credential3') }}</p>
              <p class="about-item">{{ t('parent.about.credential4') }}</p>
            </section>
          </div>

          <!-- 联系条：桌面=浅灰绿横条三段一行；移动=深绿卡三行堆叠。
               电话/WhatsApp 与全站 Footer（d05/m02）逐字一致。 -->
          <div class="about-bottomrow">
            <div class="about-contact" data-testid="about-contact">
              <h3 class="about-contacttitle">{{ t('parent.about.contactTitle') }}</h3>
              <p class="about-contactline">{{ t('parent.about.contactPhone') }}</p>
              <p class="about-contactline">{{ t('parent.about.contactWhatsapp') }}</p>
            </div>

            <div class="about-footerrow">
              <button type="button" class="about-back" data-testid="about-back" @click="goHome">
                {{ t('parent.about.back') }}
              </button>
            </div>
          </div>
        </div>
      </div>
    </div>
  </main>
</template>

<style scoped>
/* ============================================================
   移动版式（m04，<1280px；390 稿尺寸 = 参考值 ÷2）
   ============================================================ */
.about-page {
  min-height: 100dvh;
  background: var(--color-page);
}

.about-body {
  max-width: 520px;
  margin: 0 auto;
  padding: 10px 16px 26px;
  box-sizing: border-box;
}

/* m04 顶行：箭头 14px + 衬线小标题 16.5px。 */
.about-toprow {
  display: flex;
  align-items: center;
  gap: 17px;
  padding: 4px 0 12px;
}

.about-toprow-back {
  display: grid;
  place-items: center;
  width: 30px;
  height: 30px;
  border: none;
  background: transparent;
  color: var(--color-primary);
  cursor: pointer;
  padding: 0;
}

.about-toprow-back svg {
  width: 15px;
  height: 15px;
}

.about-toprow-title {
  margin: 0;
  font-family: var(--font-serif);
  font-size: 16.5px;
  line-height: 21px;
  font-weight: 500;
  color: var(--color-primary);
}

/* 人像：m04 横裁 288×239 居中，圆角 17。 */
.about-portrait {
  margin: 0 auto;
  width: 74%;
  max-width: 288.5px;
  border-radius: 17px;
  overflow: hidden;
  box-shadow: 0 6px 16px rgba(60, 50, 30, 0.12);
}

.about-photo {
  display: block;
  width: 100%;
  height: auto;
}

.about-photo--desktop {
  display: none;
}

/* 移动端没有 d07 的 80px 大标题（m04 只有顶行小标题 + 居中名字）。 */
.about-h1 {
  display: none;
}

/* 居中大衬线名 + 副题。 */
.about-name {
  margin: 6px 0 0;
  text-align: center;
  font-family: var(--font-serif);
  font-size: 28.5px;
  line-height: 36px;
  font-weight: 500;
  color: var(--color-primary);
}

.about-sub {
  margin: 1px 0 0;
  text-align: center;
  font-family: var(--font-serif);
  font-size: 13.75px;
  line-height: 18px;
  font-weight: 600;
  color: var(--color-primary);
}

.about-para {
  margin: 15px 3.5px 0;
  font-size: 13.65px;
  line-height: 20px;
  color: var(--color-heading);
}

/* 专长 / 资历 卡：奶油白圆角卡（m04 卡底 ≈ --color-card）。 */
.about-cards {
  margin-top: 20px;
  display: flex;
  flex-direction: column;
  gap: 20px;
}

.about-card {
  background: var(--color-card);
  border-radius: 17px;
  box-shadow: 0 3px 12px rgba(80, 70, 50, 0.07);
  padding: 11px 15.5px 14px;
}

.about-cardtitle {
  margin: 0 0 7px;
  font-family: var(--font-serif);
  font-size: 20px;
  line-height: 25px;
  font-weight: 500;
  color: var(--color-primary);
}

/* 资历卡标题在 m04 小一档（33/2=16.5）。 */
.about-card + .about-card .about-cardtitle {
  font-size: 16.5px;
  line-height: 21px;
}

.about-item {
  margin: 0;
  font-size: 13.75px;
  line-height: 19.5px;
  color: var(--color-heading);
}

/* 联系卡：深绿底浅字（m04.card-c 深绿 ≈ --color-primary）。 */
.about-bottomrow {
  margin-top: 20px;
}

.about-contact {
  background: var(--color-primary);
  border-radius: 17px;
  padding: 8px 14.5px 12px;
}

.about-contacttitle {
  margin: 0 0 6px;
  font-family: var(--font-serif);
  font-size: 16px;
  line-height: 21px;
  font-weight: 500;
  color: var(--color-footer-text);
}

.about-contactline {
  margin: 0;
  font-size: 13px;
  line-height: 17px;
  color: var(--color-footer-text);
}

/* 返回胶囊：深绿底居中（m04.back-btn）。 */
.about-footerrow {
  display: flex;
  justify-content: center;
  margin-top: 22px;
}

.about-back {
  min-width: 101px;
  height: 31px;
  border: none;
  border-radius: 999px;
  background: var(--color-primary);
  font-family: inherit;
  font-size: 13px;
  line-height: 18px;
  color: var(--color-footer-text);
  cursor: pointer;
  padding: 0 22px;
}

/* ============================================================
   桌面版式（d07，≥1280px；1440 稿原尺寸）
   ============================================================ */
@media (min-width: 1280px) {
  .about-body {
    max-width: 1440px;
    padding: 20px 48px 42px;
  }

  .about-toprow {
    display: none;
  }

  .about-grid {
    display: flex;
    align-items: flex-start;
    gap: 58px;
  }

  /* d07.portrait-frame：482×715，圆角 34。 */
  .about-portrait {
    flex: none;
    width: 482px;
    max-width: none;
    margin: 0;
    border-radius: 34px;
    box-shadow: 0 6px 24px rgba(60, 70, 55, 0.12);
  }

  .about-photo--mobile {
    display: none;
  }

  .about-photo--desktop {
    display: block;
  }

  .about-content {
    flex: 1;
    min-width: 0;
    padding-top: 33px;
  }

  /* d07.h1：80px 衬线大标题（移动端隐藏的那一个在这里恢复）。 */
  .about-h1 {
    display: block;
    margin: 0;
    font-family: var(--font-serif);
    font-size: 80px;
    line-height: 96px;
    font-weight: 600;
    letter-spacing: 1.5px;
    color: var(--color-primary);
    white-space: nowrap;
  }

  .about-name {
    margin: 20px 0 0;
    text-align: left;
    font-size: 46px;
    line-height: 56px;
    letter-spacing: 0.9px;
  }

  .about-sub {
    margin: 10px 0 0;
    text-align: left;
    font-size: 27px;
    line-height: 40px;
    font-weight: 500;
    letter-spacing: 0.3px;
  }

  .about-para {
    margin: 21px 0 0;
    max-width: 722px;
    font-size: 23px;
    line-height: 37px;
    letter-spacing: 0.6px;
  }

  /* d07 双卡并排：406 + 397 + 18 间距。参考稿的卡排/联系条比文字列左移
     11px（d07 卡 x577 vs 标题 x588），照搬既还原细节又给首条专长让出
     不换行所需的几个像素。 */
  .about-cards,
  .about-bottomrow {
    margin-left: -11px;
  }

  .about-cards {
    flex-direction: row;
    align-items: stretch;
    gap: 18px;
    margin-top: 32px;
  }

  .about-card {
    flex: 0 1 406px;
    border-radius: 26px;
    box-shadow: 0 4px 22px rgba(70, 80, 60, 0.07), 0 0 0 1px rgba(70, 80, 60, 0.03);
    padding: 18px 14px 20px 23px;
    box-sizing: border-box;
  }

  .about-card + .about-card {
    flex-basis: 397px;
  }

  /* d07 卡标题是无衬线 22px（c1/c2-title），与移动版衬线大标题不同。 */
  .about-cardtitle {
    font-size: 22px;
    line-height: 34px;
    margin-bottom: 16px;
    font-family: var(--font-sans);
    font-weight: 500;
    color: var(--color-heading);
  }

  .about-item {
    font-size: 18.2px;
    line-height: 33px;
    letter-spacing: 0.4px;
  }

  .about-card + .about-card .about-item {
    line-height: 30px;
  }

  /* d07 底行：联系条 + 右端「返回」同排（d07.contact y696 = d07.back y696）。 */
  .about-bottomrow {
    margin-top: 26px;
    display: flex;
    align-items: center;
    gap: 28px;
  }

  /* d07.contact：浅灰绿条（--color-about-strip）。 */
  .about-contact {
    flex: none;
    display: flex;
    align-items: center;
    gap: 24px;
    width: 658px;
    max-width: 100%;
    min-height: 56px;
    border-radius: 28px;
    padding: 10px 34px;
    box-sizing: border-box;
  }

  .about-contacttitle {
    margin: 0;
    font-family: var(--font-sans);
    font-size: 19px;
    line-height: 36px;
    font-weight: 400;
    color: var(--color-heading);
    white-space: nowrap;
  }

  .about-contactline {
    font-size: 19px;
    line-height: 36px;
    letter-spacing: 0.2px;
    color: var(--color-heading);
    white-space: nowrap;
  }

  .about-footerrow {
    margin: 0 0 0 auto;
  }

  /* d07.back：135×56 灰绿胶囊（--color-about-back），白字。 */
  .about-back {
    min-width: 135px;
    height: 56px;
    border-radius: 28px;
    background: var(--color-about-back);
    font-size: 20px;
    line-height: 36px;
    font-weight: 500;
    letter-spacing: 1px;
    color: var(--color-card);
    padding: 0;
  }
}

/* 1280-1439 笔记本档：右列收窄 160px，大标题/名字按 0.86 档收缩，
   保证「认识 Dr Minna」不换行、双卡与联系条放得下。 */
@media (min-width: 1280px) and (max-width: 1439px) {
  .about-body {
    padding: 20px 40px 42px;
  }

  .about-grid {
    gap: 40px;
  }

  .about-portrait {
    width: 430px;
  }

  .about-content {
    padding-top: 24px;
  }

  .about-h1 {
    font-size: 68px;
    line-height: 82px;
  }

  .about-name {
    font-size: 40px;
    line-height: 48px;
  }

  .about-sub {
    font-size: 23px;
    line-height: 34px;
  }

  .about-para {
    font-size: 20px;
    line-height: 32px;
  }

  .about-cards {
    gap: 16px;
  }

  .about-card,
  .about-card + .about-card {
    flex: 1 1 0;
  }

  .about-item {
    font-size: 16px;
    line-height: 29px;
  }

  .about-card + .about-card .about-item {
    line-height: 27px;
  }

  .about-contacttitle,
  .about-contactline {
    font-size: 16px;
    line-height: 30px;
  }

  .about-contact {
    flex: 1;
    gap: 16px;
    width: auto;
    padding: 8px 24px;
  }

  .about-back {
    min-width: 120px;
    height: 50px;
    font-size: 17px;
    line-height: 30px;
  }
}
</style>
