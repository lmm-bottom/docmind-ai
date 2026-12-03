<script setup lang="ts">
import { ref, nextTick, watch } from 'vue'
import { useChatStore } from '@/stores/chat'

const chat = useChatStore()
const input = ref('')
const scrollRef = ref<HTMLElement | null>(null)

async function send() {
  const text = input.value.trim()
  if (!text || chat.isGenerating) return
  input.value = ''
  await chat.send(text)
  scrollToBottom()
}

function stop() {
  chat.stop()
}

async function clear() {
  chat.clear()
}

function scrollToBottom() {
  nextTick(() => {
    if (scrollRef.value) {
      scrollRef.value.scrollTop = scrollRef.value.scrollHeight
    }
  })
}

// 监听消息内容变化（流式增量），持续滚动到底部
watch(
  () => chat.messages.map((m) => m.content).join(''),
  scrollToBottom,
)
</script>

<template>
  <div class="chat-page">
    <el-card class="chat-card">
      <template #header>
        <div class="card-header">
          <span>DocMind AI · 智能问答</span>
          <el-button size="small" @click="clear" :disabled="chat.isGenerating || !chat.messages.length">
            清空对话
          </el-button>
        </div>
      </template>

      <div ref="scrollRef" class="messages">
        <div v-if="!chat.messages.length" class="empty-hint">
          <el-empty description="输入一个问题开始对话" />
        </div>

        <div
          v-for="msg in chat.messages"
          :key="msg.id"
          class="message-row"
          :class="msg.role"
        >
          <el-avatar :size="32" :class="msg.role === 'user' ? 'avatar-user' : 'avatar-ai'">
            {{ msg.role === 'user' ? '我' : 'AI' }}
          </el-avatar>
          <div class="bubble">
            <span class="content">{{ msg.content }}<span v-if="msg.streaming" class="cursor">▋</span></span>
          </div>
        </div>
      </div>

      <div class="input-area">
        <el-input
          v-model="input"
          type="textarea"
          :rows="2"
          placeholder="输入你的问题，回车发送（Shift+Enter 换行）"
          :disabled="chat.isGenerating"
          @keydown.enter.exact.prevent="send"
        />
        <div class="actions">
          <el-button
            v-if="chat.isGenerating"
            type="danger"
            @click="stop"
          >
            停止生成
          </el-button>
          <el-button
            v-else
            type="primary"
            :disabled="!input.trim()"
            @click="send"
          >
            发送
          </el-button>
        </div>
      </div>
    </el-card>
  </div>
</template>

<style scoped>
.chat-page {
  display: flex;
  justify-content: center;
  padding: 24px;
  height: calc(100vh - 60px);
  box-sizing: border-box;
  background: #f5f7fa;
}

.chat-card {
  width: 100%;
  max-width: 800px;
  display: flex;
  flex-direction: column;
}

.card-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  font-weight: 500;
}

.messages {
  flex: 1;
  min-height: 400px;
  max-height: calc(100vh - 260px);
  overflow-y: auto;
  padding: 12px 4px;
}

.empty-hint {
  display: flex;
  align-items: center;
  justify-content: center;
  height: 100%;
}

.message-row {
  display: flex;
  gap: 10px;
  margin-bottom: 16px;
  align-items: flex-start;
}

.message-row.user {
  flex-direction: row-reverse;
}

.avatar-user {
  background: #409eff;
}

.avatar-ai {
  background: #67c23a;
}

.bubble {
  max-width: 75%;
  padding: 10px 14px;
  border-radius: 8px;
  background: #eef3fb;
  line-height: 1.6;
  white-space: pre-wrap;
  word-break: break-word;
}

.message-row.user .bubble {
  background: #d9ecff;
}

.content {
  font-size: 14px;
}

.cursor {
  animation: blink 1s step-end infinite;
  color: #409eff;
}

@keyframes blink {
  50% { opacity: 0; }
}

.input-area {
  border-top: 1px solid #e4e7ed;
  padding-top: 12px;
}

.actions {
  display: flex;
  justify-content: flex-end;
  margin-top: 10px;
}
</style>
