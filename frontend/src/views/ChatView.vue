<script setup lang="ts">
import { ref, nextTick, watch, onMounted, computed } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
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

/** 当前选中的会话对象，改名/删除都作用于它 */
const currentSession = computed(
  () => chat.sessions.find((s) => s.id === chat.currentSessionId) ?? null,
)

/** 头部副标题：让人一眼看出当前在哪个会话里 */
const sessionLabel = computed(() => {
  if (!currentSession.value) return '尚未开始对话'
  return currentSession.value.title || `会话 #${currentSession.value.id}`
})

/** 改当前会话标题 */
async function renameCurrent() {
  const session = currentSession.value
  if (!session || chat.isGenerating) return
  try {
    const { value } = await ElMessageBox.prompt('会话标题', '重命名会话', {
      inputValue: session.title ?? '',
      inputPlaceholder: '输入新标题',
      inputValidator: (v: string) => (v.trim() ? true : '标题不能为空'),
      confirmButtonText: '保存',
      cancelButtonText: '取消',
    })
    await chat.renameSession(session.id, value.trim())
    ElMessage.success('已重命名')
  } catch {
    // 点取消或请求失败：取消无提示，失败已由请求层统一弹窗
  }
}

/** 删除当前会话（后端级联删除其消息） */
async function removeCurrent() {
  const session = currentSession.value
  if (!session || chat.isGenerating) return
  try {
    await ElMessageBox.confirm(
      `确定删除会话「${session.title || `#${session.id}`}」吗？其中的对话记录会一并删除，且不可恢复。`,
      '确认删除',
      { type: 'warning' },
    )
    await chat.removeSession(session.id)
    ElMessage.success('已删除')
  } catch {
    // 点取消或请求失败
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
  // 本页没有来源文档的勾选入口：把工作台留下的选择清掉，
  // 否则从工作台切过来会莫名其妙只检索那几篇文档。
  chat.selectedDocIds = []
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
    <section class="chat-panel">
      <!-- 第一行：标题 + 会话操作，操作靠右，不再和下拉框挤在一行 -->
      <header class="panel-head">
        <div class="head-text">
          <h2 class="head-title">智能问答</h2>
          <p class="head-sub">{{ sessionLabel }}</p>
        </div>
        <div class="head-actions">
          <el-button type="primary" plain size="small" :disabled="chat.isGenerating" @click="clear">
            新对话
          </el-button>
          <el-button
            size="small"
            text
            :disabled="!currentSession || chat.isGenerating"
            @click="renameCurrent"
          >
            重命名
          </el-button>
          <el-button
            size="small"
            text
            type="danger"
            :disabled="!currentSession || chat.isGenerating"
            @click="removeCurrent"
          >
            删除
          </el-button>
        </div>
      </header>

      <!-- 第二行：检索范围与历史会话，各带文字标签，避免两个下拉框分不清 -->
      <div class="panel-tools">
        <label class="tool">
          <span class="tool-label">知识库</span>
          <el-select
            :model-value="chat.selectedKbId"
            placeholder="全部知识库"
            clearable
            size="small"
            class="tool-select kb-select"
            @change="onKbChange"
          >
            <el-option v-for="kb in kbList" :key="kb.id" :label="kb.name" :value="kb.id" />
          </el-select>
        </label>
        <label class="tool">
          <span class="tool-label">历史会话</span>
          <el-select
            :model-value="chat.currentSessionId"
            placeholder="暂无会话"
            clearable
            filterable
            size="small"
            class="tool-select session-select"
            @change="onSessionChange"
          >
            <el-option
              v-for="s in chat.sessions"
              :key="s.id"
              :label="s.title || `会话 #${s.id}`"
              :value="s.id"
            />
          </el-select>
        </label>
      </div>

      <!-- 消息区：flex:1 撑满剩余高度，只有这一处滚动 -->
      <div ref="scrollRef" class="messages">
        <div v-if="!chat.messages.length" class="empty-state">
          <div class="empty-mark">AI</div>
          <p class="empty-title">有什么可以帮你？</p>
          <p class="empty-desc">
            支持中英文提问；未选择知识库时检索全部知识库，回答下方会附上引用来源
          </p>
        </div>

        <div
          v-for="msg in chat.messages"
          :key="msg.id"
          class="message-row"
          :class="msg.role"
        >
          <el-avatar :size="30" :class="msg.role === 'user' ? 'avatar-user' : 'avatar-ai'">
            {{ msg.role === 'user' ? '我' : 'AI' }}
          </el-avatar>
          <div class="bubble">
            <span class="content">{{ msg.content }}<span v-if="msg.streaming" class="cursor">▋</span></span>

            <!-- 文档列表：未选知识库时列出全部库，每条标出所属库 -->
            <div v-if="msg.docList" class="doc-list">
              <div v-if="!msg.docList.documents.length" class="doc-empty">
                {{ msg.docList.kbName }}暂无文档
              </div>
              <div
                v-for="doc in msg.docList.documents"
                :key="doc.id"
                class="doc-item"
              >
                <span class="doc-name">{{ doc.filename }}</span>
                <el-tag v-if="msg.docList.kbId == null && doc.kb_name" size="small" type="info">
                  {{ doc.kb_name }}
                </el-tag>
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
                    <span v-if="c.kb_name" class="citation-kb">{{ c.kb_name }}</span>
                    <span class="citation-file">{{ c.filename }}</span>
                    <span class="citation-meta">
                      {{ c.page_no != null ? `第 ${c.page_no} 页` : `片段 ${c.chunk_index}` }}
                      · 相似度 {{ scoreText(c.score) }}
                    </span>
                  </div>
                  <div class="citation-snippet">{{ c.snippet }}</div>
                </div>
              </div>
            </div>
          </div>
        </div>
      </div>

      <!-- 输入区：整体一个描边框，按钮收在框内右下角 -->
      <div class="composer">
        <div class="composer-box">
          <el-input
            v-model="input"
            type="textarea"
            :rows="2"
            resize="none"
            placeholder="输入你的问题…"
            :disabled="chat.isGenerating"
            class="composer-input"
            @keydown.enter.exact.prevent="send"
          />
          <div class="composer-bar">
            <span class="composer-hint">Enter 发送 · Shift + Enter 换行</span>
            <el-button
              v-if="chat.isGenerating"
              type="danger"
              plain
              size="small"
              @click="stop"
            >
              停止生成
            </el-button>
            <el-button
              v-else
              type="primary"
              size="small"
              :disabled="!input.trim()"
              @click="send"
            >
              发送
            </el-button>
          </div>
        </div>
      </div>
    </section>
  </div>
</template>

<style scoped>
.chat-page {
  display: flex;
  justify-content: center;
  padding: 20px 24px 24px;
  height: calc(100vh - var(--shell-offset, 124px));
  box-sizing: border-box;
  background: var(--page-bg, #eef1f7);
}

.chat-panel {
  width: 100%;
  max-width: 920px;
  height: 100%;
  display: flex;
  flex-direction: column;
  min-height: 0;
  background: var(--card-bg, #fff);
  border: 1px solid var(--line, #e6eaf2);
  border-radius: 14px;
  box-shadow: 0 6px 24px rgba(16, 42, 92, 0.06);
  overflow: hidden;
}

/* ---------- 头部 ---------- */
.panel-head {
  flex: none;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  padding: 16px 20px 14px;
}

.head-text {
  min-width: 0;
}

.head-title {
  margin: 0;
  font-size: 17px;
  font-weight: 600;
  color: var(--text-strong, #16326b);
  letter-spacing: 0.2px;
}

.head-sub {
  margin: 4px 0 0;
  font-size: 12px;
  color: var(--text-muted, #8a94a6);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.head-actions {
  flex: none;
  display: flex;
  align-items: center;
  gap: 4px;
}

/* ---------- 工具条 ---------- */
.panel-tools {
  flex: none;
  display: flex;
  align-items: center;
  gap: 20px;
  padding: 10px 20px;
  background: #f6f8fc;
  border-top: 1px solid var(--line, #e6eaf2);
  border-bottom: 1px solid var(--line, #e6eaf2);
}

.tool {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}

.tool-label {
  flex: none;
  font-size: 12px;
  color: var(--text-muted, #8a94a6);
}

.tool-select {
  width: 170px;
}

.session-select {
  width: 240px;
}

/* ---------- 消息区 ---------- */
.messages {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  padding: 20px;
  background: #fbfcfe;
}

.messages::-webkit-scrollbar {
  width: 8px;
}

.messages::-webkit-scrollbar-thumb {
  background: #d8dfec;
  border-radius: 4px;
}

.messages::-webkit-scrollbar-thumb:hover {
  background: #c3cddf;
}

.messages::-webkit-scrollbar-track {
  background: transparent;
}

.empty-state {
  height: 100%;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  text-align: center;
  padding-bottom: 24px;
}

.empty-mark {
  width: 48px;
  height: 48px;
  border-radius: 14px;
  display: flex;
  align-items: center;
  justify-content: center;
  color: #fff;
  font-size: 15px;
  font-weight: 600;
  background: linear-gradient(135deg, #3b7bee 0%, #16326b 100%);
  box-shadow: 0 6px 16px rgba(37, 88, 189, 0.22);
}

.empty-title {
  margin: 14px 0 6px;
  font-size: 15px;
  font-weight: 500;
  color: var(--text-strong, #16326b);
}

.empty-desc {
  margin: 0;
  font-size: 12px;
  color: var(--text-muted, #8a94a6);
}

.message-row {
  display: flex;
  gap: 10px;
  margin-bottom: 18px;
  align-items: flex-start;
}

.message-row.user {
  flex-direction: row-reverse;
}

.message-row :deep(.el-avatar) {
  flex: none;
  font-size: 12px;
  line-height: 1;
}

.avatar-user {
  background: #2f6fe4;
  color: #fff;
}

.avatar-ai {
  background: linear-gradient(135deg, #3b7bee 0%, #16326b 100%);
  color: #fff;
}

.bubble {
  max-width: 78%;
  padding: 10px 14px;
  border-radius: 10px;
  line-height: 1.7;
  white-space: pre-wrap;
  word-break: break-word;
  background: #fff;
  border: 1px solid #e8ecf4;
  box-shadow: 0 1px 2px rgba(16, 42, 92, 0.04);
}

.message-row.assistant .bubble {
  border-top-left-radius: 4px;
}

.message-row.user .bubble {
  background: #2f6fe4;
  border-color: #2f6fe4;
  color: #fff;
  border-top-right-radius: 4px;
}

.content {
  font-size: 14px;
}

.cursor {
  animation: blink 1s step-end infinite;
  color: #409eff;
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
  background: #f7f9fc;
  border: 1px solid #e8ecf4;
  border-radius: 6px;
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
  border-top: 1px dashed #e2e7f0;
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
  background: #f7f9fc;
  border: 1px solid #e8ecf4;
  border-radius: 6px;
  font-size: 13px;
}

.citation-index {
  color: #2f6fe4;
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

.citation-kb {
  flex: none;
  font-size: 12px;
  color: #2f6fe4;
  background: #ecf5ff;
  border-radius: 4px;
  padding: 1px 6px;
}

.citation-file {
  font-weight: 500;
  word-break: break-all;
  /* 占满剩余空间，把相似度推到右边 */
  flex: 1;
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

/* ---------- 输入区 ---------- */
.composer {
  flex: none;
  padding: 12px 20px 16px;
  border-top: 1px solid var(--line, #e6eaf2);
  background: #fff;
}

.composer-box {
  padding: 8px 10px 8px 12px;
  border: 1px solid #dfe5f0;
  border-radius: 12px;
  background: #fff;
  transition: border-color 0.15s, box-shadow 0.15s;
}

.composer-box:focus-within {
  border-color: #9dbcf5;
  box-shadow: 0 0 0 3px rgba(47, 111, 228, 0.1);
}

.composer-input :deep(.el-textarea__inner) {
  padding: 0;
  border: 0;
  box-shadow: none;
  background: transparent;
  font-size: 14px;
  line-height: 1.6;
  resize: none;
}

.composer-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-top: 6px;
}

.composer-hint {
  font-size: 12px;
  color: var(--text-muted, #8a94a6);
}

@keyframes blink {
  50% { opacity: 0; }
}

@media (max-width: 720px) {
  .chat-page {
    padding: 12px;
  }

  .panel-head {
    padding: 12px 14px 10px;
  }

  .panel-tools {
    flex-wrap: wrap;
    gap: 10px;
    padding: 10px 14px;
  }

  .tool-select {
    width: 140px;
  }

  .session-select {
    width: 170px;
  }

  .messages {
    padding: 14px;
  }

  .bubble {
    max-width: 86%;
  }

  .composer {
    padding: 10px 14px 14px;
  }
}
</style>
