<script setup lang="ts">
/**
 * 知识库工作台：左侧来源文档、中间对话、右侧文档预览。
 *
 * 预览的具体实现（PDF 原版渲染 / DOCX 原版渲染 / 文本兜底）在
 * components/DocPreview.vue，这里只负责「打开哪篇、跳到哪一段」。
 */
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { useChatStore } from '@/stores/chat'
import { listDocuments, type DocumentItem } from '@/api/documents'
import type { Citation } from '@/api/chat'
import DocPreview from '@/components/DocPreview.vue'

const router = useRouter()
const chat = useChatStore()

// ---------- 左栏：文档 ----------
const docs = ref<DocumentItem[]>([])
const loadingDocs = ref(false)
const keyword = ref('')
const filterOpen = ref(false)
const filterInput = ref<HTMLInputElement | null>(null)

// ---------- 中栏：对话 ----------
const input = ref('')
const bodyRef = ref<HTMLElement | null>(null)

// ---------- 右栏：预览 ----------
// 只保留「打开哪篇、跳到哪一段」这点状态：PDF 的页和检索分块不是一回事，
// 翻页/缩放/搜索必须跟着具体渲染方式走，所以都下沉到 DocPreview 里。
const previewOpen = ref(false)
const previewDoc = ref<DocumentItem | null>(null)
const previewChunk = ref<number | undefined>(undefined)
const previewSnippet = ref<string | undefined>(undefined)
/** 引用命中切片起点所在页（1-based，只有 PDF 有），预览直接跳这一页 */
const previewPage = ref<number | null>(null)

const filteredDocs = computed(() => {
  const key = keyword.value.trim().toLowerCase()
  if (!key) return docs.value
  return docs.value.filter(
    (doc) =>
      doc.filename.toLowerCase().includes(key) ||
      doc.kb_name.toLowerCase().includes(key),
  )
})

const totalChunks = computed(() =>
  docs.value.reduce((sum, doc) => sum + doc.chunk_count, 0),
)

/** 全选只作用于当前筛选结果：搜了「pdf」时全选不该把别的文档也勾上 */
const allSelected = computed(
  () =>
    filteredDocs.value.length > 0 &&
    filteredDocs.value.every((doc) => chat.selectedDocIds.includes(doc.id)),
)
const someSelected = computed(
  () => filteredDocs.value.some((doc) => chat.selectedDocIds.includes(doc.id)) && !allSelected.value,
)

// ---------- 文档列表 ----------

async function loadDocs() {
  loadingDocs.value = true
  try {
    docs.value = await listDocuments()
    // 文档可能在别的页面/标签页被删掉，勾选列表里却还留着它的 id。
    // 不清掉的话，下次提问会带着不存在的 id 发请求，后端按越权直接 404，
    // 而左栏已经没有这一项，用户连取消都点不到。
    const alive = new Set(docs.value.map((doc) => doc.id))
    chat.selectedDocIds = chat.selectedDocIds.filter((id) => alive.has(id))
  } catch {
    // 请求层已统一弹窗，这里只保证列表是空数组而不是 undefined
    docs.value = []
  } finally {
    loadingDocs.value = false
  }
}

function toggleDoc(id: number) {
  const index = chat.selectedDocIds.indexOf(id)
  if (index >= 0) chat.selectedDocIds.splice(index, 1)
  else chat.selectedDocIds.push(id)
}

function toggleAll() {
  const ids = filteredDocs.value.map((doc) => doc.id)
  if (allSelected.value) {
    // 只取消当前筛选结果里的，避免把没显示的勾选也一起清掉
    chat.selectedDocIds = chat.selectedDocIds.filter((id) => !ids.includes(id))
    return
  }
  for (const id of ids) {
    if (!chat.selectedDocIds.includes(id)) chat.selectedDocIds.push(id)
  }
}

function openFilter() {
  filterOpen.value = true
  nextTick(() => filterInput.value?.focus())
}

/** 文件类型角标：列表里一眼区分 pdf / docx / md */
function extLabel(filename: string): string {
  const parts = filename.split('.')
  const ext = parts.length > 1 ? (parts[parts.length - 1] ?? '') : ''
  return ext ? ext.toUpperCase().slice(0, 4) : 'DOC'
}

function extClass(filename: string): string {
  const ext = extLabel(filename).toLowerCase()
  if (ext === 'pdf') return 'pdf'
  if (ext === 'docx' || ext === 'doc') return 'doc'
  if (ext === 'md') return 'md'
  return 'txt'
}

// ---------- 预览 ----------

/**
 * 打开文档预览。
 * @param chunkIndex 命中的分块序号（文本预览直接翻到这段）
 * @param snippet 命中片段原文（PDF 在本页内高亮，DOCX 在 DOM 里找位置）
 * @param pageNo 切片起点页号（PDF 直接跳这页，后端分块时已记录）
 */
function openDoc(
  doc: DocumentItem,
  chunkIndex?: number,
  snippet?: string,
  pageNo?: number | null,
) {
  previewOpen.value = true
  previewDoc.value = doc
  previewChunk.value = chunkIndex
  previewSnippet.value = snippet
  previewPage.value = pageNo ?? null
}

function closePreview() {
  previewOpen.value = false
  previewDoc.value = null
  previewChunk.value = undefined
  previewSnippet.value = undefined
  previewPage.value = null
}

/** 引用标签：PDF 有页码就标页，其它格式退回片段序号 */
function citeLabel(citation: Citation): string {
  if (citation.page_no != null) return `第 ${citation.page_no} 页`
  return `第 ${citation.chunk_index + 1} 段`
}

/** 点引用：打开对应文档，跳到命中的位置 */
function openCitation(citation: Citation) {
  const doc = docs.value.find((item) => item.id === citation.doc_id)
  if (!doc) {
    ElMessage.warning('引用的文档已被删除')
    return
  }
  openDoc(doc, citation.chunk_index, citation.snippet, citation.page_no)
}

// ---------- 对话 ----------

async function send() {
  const text = input.value.trim()
  if (!text || chat.isGenerating) return
  input.value = ''
  const ok = await chat.send(text)
  // 发送失败时刷新一次文档列表：最常见的原因是勾选的来源文档已被删除，
  // 刷新会把失效的勾选清掉，用户再发一次就正常了
  if (!ok) await loadDocs()
  scrollToBottom()
}

function scrollToBottom() {
  nextTick(() => {
    if (bodyRef.value) bodyRef.value.scrollTop = bodyRef.value.scrollHeight
  })
}

async function newChat() {
  if (chat.isGenerating) return
  try {
    await chat.newSession(null)
  } catch {
    // 请求层已统一弹窗
  }
}

function onSessionChange(sessionId: number | null) {
  if (sessionId == null) return
  chat.selectSession(sessionId).then(scrollToBottom)
}

/** 来源摘要：未勾选时是「全部来源」，勾了就显示篇数 */
const sourceLabel = computed(() =>
  chat.selectedDocIds.length
    ? `已选 ${chat.selectedDocIds.length} 篇`
    : '全部来源',
)

const sessionLabel = computed(() => {
  const session = chat.sessions.find((item) => item.id === chat.currentSessionId)
  if (!session) return '新对话'
  return session.title || `会话 #${session.id}`
})

// 流式增量时持续贴底
watch(
  () => chat.messages.map((msg) => msg.content).join(''),
  scrollToBottom,
)

onMounted(async () => {
  await Promise.all([loadDocs(), chat.loadSessions()])
})
</script>

<template>
  <div class="workspace">
    <!-- ---------- 左栏：来源文档 ---------- -->
    <aside class="rail">
      <div class="rail-head">
        <span class="rail-title">知识库</span>
        <div class="rail-actions">
          <button class="icon" type="button" title="筛选文档" @click="openFilter">
            <svg viewBox="0 0 24 24" width="16" height="16" aria-hidden="true">
              <circle cx="11" cy="11" r="6.5" fill="none" stroke="currentColor" stroke-width="1.7" />
              <path d="M16 16l4 4" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" />
            </svg>
          </button>
          <button class="icon" type="button" title="管理知识库" @click="router.push('/kb')">
            <svg viewBox="0 0 24 24" width="16" height="16" aria-hidden="true">
              <rect x="4" y="4" width="16" height="16" rx="3" fill="none" stroke="currentColor" stroke-width="1.7" />
              <path d="M12 8.5v7M8.5 12h7" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" />
            </svg>
          </button>
        </div>
      </div>

      <div v-if="filterOpen" class="rail-search">
        <input ref="filterInput" v-model="keyword" type="search" placeholder="筛选文档名或知识库" />
      </div>

      <div class="rail-select">
        <el-checkbox
          :model-value="allSelected"
          :indeterminate="someSelected"
          @change="toggleAll"
        >
          全选
        </el-checkbox>
        <span class="rail-count">已选 {{ chat.selectedDocIds.length }} / {{ docs.length }}</span>
      </div>

      <div v-loading="loadingDocs" class="doc-list">
        <div
          v-for="doc in filteredDocs"
          :key="doc.id"
          class="doc-row"
          :class="{ active: previewDoc?.id === doc.id }"
          @click="openDoc(doc)"
        >
          <el-checkbox
            :model-value="chat.selectedDocIds.includes(doc.id)"
            class="doc-check"
            @click.stop
            @change="toggleDoc(doc.id)"
          />
          <span class="doc-ext" :class="extClass(doc.filename)">{{ extLabel(doc.filename) }}</span>
          <span class="doc-name" :title="`${doc.filename} · ${doc.kb_name}`">
            {{ doc.filename }}
          </span>
          <span
            v-if="doc.status !== 'completed'"
            class="doc-status"
            :class="doc.status"
            :title="doc.status === 'processing' ? '解析中' : '解析失败'"
          />
        </div>

        <div v-if="!filteredDocs.length && !loadingDocs" class="rail-empty">
          {{ keyword ? '没有匹配的文档' : '知识库里还没有文档' }}
        </div>
      </div>

      <div class="rail-foot">
        <div class="usage-title">用量</div>
        <div class="usage-row">
          <span>文档</span>
          <b>{{ docs.length }}</b>
        </div>
        <div class="usage-row">
          <span>分块</span>
          <b>{{ totalChunks }}</b>
        </div>
        <div class="usage-row">
          <span>来源</span>
          <b>{{ chat.selectedDocIds.length || '全部' }}</b>
        </div>
        <button class="settings" type="button" @click="router.push('/kb')">
          <svg viewBox="0 0 24 24" width="15" height="15" aria-hidden="true">
            <circle cx="12" cy="12" r="3" fill="none" stroke="currentColor" stroke-width="1.6" />
            <path
              d="M12 4.5v2M12 17.5v2M4.5 12h2M17.5 12h2M6.7 6.7l1.4 1.4M15.9 15.9l1.4 1.4M17.3 6.7l-1.4 1.4M8.1 15.9l-1.4 1.4"
              fill="none"
              stroke="currentColor"
              stroke-width="1.6"
              stroke-linecap="round"
            />
          </svg>
          设置
        </button>
      </div>
    </aside>

    <!-- ---------- 中栏：对话 ---------- -->
    <section class="chat-col">
      <header class="chat-head">
        <div class="chat-title">
          <span>{{ sessionLabel }}</span>
          <span class="chat-src">{{ sourceLabel }}</span>
        </div>
        <div class="chat-tools">
          <el-select
            :model-value="chat.currentSessionId"
            placeholder="历史会话"
            size="small"
            filterable
            clearable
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
          <button class="icon" type="button" title="新对话" @click="newChat">
            <svg viewBox="0 0 24 24" width="17" height="17" aria-hidden="true">
              <path d="M12 5v14M5 12h14" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" />
            </svg>
          </button>
        </div>
      </header>

      <div ref="bodyRef" class="chat-body">
        <div v-if="!chat.messages.length" class="greet">
          <h2>你好！有什么可以帮你？</h2>
          <p>从左侧勾选来源文档，或直接提问——未勾选时检索全部知识库。</p>
        </div>

        <div
          v-for="msg in chat.messages"
          :key="msg.id"
          class="msg"
          :class="msg.role"
        >
          <div class="bubble">
            {{ msg.content }}<span v-if="msg.streaming" class="cursor">▋</span>
          </div>

          <div v-if="msg.citations?.length" class="cites">
            <button
              v-for="c in msg.citations"
              :key="c.chunk_id"
              class="cite"
              type="button"
              :title="`${c.kb_name ?? ''} / ${c.filename} · ${citeLabel(c)}`"
              @click="openCitation(c)"
            >
              <span class="cite-no">[{{ c.index }}]</span>
              <span class="cite-name">{{ c.filename }}</span>
              <span class="cite-page">{{ citeLabel(c) }}</span>
            </button>
          </div>
        </div>
      </div>

      <div class="composer">
        <div class="composer-box">
          <textarea
            v-model="input"
            class="composer-input"
            rows="2"
            placeholder="输入你的问题…"
            :disabled="chat.isGenerating"
            @keydown.enter.exact.prevent="send"
          />
          <div class="composer-bar">
            <span class="source-chip" :class="{ on: chat.selectedDocIds.length > 0 }">
              {{ sourceLabel }}
            </span>
            <div class="composer-actions">
              <span class="hint">Enter 发送</span>
              <button
                v-if="chat.isGenerating"
                class="send stop"
                type="button"
                title="停止生成"
                @click="chat.stop()"
              >
                <span class="stop-square" />
              </button>
              <button
                v-else
                class="send"
                type="button"
                title="发送"
                :disabled="!input.trim()"
                @click="send"
              >
                <svg viewBox="0 0 24 24" width="17" height="17" aria-hidden="true">
                  <path d="M12 19V5M6.5 10.5L12 5l5.5 5.5" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" />
                </svg>
              </button>
            </div>
          </div>
        </div>
      </div>
    </section>

    <!-- ---------- 右栏：预览 ---------- -->
    <aside v-if="previewOpen && previewDoc" class="preview-col">
      <DocPreview
        :doc="previewDoc"
        :initial-chunk="previewChunk"
        :initial-snippet="previewSnippet"
        :initial-page="previewPage"
        @close="closePreview"
      />
    </aside>
  </div>
</template>

<style scoped>
.workspace {
  display: flex;
  height: calc(100vh - var(--shell-offset, 124px));
  background: #fff;
  border-top: 1px solid var(--line, #e6eaf2);
  overflow: hidden;
}

/* ---------- 通用小图标按钮 ---------- */
.icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 30px;
  height: 30px;
  border: 0;
  border-radius: 7px;
  background: transparent;
  color: #6b7791;
  cursor: pointer;
  transition: background-color 0.15s, color 0.15s;
}

.icon:hover {
  background: #eef2f9;
  color: #16326b;
}

.icon.on {
  background: #e8f0ff;
  color: #2f6fe4;
}

/* ---------- 左栏 ---------- */
.rail {
  flex: none;
  width: 262px;
  display: flex;
  flex-direction: column;
  min-height: 0;
  border-right: 1px solid var(--line, #e6eaf2);
  background: #fff;
}

.rail-head {
  flex: none;
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 16px 14px 10px;
}

.rail-title {
  font-size: 14px;
  font-weight: 600;
  color: var(--text-strong, #16326b);
}

.rail-actions {
  display: flex;
  gap: 2px;
}

.rail-search {
  flex: none;
  padding: 0 14px 10px;
}

.rail-search input {
  width: 100%;
  height: 30px;
  padding: 0 10px;
  border: 1px solid #dfe5f0;
  border-radius: 7px;
  font-size: 12px;
  color: var(--text-body, #4a5568);
  outline: none;
}

.rail-search input:focus {
  border-color: #9dbcf5;
  box-shadow: 0 0 0 3px rgba(47, 111, 228, 0.1);
}

.rail-select {
  flex: none;
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 4px 14px 10px;
  border-bottom: 1px solid #f0f3f8;
}

.rail-select :deep(.el-checkbox__label) {
  font-size: 12px;
  color: #6b7791;
}

.rail-count {
  font-size: 12px;
  color: var(--text-muted, #8a94a6);
}

.doc-list {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  padding: 6px 8px 10px;
}

.doc-list::-webkit-scrollbar {
  width: 6px;
}

.doc-list::-webkit-scrollbar-thumb {
  background: #dde3ee;
  border-radius: 3px;
}

.doc-row {
  display: flex;
  align-items: center;
  gap: 7px;
  padding: 7px 8px;
  border-radius: 8px;
  cursor: pointer;
  transition: background-color 0.12s;
}

.doc-row:hover {
  background: #f5f8fd;
}

.doc-row.active {
  background: #eaf1ff;
}

.doc-check {
  flex: none;
  height: auto;
}

.doc-check :deep(.el-checkbox__inner) {
  border-radius: 4px;
}

.doc-ext {
  flex: none;
  width: 26px;
  height: 26px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  border-radius: 6px;
  font-size: 9px;
  font-weight: 600;
  letter-spacing: 0.2px;
  color: #fff;
  background: #8a94a6;
}

.doc-ext.pdf {
  background: #e2564f;
}

.doc-ext.doc {
  background: #2f6fe4;
}

.doc-ext.md {
  background: #4b5563;
}

.doc-ext.txt {
  background: #6b7791;
}

.doc-name {
  flex: 1;
  min-width: 0;
  font-size: 12.5px;
  color: #33405c;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.doc-status {
  flex: none;
  width: 6px;
  height: 6px;
  border-radius: 50%;
}

.doc-status.processing {
  background: #e6a23c;
}

.doc-status.failed {
  background: #e2564f;
}

.rail-empty {
  padding: 24px 10px;
  text-align: center;
  font-size: 12px;
  color: var(--text-muted, #8a94a6);
}

.rail-foot {
  flex: none;
  padding: 12px 14px 14px;
  border-top: 1px solid #f0f3f8;
}

.usage-title {
  font-size: 11px;
  color: var(--text-muted, #8a94a6);
  margin-bottom: 6px;
}

.usage-row {
  display: flex;
  justify-content: space-between;
  font-size: 12px;
  color: #6b7791;
  line-height: 1.9;
}

.usage-row b {
  font-weight: 500;
  color: #33405c;
}

.settings {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  margin-top: 8px;
  padding: 0;
  border: 0;
  background: transparent;
  font-size: 12px;
  color: #6b7791;
  cursor: pointer;
}

.settings:hover {
  color: #2f6fe4;
}

/* ---------- 中栏 ---------- */
.chat-col {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  min-height: 0;
  background: #fff;
}

.chat-head {
  flex: none;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 12px 18px;
  border-bottom: 1px solid #f0f3f8;
}

.chat-title {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
  font-size: 13px;
  color: #33405c;
}

.chat-title > span:first-child {
  max-width: 220px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.chat-src {
  flex: none;
  padding: 1px 8px;
  border-radius: 999px;
  font-size: 11px;
  color: #2f6fe4;
  background: #ecf3ff;
}

.chat-tools {
  flex: none;
  display: flex;
  align-items: center;
  gap: 6px;
}

.session-select {
  width: 150px;
}

.chat-body {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  padding: 22px 22px 8px;
  background: #fbfcfe;
}

.chat-body::-webkit-scrollbar {
  width: 8px;
}

.chat-body::-webkit-scrollbar-thumb {
  background: #dde3ee;
  border-radius: 4px;
}

.greet {
  height: 100%;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  text-align: center;
  padding-bottom: 40px;
}

.greet h2 {
  margin: 0 0 8px;
  font-size: 20px;
  font-weight: 500;
  color: #1b2b4b;
}

.greet p {
  margin: 0;
  font-size: 12.5px;
  color: var(--text-muted, #8a94a6);
}

.msg {
  display: flex;
  flex-direction: column;
  margin-bottom: 20px;
}

.msg.user {
  align-items: flex-end;
}

.msg.assistant {
  align-items: flex-start;
}

.bubble {
  max-width: 86%;
  font-size: 14px;
  line-height: 1.8;
  white-space: pre-wrap;
  word-break: break-word;
}

.msg.assistant .bubble {
  color: #2b3852;
}

.msg.user .bubble {
  padding: 9px 14px;
  border-radius: 12px;
  border-top-right-radius: 4px;
  background: #2f6fe4;
  color: #fff;
}

.cursor {
  color: #2f6fe4;
  animation: blink 1s step-end infinite;
}

.cites {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-top: 8px;
  max-width: 86%;
}

.cite {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 4px 9px;
  border: 1px solid #e2e8f4;
  border-radius: 999px;
  background: #fff;
  font-size: 11.5px;
  color: #4a5568;
  cursor: pointer;
  transition: border-color 0.15s, background-color 0.15s;
}

.cite:hover {
  border-color: #9dbcf5;
  background: #f4f8ff;
}

.cite-no {
  color: #2f6fe4;
  font-weight: 500;
}

.cite-name {
  max-width: 160px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.cite-page {
  color: #9aa4b6;
}

.composer {
  flex: none;
  padding: 10px 18px 16px;
  background: #fbfcfe;
}

.composer-box {
  padding: 10px 12px;
  border: 1px solid #dfe5f0;
  border-radius: 14px;
  background: #fff;
  transition: border-color 0.15s, box-shadow 0.15s;
}

.composer-box:focus-within {
  border-color: #9dbcf5;
  box-shadow: 0 0 0 3px rgba(47, 111, 228, 0.1);
}

.composer-input {
  width: 100%;
  border: 0;
  outline: none;
  resize: none;
  background: transparent;
  font-family: inherit;
  font-size: 14px;
  line-height: 1.6;
  color: #2b3852;
}

.composer-input::placeholder {
  color: #a3adbf;
}

.composer-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  margin-top: 6px;
}

.source-chip {
  padding: 2px 9px;
  border: 1px solid #e2e8f4;
  border-radius: 999px;
  font-size: 11.5px;
  color: #6b7791;
}

.source-chip.on {
  border-color: #c3d7fb;
  background: #ecf3ff;
  color: #2f6fe4;
}

.composer-actions {
  display: flex;
  align-items: center;
  gap: 10px;
}

.hint {
  font-size: 11px;
  color: #a3adbf;
}

.send {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 32px;
  height: 32px;
  border: 0;
  border-radius: 50%;
  background: #2f6fe4;
  color: #fff;
  cursor: pointer;
  transition: background-color 0.15s, opacity 0.15s;
}

.send:hover:not(:disabled) {
  background: #2558bd;
}

.send:disabled {
  background: #c9d6ec;
  cursor: not-allowed;
}

.send.stop {
  background: #e2564f;
}

.stop-square {
  width: 10px;
  height: 10px;
  border-radius: 2px;
  background: #fff;
}

/* ---------- 右栏 ---------- */
.preview-col {
  flex: 0 0 clamp(380px, 42%, 620px);
  display: flex;
  flex-direction: column;
  min-height: 0;
  border-left: 1px solid var(--line, #e6eaf2);
  background: #fff;
}

@keyframes blink {
  50% {
    opacity: 0;
  }
}

/* 窄屏：先收左栏，再把预览变成覆盖层，保证对话区不被挤没 */
@media (max-width: 1180px) {
  .rail {
    width: 220px;
  }

  .preview-col {
    flex-basis: 44%;
  }
}

@media (max-width: 1024px) {
  .rail {
    display: none;
  }
}

@media (max-width: 820px) {
  .preview-col {
    position: absolute;
    inset: 0;
    z-index: 5;
    flex-basis: auto;
    width: 100%;
  }

  .workspace {
    position: relative;
  }
}
</style>
