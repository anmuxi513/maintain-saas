<script setup>
import { ref, computed } from 'vue'
import { marked } from 'marked'
import DOMPurify from 'dompurify'
import { bizT as t } from '../i18n/business'

const props = defineProps({
  message: { type: Object, required: true },
  streaming: { type: Boolean, default: false },
})

const isUser = computed(() => props.message.role === 'user')
const copied = ref(false)

const rendered = computed(() => {
  const text = props.message.content || ''
  return DOMPurify.sanitize(marked.parse(text))
})

async function copy() {
  const text = props.message.content || ''
  try {
    await navigator.clipboard.writeText(text)
  } catch {
    // 兼容非安全上下文：降级复制
    const ta = document.createElement('textarea')
    ta.value = text
    document.body.appendChild(ta)
    ta.select()
    document.execCommand('copy')
    ta.remove()
  }
  copied.value = true
  setTimeout(() => (copied.value = false), 1600)
}
</script>

<template>
  <div class="msg-row" :class="isUser ? 'row-user' : 'row-assistant'">
    <div v-if="!isUser" class="avatar" aria-hidden="true">
      <svg width="15" height="15" viewBox="0 0 24 24" fill="none">
        <rect x="3" y="3" width="18" height="18" rx="5" fill="var(--color-primary)" />
        <path d="M8 8v8M12 8v8M16 8v8" stroke="#fff" stroke-width="1.8" stroke-linecap="round" />
      </svg>
    </div>
    <div class="msg-body">
      <div class="bubble" :class="isUser ? 'bubble-user' : 'bubble-assistant'">
        <div v-if="!isUser && !message.content && streaming" class="typing" :aria-label="t('chat.typingAria')">
          <span></span><span></span><span></span>
        </div>
        <div v-else class="md-body" v-html="rendered"></div>
        <span v-if="!isUser && message.content && streaming" class="cursor" aria-hidden="true"></span>
      </div>
      <button
        v-if="!isUser && message.content"
        class="copy-btn"
        :class="{ 'copied': copied }"
        :aria-label="copied ? t('chat.copied') : t('chat.copyReply')"
        @click="copy"
      >
        <svg v-if="!copied" width="13" height="13" viewBox="0 0 24 24" fill="none" aria-hidden="true">
          <rect x="9" y="9" width="11" height="11" rx="2" stroke="currentColor" stroke-width="1.8" />
          <path d="M5 15V5a2 2 0 0 1 2-2h10" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" />
        </svg>
        <span v-else class="copied-text">{{ t('chat.copied') }}</span>
      </button>
    </div>
  </div>
</template>

<style scoped>
.msg-row {
  display: flex;
  gap: 12px;
  margin-bottom: 22px;
  align-items: flex-start;
  animation: msg-in 0.2s ease both;

  /* 品牌深蓝渐变（用户气泡专用）——与 ChatView.vue 同一口径、同一个变量名：
     浅色 = --color-primary(#1e40af) → #2563eb；暗色由文件末尾覆盖钉回这对深蓝，
     因为暗色主色抬亮成 #3b82f6 后白字只有 3.67:1，气泡正文不达标。 */
  --chat-brand-fill: linear-gradient(135deg, var(--color-primary) 0%, #2563eb 100%);
}
@keyframes msg-in {
  from { opacity: 0; }
  to { opacity: 1; }
}
.row-user { justify-content: flex-end; }
.msg-body {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 5px;
  max-width: min(720px, 82%);
}
.row-user .msg-body { align-items: flex-end; }

.avatar {
  width: 32px;
  height: 32px;
  flex-shrink: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  border-radius: 10px;
  /* 头像底：原来第二档写死 #dbeafe（浅蓝），深底上会变成一块亮斑 ⇒ 改成 muted→card 的令牌组合 */
  background: linear-gradient(135deg, var(--color-muted), var(--color-card));
  box-shadow: inset 0 0 0 1px var(--color-border);
  margin-top: 2px;
}

.bubble {
  max-width: 100%;
  padding: 13px 18px;
  border-radius: 16px;
  font-size: 15px;
  line-height: 1.7;
  word-break: break-word;
}
.bubble-user {
  background: var(--chat-brand-fill);
  color: var(--color-on-primary);
  border-bottom-right-radius: 6px;
  box-shadow: var(--shadow-sm);
}
.bubble-assistant {
  background: var(--color-card);
  border: 1px solid var(--color-border);
  border-bottom-left-radius: 6px;
  box-shadow: var(--shadow-sm);
}
.cursor {
  display: inline-block;
  width: 8px;
  height: 16px;
  margin-left: 2px;
  vertical-align: text-bottom;
  background: var(--color-primary);
  border-radius: 1px;
  animation: blink 1s steps(2) infinite;
}
@keyframes blink { 50% { opacity: 0; } }

.typing { display: inline-flex; gap: 5px; padding: 6px 2px; }
.typing span {
  width: 7px; height: 7px; border-radius: 50%;
  background: var(--color-secondary);
  animation: bounce 1.2s infinite;
}
.typing span:nth-child(2) { animation-delay: 0.15s; }
.typing span:nth-child(3) { animation-delay: 0.3s; }
@keyframes bounce {
  0%, 60%, 100% { transform: translateY(0); opacity: 0.35; }
  30% { transform: translateY(-4px); opacity: 1; }
}

/* markdown 内容样式 */
.md-body :deep(p) { margin: 0 0 8px; }
.md-body :deep(p:last-child) { margin-bottom: 0; }
.md-body :deep(pre) {
  background: #0f172a;
  color: #e2e8f0;
  padding: 14px 16px;
  border-radius: 10px;
  overflow-x: auto;
  font-size: 13px;
  margin: 10px 0;
  border: 1px solid rgba(148, 163, 184, 0.2);
}
.md-body :deep(code) {
  font-family: var(--font-mono);
  font-size: 13px;
  background: var(--color-muted);
  padding: 2px 6px;
  border-radius: 5px;
}
.md-body :deep(pre code) {
  background: transparent;
  padding: 0;
  color: inherit;
}
.md-body :deep(ul), .md-body :deep(ol) { padding-left: 22px; margin: 8px 0; }
.md-body :deep(li) { margin: 4px 0; }
.md-body :deep(h1), .md-body :deep(h2), .md-body :deep(h3) { margin: 14px 0 8px; font-size: 1.08em; font-family: var(--font-heading); }
.md-body :deep(blockquote) {
  border-left: 3px solid var(--color-secondary);
  margin: 10px 0;
  padding: 2px 14px;
  color: var(--color-muted-foreground);
  background: var(--color-muted);
  border-radius: 0 8px 8px 0;
}
.md-body :deep(hr) { border: none; border-top: 1px solid var(--color-border); margin: 14px 0; }
.md-body :deep(a) { color: var(--color-primary); text-decoration: underline; }

/* 复制按钮：纯淡入，无位移（避免鼠标扫过消息时的抖动感） */
.copy-btn {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  border: 1px solid var(--color-border);
  background: var(--color-card);
  color: var(--color-muted-foreground);
  padding: 4px 8px;
  border-radius: 7px;
  cursor: pointer;
  opacity: 0;
  transition: opacity 0.15s ease, color 0.15s ease, border-color 0.15s ease;
  font-size: 12px;
}
.msg-row:hover .copy-btn { opacity: 1; }
.copy-btn:hover {
  color: var(--color-primary);
  border-color: var(--color-secondary);
}
.copy-btn.copied {
  opacity: 1;
  color: #166534;
  border-color: #86efac;
  background: #f0fdf4;
}
.copied-text { font-size: 12px; font-weight: 500; }

/* ============================================================
   暗色主题覆盖（写在本组件自己的 scoped 样式块里）
   ------------------------------------------------------------
   同 ChatView.vue 的口径：写死的浅色已换成令牌，令牌在
   :root[data-theme='dark'] 下自动变暗色值，所以这里只补三处令牌表达不了的：
     ① 代码块（刻意用"编辑器深色底 + 浅字"，浅色下也是深底，暗色下要抬到卡面之上才看得出块）；
     ② 用户气泡的品牌深蓝（白字对比度，见 .msg-row 注释）；
     ③ 复制成功的绿色徽标（浅色"浅底深字"→ 深色"深底浅字"，色值取自 theme.css 的 --hud-ok-*）。
   ---- */

/* 3.1 用户气泡：钉回品牌深蓝（白字 5.1:1） */
:root[data-theme='dark'] .msg-row {
  --chat-brand-fill: linear-gradient(135deg, #1e40af 0%, #2563eb 100%);
}

/* 3.2 代码块：浅色下 #0f172a 与助手气泡(#131c2e)在暗色里几乎同色（亮度差仅 1.03:1），
     只剩一道描边 ⇒ 暗色改成"比气泡亮一档"的 --color-muted 面 + 正文色 */
:root[data-theme='dark'] .md-body :deep(pre) {
  background: var(--color-muted);
  color: var(--color-foreground);
  border-color: var(--color-border);
}
/* 行内代码 / 链接在暗底上要抬亮（--color-primary 深蓝在暗色主题里已换成 #3b82f6，
   但链接还要再亮一档才够醒目） */
:root[data-theme='dark'] .md-body :deep(a) { color: var(--color-secondary); }

/* 3.3 复制成功态：绿色徽标 */
:root[data-theme='dark'] .copy-btn.copied {
  color: #7ee2a8;
  border-color: rgba(74, 222, 128, 0.32);
  background: rgba(22, 101, 52, 0.34);
}
</style>
