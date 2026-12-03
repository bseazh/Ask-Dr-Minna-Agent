/**
 * Wave 12 (Spec 17): the three spoken languages Dr Minna Chau offers on the
 * parent surface — Mandarin, Cantonese and English — plus the stored choice.
 *
 * The codes match the backend session language contract (`zh-CN` | `yue` |
 * `en`); the display copy is parent-facing only: it never leaks voice ids or
 * any pipeline internals, just what the voice sounds like.
 */

export type VoiceLanguage = 'zh-CN' | 'yue' | 'en'

export interface VoiceLanguageOption {
  code: VoiceLanguage
  /** Segmented-control label; Cantonese keeps the traditional 粵 form. */
  label: string
  /** Short aria label for the segment button. */
  aria: string
}

export const VOICE_LANGUAGES: VoiceLanguageOption[] = [
  { code: 'zh-CN', label: '普通话', aria: '普通话' },
  { code: 'yue', label: '粵語', aria: '粤语' },
  { code: 'en', label: 'English', aria: 'English' },
]

export const VOICE_LANGUAGE_STORAGE_KEY = 'minna_voice_language'

export function isVoiceLanguage(value: unknown): value is VoiceLanguage {
  return value === 'zh-CN' || value === 'yue' || value === 'en'
}

export function storedVoiceLanguage(): VoiceLanguage {
  try {
    const raw = window.localStorage.getItem(VOICE_LANGUAGE_STORAGE_KEY)
    if (isVoiceLanguage(raw)) return raw
  } catch {
    // Storage unavailable (private mode): the default stands.
  }
  return 'zh-CN'
}

export function saveVoiceLanguage(code: VoiceLanguage): void {
  try {
    window.localStorage.setItem(VOICE_LANGUAGE_STORAGE_KEY, code)
  } catch {
    // Storage unavailable: the choice stays in-page memory.
  }
}
