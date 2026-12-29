<script setup lang="ts">
import { computed, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { RouterLink } from 'vue-router'
import { setLocale, type SupportedLocale } from '../../i18n'
import {
  getLandingCopy,
  LANDING_SCHOOL_QUOTE,
  LANDING_TESTIMONIALS,
  type MomentKey,
} from '../../i18n/landingMessages'
import '../../styles/landing.css'

import heroWideUrl from '../../assets/landing/hero-wide.svg'
import heroTallUrl from '../../assets/landing/hero-tall.svg'
import portraitUrl from '../../assets/landing/dr-minna-chau.jpg'
import sceneFeelingsUrl from '../../assets/landing/scene-feelings.svg'
import sceneHomeworkUrl from '../../assets/landing/scene-homework.svg'
import sceneEverydayUrl from '../../assets/landing/scene-everyday.svg'
import sceneGoodEnoughUrl from '../../assets/landing/scene-good-enough.svg'
import iconAboutUrl from '../../assets/landing/icon-about.svg'
import iconVoiceUrl from '../../assets/landing/icon-voice.svg'
import iconFeelingsUrl from '../../assets/landing/icon-feelings.svg'
import iconHomeworkUrl from '../../assets/landing/icon-homework.svg'
import iconStartUrl from '../../assets/landing/icon-start.svg'
import logoUrl from '../../assets/landing/sproutsmotion-ai-logo.png'

const { locale } = useI18n()

const currentLocale = computed<SupportedLocale>(() => {
  const val = locale.value
  if (val === 'zh-CN' || val === 'zh-TW' || val === 'en-US') return val
  return 'en-US'
})

const copy = computed(() => getLandingCopy(currentLocale.value))

const LOCALE_OPTIONS: ReadonlyArray<{ code: SupportedLocale; label: string; langAttr?: string }> = [
  { code: 'zh-CN', label: '简', langAttr: 'zh-Hans' },
  { code: 'zh-TW', label: '繁', langAttr: 'zh-Hant' },
  { code: 'en-US', label: 'EN', langAttr: 'en' },
]

function switchLocale(next: SupportedLocale) {
  setLocale(next)
}

const MOMENT_KEYS: readonly MomentKey[] = ['feelings', 'homework', 'everyday']
const activeMoment = ref<MomentKey>('feelings')
const tabRefs = ref<Array<HTMLButtonElement | null>>([])

const SCENE_URLS: Record<MomentKey, string> = {
  feelings: sceneFeelingsUrl,
  homework: sceneHomeworkUrl,
  everyday: sceneEverydayUrl,
}

const currentMoment = computed(() => copy.value.moments[activeMoment.value])
const currentSceneUrl = computed(() => SCENE_URLS[activeMoment.value])
const currentPanelClass = computed(() => `lp-panel lp-panel--${activeMoment.value}`)

const momentTabs = computed(() => [
  { key: 'feelings' as const, label: copy.value.t1 },
  { key: 'homework' as const, label: copy.value.t2 },
  { key: 'everyday' as const, label: copy.value.t3 },
])

function selectMoment(key: MomentKey) {
  activeMoment.value = key
}

function onTabKeydown(index: number, event: KeyboardEvent) {
  const step = event.key === 'ArrowRight' ? 1 : event.key === 'ArrowLeft' ? -1 : 0
  if (!step) return
  event.preventDefault()
  const nextIndex = (index + step + MOMENT_KEYS.length) % MOMENT_KEYS.length
  const nextKey = MOMENT_KEYS[nextIndex]
  if (nextKey) {
    activeMoment.value = nextKey
    tabRefs.value[nextIndex]?.focus()
  }
}

const menuOpen = ref(false)
function toggleMenu() {
  menuOpen.value = !menuOpen.value
}
function closeMenu() {
  menuOpen.value = false
}
</script>

<template>
  <div class="landing-root" :data-locale="currentLocale" :lang="currentLocale">
    <a class="lp-skip" href="#lp-main">{{ copy.skip }}</a>

    <header class="lp-header">
      <a class="lp-brand" href="#top">Ask Dr Minna</a>

      <nav
        id="lp-nav"
        :class="{ open: menuOpen }"
        :aria-label="copy.navAria"
        @click="closeMenu"
      >
        <a href="#moments">{{ copy.n1 }}</a>
        <a href="#inside">{{ copy.n2 }}</a>
        <a href="#story">{{ copy.n3 }}</a>
        <a href="#reviews">{{ copy.n4 }}</a>
        <a href="#faq">{{ copy.n5 }}</a>
        <RouterLink class="lp-nav-signin-mobile" to="/login">{{ copy.signin }}</RouterLink>
      </nav>

      <div class="lp-lang" role="group" :aria-label="copy.langAria">
        <button
          v-for="opt in LOCALE_OPTIONS"
          :key="opt.code"
          type="button"
          :lang="opt.langAttr"
          :aria-pressed="currentLocale === opt.code"
          @click="switchLocale(opt.code)"
        >
          {{ opt.label }}
        </button>
      </div>

      <RouterLink class="lp-btn lp-btn--small" to="/login">{{ copy.signin }}</RouterLink>

      <button
        type="button"
        class="lp-menu"
        :aria-expanded="menuOpen"
        aria-controls="lp-nav"
        @click="toggleMenu"
      >
        {{ copy.menu }}
      </button>
    </header>

    <main id="lp-main">
      <!-- 1. Hero -->
      <section class="lp-hero" id="top">
        <div class="lp-hero-text">
          <h1>{{ copy.h1 }}</h1>
          <p>{{ copy.lead }}</p>
          <div class="lp-row">
            <a class="lp-btn" href="#access">{{ copy.cta }}</a>
            <a class="lp-btn lp-btn--line" href="#moments">{{ copy.cta2 }}</a>
          </div>
        </div>
        <picture>
          <source media="(min-width:1000px)" :srcset="heroWideUrl" />
          <img :src="heroTallUrl" :alt="copy.heroImgAlt" />
        </picture>
      </section>

      <!-- 2. Facts -->
      <section class="lp-facts" :aria-label="copy.factsAria">
        <p><strong>{{ copy.f1 }}</strong><span>{{ copy.f1b }}</span></p>
        <p><strong>{{ copy.f2 }}</strong><span>{{ copy.f2b }}</span></p>
        <p><strong>{{ copy.f3 }}</strong><span>{{ copy.f3b }}</span></p>
        <p><strong>{{ copy.f4 }}</strong><span>{{ copy.f4b }}</span></p>
      </section>

      <!-- 3. Welcome -->
      <section class="lp-welcome" id="welcome">
        <div>
          <h2>{{ copy.wvH }}</h2>
          <p>{{ copy.wvP }}</p>
        </div>
        <figure class="lp-film">
          <img :src="portraitUrl" :alt="copy.portraitAlt" />
          <figcaption>
            <strong>{{ copy.film }}</strong>
            <span>{{ copy.film2 }}</span>
          </figcaption>
        </figure>
      </section>

      <!-- 4. Everyday moments (interactive 3-tab preview) -->
      <section class="lp-moments" id="moments">
        <div class="lp-intro">
          <h2>{{ copy.mH }}</h2>
          <p>{{ copy.mP }}</p>
        </div>

        <div class="lp-tabs" role="tablist" :aria-label="copy.momentsTablistAria">
          <button
            v-for="(tab, idx) in momentTabs"
            :key="tab.key"
            :ref="(el) => { tabRefs[idx] = el as HTMLButtonElement | null }"
            type="button"
            role="tab"
            :id="`tab-${tab.key}`"
            aria-controls="lp-moment-panel"
            :aria-selected="activeMoment === tab.key"
            :tabindex="activeMoment === tab.key ? 0 : -1"
            @click="selectMoment(tab.key)"
            @keydown="onTabKeydown(idx, $event)"
          >
            {{ tab.label }}
          </button>
        </div>

        <div
          id="lp-moment-panel"
          :class="currentPanelClass"
          role="tabpanel"
          :aria-labelledby="`tab-${activeMoment}`"
          aria-live="polite"
        >
          <div class="lp-chat">
            <p class="lp-who">
              <img :src="portraitUrl" alt="" />
              <span>{{ copy.who }}</span>
            </p>
            <p class="lp-me">{{ currentMoment.me }}</p>
            <p class="lp-ai">{{ currentMoment.hear }}</p>
            <p class="lp-ai lp-try">{{ currentMoment.tryStep }}</p>
          </div>
          <img class="lp-scene" :src="currentSceneUrl" alt="" />
        </div>

        <p class="lp-note">{{ copy.mNote }}</p>
      </section>

      <!-- 5. Steps -->
      <section class="lp-steps">
        <h2>{{ copy.sH }}</h2>
        <ol>
          <li><h3>{{ copy.s1 }}</h3><p>{{ copy.s1b }}</p></li>
          <li><h3>{{ copy.s2 }}</h3><p>{{ copy.s2b }}</p></li>
          <li><h3>{{ copy.s3 }}</h3><p>{{ copy.s3b }}</p></li>
          <li><h3>{{ copy.s4 }}</h3><p>{{ copy.s4b }}</p></li>
        </ol>
      </section>

      <!-- 6. What's inside -->
      <section class="lp-inside" id="inside">
        <h2>{{ copy.iH }}</h2>
        <article class="lp-talk">
          <img :src="iconAboutUrl" alt="" />
          <div><h3>{{ copy.i1 }}</h3><p>{{ copy.i1b }}</p></div>
        </article>
        <article class="lp-voice">
          <img :src="iconVoiceUrl" alt="" />
          <div><h3>{{ copy.i5 }}</h3><p>{{ copy.i5b }}</p></div>
        </article>
        <article>
          <img :src="iconFeelingsUrl" alt="" />
          <div><h3>{{ copy.i3 }}</h3><p>{{ copy.i3b }}</p></div>
        </article>
        <article>
          <img :src="iconHomeworkUrl" alt="" />
          <div><h3>{{ copy.i4 }}</h3><p>{{ copy.i4b }}</p></div>
        </article>
      </section>

      <!-- 7. Video library topics -->
      <section class="lp-videos" id="videos">
        <div class="lp-intro">
          <h2>{{ copy.i2 }}</h2>
          <p>{{ copy.i2b }}</p>
        </div>
        <div class="lp-topics">
          <div>
            <h3>{{ copy.vg1 }}</h3>
            <ul>
              <li>{{ copy.v1 }}</li>
              <li>{{ copy.v6 }}</li>
              <li>{{ copy.v8 }}</li>
            </ul>
          </div>
          <div>
            <h3>{{ copy.vg2 }}</h3>
            <ul>
              <li>{{ copy.v2 }}</li>
              <li>{{ copy.v3 }}</li>
              <li>{{ copy.v4 }}</li>
            </ul>
          </div>
          <div>
            <h3>{{ copy.vg3 }}</h3>
            <ul>
              <li>{{ copy.v7 }}</li>
              <li>{{ copy.v5 }}</li>
            </ul>
          </div>
        </div>
      </section>

      <!-- 8. Story, Credentials, Team, Makers -->
      <section class="lp-story" id="story">
        <div class="lp-story-top">
          <h2>{{ copy.stH }}</h2>
          <div>
            <p>{{ copy.st1 }}</p>
            <p>{{ copy.st2 }}</p>
            <p>{{ copy.st3 }}</p>
          </div>
        </div>

        <ol class="lp-path">
          <li><strong>{{ copy.p1 }}</strong><span>{{ copy.p1b }}</span></li>
          <li><strong>{{ copy.p2 }}</strong><span>{{ copy.p2b }}</span></li>
          <li><strong>{{ copy.p3 }}</strong><span>{{ copy.p3b }}</span></li>
          <li><strong>{{ copy.p4 }}</strong><span>{{ copy.p4b }}</span></li>
        </ol>

        <div class="lp-creds">
          <div>
            <h3>{{ copy.crH }}</h3>
            <ul>
              <li>{{ copy.cr1 }}</li>
              <li>{{ copy.cr2 }}</li>
              <li>{{ copy.cr3 }}</li>
              <li>{{ copy.cr4 }}</li>
            </ul>
          </div>
          <div class="lp-team">
            <h3>{{ copy.tmH }}</h3>
            <p>{{ copy.tmP }}</p>
            <ul>
              <li>{{ copy.tm1 }}</li>
              <li>{{ copy.tm2 }}</li>
              <li>{{ copy.tm3 }}</li>
              <li>{{ copy.tm4 }}</li>
            </ul>
          </div>
        </div>

        <div class="lp-makers">
          <h2>{{ copy.mkH }}</h2>
          <div class="lp-cols">
            <div>
              <h3>Dr Minna</h3>
              <p>{{ copy.mk1 }}</p>
            </div>
            <div>
              <h3>{{ copy.mk2 }}</h3>
              <p>{{ copy.mk2b }}</p>
            </div>
            <div>
              <h3>WinFlow AI</h3>
              <p class="lp-role">{{ copy.mk3 }}</p>
              <p>{{ copy.mk3b }}</p>
              <a href="https://winflow-ai.com/" target="_blank" rel="noopener">winflow-ai.com</a>
            </div>
          </div>
        </div>
      </section>

      <!-- 9. School neuropsychology & global reach -->
      <section class="lp-differ" id="experience">
        <h2>{{ copy.dH }}</h2>
        <div class="lp-learn">
          <div class="lp-text">
            <p>{{ copy.d1 }}</p>
            <p>{{ copy.d2 }}</p>
          </div>
          <div class="lp-ask">
            <p class="lp-said">{{ copy.d3 }}</p>
            <ul>
              <li>{{ copy.d4 }}</li>
              <li>{{ copy.d5 }}</li>
              <li>{{ copy.d6 }}</li>
            </ul>
          </div>
        </div>

        <div class="lp-travel">
          <svg viewBox="0 0 600 410" role="img" :aria-label="copy.travelSvgAria">
            <path d="M58 96C148 96 202 205 252 205" /><circle cx="58" cy="96" r="7" />
            <path d="M106 74C196 74 202 205 252 205" /><circle cx="106" cy="74" r="7" />
            <path d="M156 102C246 102 202 205 252 205" /><circle cx="156" cy="102" r="7" />
            <path d="M126 126C216 126 202 205 252 205" /><circle cx="126" cy="126" r="7" />
            <text x="120" y="44">{{ copy.wEU }}</text>

            <path d="M58 312C148 312 202 205 252 205" /><circle cx="58" cy="312" r="7" />
            <path d="M106 290C196 290 202 205 252 205" /><circle cx="106" cy="290" r="7" />
            <path d="M156 318C246 318 202 205 252 205" /><circle cx="156" cy="318" r="7" />
            <path d="M126 342C216 342 202 205 252 205" /><circle cx="126" cy="342" r="7" />
            <text x="120" y="382">{{ copy.wUS }}</text>

            <path d="M542 96C452 96 398 205 348 205" /><circle cx="542" cy="96" r="7" />
            <path d="M494 74C404 74 398 205 348 205" /><circle cx="494" cy="74" r="7" />
            <path d="M444 102C354 102 398 205 348 205" /><circle cx="444" cy="102" r="7" />
            <path d="M474 126C384 126 398 205 348 205" /><circle cx="474" cy="126" r="7" />
            <text x="480" y="44">{{ copy.wAS }}</text>

            <path d="M542 312C452 312 398 205 348 205" /><circle cx="542" cy="312" r="7" />
            <path d="M494 290C404 290 398 205 348 205" /><circle cx="494" cy="290" r="7" />
            <path d="M444 318C354 318 398 205 348 205" /><circle cx="444" cy="318" r="7" />
            <path d="M474 342C384 342 398 205 348 205" /><circle cx="474" cy="342" r="7" />
            <text x="480" y="382">{{ copy.wBY }}</text>

            <image
              :href="iconStartUrl"
              x="246"
              y="151"
              width="108"
              height="108"
              clip-path="circle(48%)"
            />
            <text x="300" y="292">{{ copy.p3 }}</text>
          </svg>

          <div class="lp-text">
            <h3>{{ copy.d7 }}</h3>
            <p>{{ copy.d8 }}</p>
            <p>{{ copy.d9 }}</p>
          </div>
        </div>
      </section>

      <!-- 10. Reviews / Families -->
      <section class="lp-reviews" id="reviews">
        <h2>{{ copy.rH }}</h2>
        <figure class="lp-school">
          <blockquote lang="en">
            <p class="lp-lead">{{ LANDING_SCHOOL_QUOTE.lead }}</p>
            <p>{{ LANDING_SCHOOL_QUOTE.body }}</p>
          </blockquote>
          <p v-if="copy.sb" class="lp-tr">{{ copy.sb }}</p>
          <figcaption>
            <strong>{{ LANDING_SCHOOL_QUOTE.author }}</strong><br />
            <span>{{ copy.sb2 }}</span>
          </figcaption>
        </figure>

        <div class="lp-quotes">
          <blockquote v-for="item in LANDING_TESTIMONIALS" :key="item.author" lang="en">
            <p>{{ item.quote }}</p>
            <footer>{{ item.author }}</footer>
          </blockquote>
        </div>

        <p class="lp-note">
          <span>{{ copy.rP }}</span>{{ ' ' }}<span>{{ copy.rNote }}</span>
        </p>
      </section>

      <!-- 11. Good enough -->
      <section class="lp-enough">
        <div>
          <h2>{{ copy.gH }}</h2>
          <p>{{ copy.gP }}</p>
        </div>
        <img :src="sceneGoodEnoughUrl" :alt="copy.enoughImgAlt" />
      </section>

      <!-- 12. Trust & boundaries -->
      <section class="lp-trust" id="trust">
        <h2>{{ copy.trH }}</h2>
        <div class="lp-cols">
          <div><h3>{{ copy.tr1 }}</h3><p>{{ copy.tr1b }}</p></div>
          <div><h3>{{ copy.tr2 }}</h3><p>{{ copy.tr2b }}</p></div>
          <div><h3>{{ copy.tr3 }}</h3><p>{{ copy.tr3b }}</p></div>
          <div><h3>{{ copy.tr4 }}</h3><p>{{ copy.tr4b }}</p></div>
        </div>
        <p class="lp-urgent">{{ copy.urgent }}</p>
      </section>

      <!-- 13. FAQ -->
      <section class="lp-faq" id="faq">
        <h2>{{ copy.qH }}</h2>
        <div>
          <details v-for="(item, idx) in copy.faqs" :key="idx" :open="idx === 0">
            <summary>{{ item.q }}</summary>
            <p>{{ item.a }}</p>
          </details>
        </div>
      </section>

      <!-- 14. Access CTA -->
      <section class="lp-access" id="access">
        <div>
          <h2>{{ copy.xH }}</h2>
          <p>{{ copy.xP }}</p>
        </div>
        <div class="lp-ways">
          <div>
            <h3>{{ copy.x1 }}</h3>
            <p>{{ copy.x1b }}</p>
            <div class="lp-row">
              <RouterLink class="lp-btn lp-btn--light" to="/login">{{ copy.x1c }}</RouterLink>
              <RouterLink class="lp-btn lp-btn--ghost-light" to="/guest">{{ copy.x1Guest }}</RouterLink>
            </div>
          </div>
          <div>
            <h3>{{ copy.x2 }}</h3>
            <p>{{ copy.x2b }}</p>
            <a class="lp-btn lp-btn--light" href="mailto:drminna@sproutsmotion.ai">drminna@sproutsmotion.ai</a>
          </div>
        </div>
      </section>
    </main>

    <footer class="lp-foot">
      <img :src="logoUrl" alt="SproutsMotion AI" />
      <p>
        <strong>Ask Dr Minna</strong><br />
        <span>{{ copy.ft1 }}</span><br />
        <span>{{ copy.ft3 }}</span>{{ ' ' }}
        <a href="https://winflow-ai.com/" target="_blank" rel="noopener">WinFlow AI</a>
      </p>
      <nav :aria-label="copy.footerNavAria">
        <a href="#story">{{ copy.n3 }}</a>
        <a href="#trust">{{ copy.ft2 }}</a>
        <a href="#faq">{{ copy.n5 }}</a>
      </nav>
    </footer>
  </div>
</template>
