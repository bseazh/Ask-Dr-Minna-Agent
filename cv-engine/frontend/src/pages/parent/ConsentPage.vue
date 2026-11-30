<script setup lang="ts">
/**
 * Disclaimer & informed consent gate (Spec 02 M2).
 * Section copy follows prototype v1.13 screen "Disclaimer and privacy" verbatim.
 */
import { onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { MinnaApiError, loadSession, minnaFetch, saveSession } from './session'

const router = useRouter()

const policyVersion = ref('')
const titleZh = ref('开始之前，请先读一读')
const nickname = ref('')
const agreed = ref(false)
const submitting = ref(false)
const errorText = ref('')
const updatedNotice = ref(false)

const SECTIONS_ZH: Array<{ heading: string; items: string[] }> = [
  {
    heading: '关于 AI 分身',
    items: [
      '和你聊天的是 Dr Minna 的 AI 分身，不是 Dr Minna 本人。它的回答由人工智能生成。Dr Minna 会不时查看聊天记录。',
      'AI 分身只根据 Dr Minna 自己的内容和资料库回答。',
      'AI 分身提供一般的育儿知识和支持，不能代替诊断、治疗或心理咨询。它的回答也可能出错，重要的决定请咨询专业人士。',
      '遇到紧急情况，请马上拨打 999（香港、澳门），或 110、120（内地）。',
    ],
  },
  {
    heading: '关于你的资料',
    items: [
      '你的资料会加密保存，只有获得授权的工作人员才能查看。',
      '你和 AI 分身的聊天记录会保存下来。我们会先删除里面的个人资料，例如名字、电话、地址和学校名称，再用这些记录来改进 Dr Minna 的 AI 分身。',
      '如果聊天中出现紧急情况，AI 分身会标记这段对话，并马上通知 Dr Minna 或当值的工作人员。这段对话会保留下来，方便工作人员之后跟进你和孩子的情况。',
      '你自己选择记下的计划，随时可以修改或删除。',
      '学校只会看到所有家长合在一起的统计数据，用来了解这个平台对家长有没有帮助。学校看不到任何一位家长或孩子的资料，也看不到你们聊了什么。',
    ],
  },
  {
    heading: '关于称呼',
    items: [
      '请不要说出孩子的真实姓名。聊到孩子时，只需要说孩子的年龄和小名。',
      '你也不用用自己的真名，可以用一个昵称。',
    ],
  },
]

onMounted(async () => {
  const session = loadSession()
  if (!session) {
    void router.replace({ name: 'parent-login' })
    return
  }
  updatedNotice.value = session.needsConsent && !!session.balanceSeconds
  try {
    const res = await minnaFetch<{ policy_version: string; title_zh: string }>('/consent/latest')
    policyVersion.value = res.policy_version
    if (res.title_zh) titleZh.value = res.title_zh
  } catch (err) {
    errorText.value = err instanceof MinnaApiError ? err.message : '无法加载声明，请重试'
  }
})

async function accept() {
  if (!agreed.value || submitting.value) return
  errorText.value = ''
  submitting.value = true
  try {
    await minnaFetch('/consent/accept', {
      method: 'POST',
      body: JSON.stringify({ policy_version: policyVersion.value, nickname: nickname.value.trim() || undefined }),
    })
    const session = loadSession()
    if (session) {
      saveSession({ ...session, needsConsent: false })
    }
    void router.replace({ name: 'parent-home' })
  } catch (err) {
    errorText.value = err instanceof MinnaApiError ? err.message : '提交失败，请重试'
  } finally {
    submitting.value = false
  }
}
</script>

<template>
  <div class="page">
    <div class="wrap">
      <p class="brand">Ask Dr Minna</p>
      <h1 class="title">{{ titleZh }}</h1>
      <p v-if="updatedNotice" class="updated">使用说明有更新，请再读一次。</p>

      <section v-for="section in SECTIONS_ZH" :key="section.heading" class="section">
        <h2 class="section-title">{{ section.heading }}</h2>
        <p v-for="(item, idx) in section.items" :key="idx" class="item">{{ item }}</p>
      </section>

      <section class="section">
        <h2 class="section-title">你希望 AI 分身怎么称呼你？</h2>
        <input
          v-model="nickname"
          class="input"
          type="text"
          maxlength="30"
          placeholder="昵称（可留空） Nickname (optional)"
        />
      </section>

      <label class="agree-row">
        <input v-model="agreed" class="checkbox" type="checkbox" />
        <span>我已阅读并同意以上关于 AI 使用和隐私的说明。</span>
      </label>

      <button class="btn primary" type="button" :disabled="!agreed || submitting" @click="accept">
        同意并继续 <span class="en">Agree and continue</span>
      </button>
      <p v-if="errorText" class="msg error" role="alert">{{ errorText }}</p>
    </div>
  </div>
</template>

<style scoped>
.page {
  min-height: 100vh;
  background: var(--minna-cream, #faf6ee);
  display: flex;
  justify-content: center;
  padding: 24px 16px 56px;
}
.wrap {
  width: 100%;
  max-width: 375px;
}
.brand {
  font-size: 15px;
  font-weight: 600;
  color: #3e6b52;
  letter-spacing: 0.04em;
  margin-bottom: 20px;
}
.title {
  font-size: 22px;
  color: #274435;
  margin: 0 0 8px;
}
.updated {
  font-size: 14px;
  color: #a04545;
  margin: 0 0 12px;
}
.section {
  background: #ffffff;
  border: 1px solid #e6e0d2;
  border-radius: 16px;
  padding: 16px;
  margin-top: 14px;
}
.section-title {
  font-size: 16px;
  color: #274435;
  margin: 0 0 10px;
}
.item {
  font-size: 14px;
  line-height: 1.8;
  color: #4c5b52;
  margin: 0 0 10px;
}
.input {
  width: 100%;
  box-sizing: border-box;
  font-size: 16px;
  padding: 10px 12px;
  border: 1px solid #d8d2c4;
  border-radius: 10px;
  background: #fffdf8;
  color: #274435;
}
.agree-row {
  display: flex;
  gap: 10px;
  align-items: flex-start;
  font-size: 14px;
  line-height: 1.6;
  color: #4c5b52;
  margin: 18px 0 16px;
  cursor: pointer;
}
.checkbox {
  width: 20px;
  height: 20px;
  accent-color: #3e7b5a;
  flex-shrink: 0;
  margin-top: 2px;
}
.btn {
  width: 100%;
  border: none;
  border-radius: 999px;
  padding: 13px 16px;
  font-size: 16px;
  cursor: pointer;
  background: #3e7b5a;
  color: #fffdf8;
}
.btn:disabled {
  opacity: 0.55;
  cursor: not-allowed;
}
.en {
  display: block;
  font-size: 12px;
  opacity: 0.85;
}
.msg.error {
  font-size: 14px;
  padding: 10px 12px;
  border-radius: 10px;
  margin-top: 10px;
  background: #fdeeee;
  color: #a04545;
}
</style>
