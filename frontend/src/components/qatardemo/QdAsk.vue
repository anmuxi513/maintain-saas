<script setup>
/**
 * 右下角悬浮问答球（`data-role="qd-ask"`）：展开后是输入框 + ≥3 个示例问题
 * （每个示例带 `data-role="qd-ask-example"`）。
 *
 * 后端：`POST /api/v1/assistant/stream`（SSE，事件 token / done / error）—— 与既有
 * `components/globe/useAsk.js` 同一份契约，这里是最小实现（只做流式文本累积）。
 */
import { computed } from 'vue'

import { useQatarDemo } from './useQatarDemo'

const demo = useQatarDemo()
const { t, st } = demo

const examples = computed(() => demo.askExamples.value)

const ask = (text) => {
  st.ask.question = text
  demo.sendAsk(text)
}

const onKey = (event) => {
  if (event.key === 'Enter' && !event.shiftKey) {
    event.preventDefault()
    demo.sendAsk(st.ask.question)
  }
}
</script>

<template>
  <div class="qd-ask" data-role="qd-ask">
    <div v-if="st.ask.open" class="qd-ask-panel">
      <header class="qd-ask-head">
        <span class="qd-ask-title">{{ t('qd.ask.title') }}</span>
        <button type="button" class="qd-icon-btn" :aria-label="t('qd.ask.close')" @click="demo.toggleAsk()">✕</button>
      </header>

      <div v-if="st.ask.asked || st.ask.busy" class="qd-ask-log">
        <p v-if="st.ask.asked" class="qd-ask-q">{{ st.ask.asked }}</p>
        <p v-if="st.ask.answer" class="qd-ask-a">{{ st.ask.answer }}</p>
        <p v-else-if="st.ask.busy" class="qd-ask-thinking">{{ t('qd.ask.thinking') }}</p>
        <p v-if="st.ask.error" class="qd-ask-error">{{ t('qd.ask.error', { error: st.ask.error }) }}</p>
      </div>

      <p class="qd-ask-examples-title">{{ t('qd.ask.examples') }}</p>
      <div class="qd-ask-examples">
        <button
          v-for="(item, index) in examples"
          :key="`ex-${index}`"
          type="button"
          class="qd-ask-example"
          data-role="qd-ask-example"
          @click="ask(item)"
        >{{ item }}</button>
      </div>

      <div class="qd-ask-bar">
        <input
          v-model="st.ask.question"
          type="text"
          class="qd-ask-input"
          :placeholder="t('qd.ask.placeholder')"
          :aria-label="t('qd.ask.placeholder')"
          @keydown="onKey"
        />
        <button
          v-if="st.ask.busy"
          type="button"
          class="qd-ask-send"
          @click="demo.stopAsk()"
        >{{ t('qd.ask.stop') }}</button>
        <button
          v-else
          type="button"
          class="qd-ask-send"
          @click="demo.sendAsk(st.ask.question)"
        >{{ t('qd.ask.send') }}</button>
      </div>

      <p class="qd-ask-foot">{{ t('qd.ask.disclaimer') }}</p>
    </div>

    <button
      type="button"
      class="qd-ask-ball"
      :aria-expanded="st.ask.open ? 'true' : 'false'"
      :aria-label="t('qd.ask.open')"
      data-role="qd-ask-toggle"
      @click="demo.toggleAsk()"
    >{{ st.ask.open ? '✕' : '?' }}</button>
  </div>
</template>
