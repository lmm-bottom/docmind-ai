<script setup lang="ts">
import { ref, nextTick, watch, onMounted } from 'vue'
import { useChatStore } from '@/stores/chat'
import { listKnowledgeBases, type KnowledgeBase } from '@/api/knowledgeBase'

const chat = useChatStore()
const input = ref('')
const scrollRef = ref<HTMLElement | null>(null)
const kbList = ref<KnowledgeBase[]>([])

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

/** 卡片里选了知识库：绑定该库并重发原问题 */
async function onPickKb(kbId: number, message: string) {
  if (chat.isGenerating) return
  try {
    await chat.chooseKbAndRetry(kbId, message)
    scrollToBottom()
  } catch {
    // 请求层已统一弹窗
  }
}

/** 文档状态展示 */
function statusText(status: string): string {
  if (status === 'completed') return '已完成'
  if (status === 'processing') return '处理中'
  return '失败'
}

function statusType(status: string): 'success' | 'warning' | 'danger' {
  if (status === 'completed') return 'success'
  if (status === 'processing') return 'warning'
  return 'danger'
}

/** 相似度转百分比展示 */
function scoreText(score: number): string {
  return `${(score * 100).toFixed(1)}%`
}

/** 点「新对话」：唯一会创建会话的入口 */
async function clear() {
  if (chat.isGenerating) return
  try {
    await chat.newSession(chat.selectedKbId)
  } catch {
    // 请求层已统一弹窗
  }
}

/**
 * 切换知识库：只改当前选择，不创建会话。
 * 会话在首次发消息时才真正创建（见 stores/chat.ts 的 send）。
 * 注意：el-select 挂载/选项异步加载时会触发 change，这里绝不能建会话，
 * 否则每进一次页面就多一条空会话。
 */
function onKbChange(kbId: number | null) {
  chat.selectedKbId = kbId
}

/** 切换历史会话 */
async function onSessionChange(sessionId: number | null) {
  if (sessionId == null) return
  try {
    await chat.selectSession(sessionId)
    scrollToBottom()
  } catch {
    // 请求层已统一弹窗
  }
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

onMounted(async () => {
  try {
    const [kbs] = await Promise.all([listKnowledgeBases(), chat.loadSessions()])
    kbList.value = kbs
  } catch {
    // 请求层已统一弹窗
  }
})
</script>

<template>
  <div class="chat-page">
    <el-card class="chat-card">
      <template #header>
        <div class="card-header">
          <span>DocMind AI · 智能问答</span>
          <div class="header-tools">
            <el-select
              :model-value="chat.selectedKbId"
              placeholder="全部知识库"
              clearable
              size="small"
              class="kb-select"
              @change="onKbChange"
            >
              <el-option
                v-for="kb in kbList"
                :key="kb.id"
                :label="kb.name"
                :value="kb.id"
              />
            </el-select>
            <el-select
              :model-value="chat.currentSessionId"
              placeholder="新对话"
              clearable
              size="small"
              class="session-select"
              @change="onSessionChange"
            >
              <el-option
                v-for="s in chat.sessions"
                :key="s.id"
                :label="s.title || `会话 #${s.id}`"
                :value="s.id"
              />
            </el-select>
            <el-button size="small" @click="clear" :disabled="chat.isGenerating">
              新对话
            </el-button>
          </div>
        </div>
      </template>

      <div ref="scrollRef" class="messages">
        <div v-if="!chat.messages.length" class="empty-hint">
          <el-empty description="输入一个问题开始对话（可先选知识库）" />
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

            <!-- 未选知识库：让用户先选，选完自动重发原问题 -->
            <div v-if="msg.kbSelect" class="kb-picker">
              <div class="kb-picker-title">选择一个知识库</div>
              <div v-if="!kbList.length" class="kb-picker-empty">
                还没有知识库，请先到知识库页面创建
              </div>
              <div v-else class="kb-picker-list">
                <el-button
                  v-for="kb in kbList"
                  :key="kb.id"
                  size="small"
                  class="kb-picker-item"
                  :disabled="chat.isGenerating"
                  @click="onPickKb(kb.id, msg.kbSelect.message)"
                >
                  {{ kb.name }}
                </el-button>
              </div>
            </div>

            <!-- 文档列表 -->
            <div v-if="msg.docList" class="doc-list">
              <div v-if="!msg.docList.documents.length" class="doc-empty">
                该知识库暂无文档
              </div>
              <div
                v-for="doc in msg.docList.documents"
                :key="doc.id"
                class="doc-item"
              >
                <span class="doc-name">{{ doc.filename }}</span>
                <el-tag :type="statusType(doc.status)" size="small">
                  {{ statusText(doc.status) }}
                </el-tag>
                <span class="doc-meta">{{ doc.chunk_count }} 切片</span>
              </div>
            </div>

            <!-- 引用来源：index 与正文里的 [n] 标号对应 -->
            <div v-if="msg.citations?.length" class="citations">
              <div class="citations-title">引用来源（{{ msg.citations.length }}）</div>
              <div
                v-for="c in msg.citations"
                :key="c.chunk_id"
                class="citation-item"
              >
                <span class="citation-index">[{{ c.index }}]</span>
                <div class="citation-body">
                  <div class="citation-head">
                    <span class="citation-file">{{ c.filename }}</span>
                    <span class="citation-meta">
                      片段 {{ c.chunk_index }} · 相似度 {{ scoreText(c.score) }}
                    </span>
                  </div>
                  <div class="citation-snippet">{{ c.snippet }}</div>
                </div>
              </div>
            </div>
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
  max-width: 860px;
  display: flex;
  flex-direction: column;
}

.card-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  font-weight: 500;
  gap: 12px;
}

.header-tools {
  display: flex;
  align-items: center;
  gap: 8px;
}

.kb-select {
  width: 150px;
}

.session-select {
  width: 160px;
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

/* 知识库选择卡片 */
.kb-picker {
  margin-top: 10px;
  padding: 12px;
  background: #fff;
  border: 1px solid #dcdfe6;
  border-radius: 6px;
}

.kb-picker-title {
  font-size: 13px;
  color: #606266;
  margin-bottom: 8px;
}

.kb-picker-empty {
  font-size: 13px;
  color: #909399;
}

.kb-picker-list {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

.kb-picker-item {
  margin: 0;
}

/* 文档列表 */
.doc-list {
  margin-top: 10px;
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.doc-empty {
  font-size: 13px;
  color: #909399;
}

.doc-item {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 6px 10px;
  background: #fff;
  border: 1px solid #ebeef5;
  border-radius: 4px;
  font-size: 13px;
}

.doc-name {
  flex: 1;
  word-break: break-all;
}

.doc-meta {
  color: #909399;
  font-size: 12px;
  white-space: nowrap;
}

/* 引用来源 */
.citations {
  margin-top: 10px;
  padding-top: 10px;
  border-top: 1px dashed #dcdfe6;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.citations-title {
  font-size: 12px;
  color: #909399;
}

.citation-item {
  display: flex;
  gap: 8px;
  padding: 8px 10px;
  background: #fff;
  border: 1px solid #ebeef5;
  border-radius: 4px;
  font-size: 13px;
}

.citation-index {
  color: #409eff;
  font-weight: 500;
  white-space: nowrap;
}

.citation-body {
  flex: 1;
  min-width: 0;
}

.citation-head {
  display: flex;
  justify-content: space-between;
  align-items: baseline;
  gap: 8px;
  margin-bottom: 4px;
}

.citation-file {
  font-weight: 500;
  word-break: break-all;
}

.citation-meta {
  color: #909399;
  font-size: 12px;
  white-space: nowrap;
}

.citation-snippet {
  color: #606266;
  font-size: 12px;
  line-height: 1.6;
  /* 限制高度，避免长片段把气泡撑得过长 */
  max-height: 96px;
  overflow-y: auto;
  white-space: pre-wrap;
  word-break: break-word;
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
