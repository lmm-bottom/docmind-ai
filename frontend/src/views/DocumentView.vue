<script setup lang="ts">
import { ref, onMounted, onUnmounted, computed } from 'vue'
import { useRoute } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { uploadDocument, deleteDocument, type DocumentInfo } from '@/api/knowledgeBase'
import { getKnowledgeBase, type KnowledgeBase } from '@/api/knowledgeBase'
import { subscribeDocEvents, type DocumentEvent } from '@/api/docEvents'

const route = useRoute()
const kbId = computed(() => Number(route.params.id))
const kb = ref<KnowledgeBase | null>(null)
const docs = ref<DocumentInfo[]>([])
const loading = ref(false)

// 上传相关
const uploading = ref(false)
const uploadRef = ref()

/** 本轮并发上传的数量：全部结束后才统一刷新一次知识库详情 */
let pendingUploads = 0
/** 本轮成功上传的数量：全失败就不刷新，省掉一次无意义的请求 */
let succeededUploads = 0

/** SSE 订阅句柄 */
let subscription: { close: () => void } | null = null
/** SSE 不可用时的降级轮询定时器 */
let fallbackTimer: number | null = null
/** 降级轮询间隔：SSE 已断开，只做兜底，不需要高频 */
const FALLBACK_INTERVAL = 5000

/**
 * 一次请求同时获取知识库信息和文档列表。
 * @param showLoading 是否展示表格 loading（仅首次进入时用）
 * @param silent 静默模式：出错不弹窗，用于后台刷新
 */
async function loadDetail(showLoading = false, silent = false) {
  if (showLoading) loading.value = true
  try {
    const detail = await getKnowledgeBase(kbId.value, silent)
    kb.value = detail
    docs.value = detail.documents
  } catch {
    // 非静默时请求层已统一弹窗，这里只做状态恢复
    if (showLoading) {
      kb.value = null
      docs.value = []
    }
  } finally {
    if (showLoading) loading.value = false
  }
}

/** 把 SSE 事件应用到本地列表，避免重新拉整个列表 */
function applyEvent(event: DocumentEvent) {
  if (event.event === 'document.deleted') {
    docs.value = docs.value.filter((item) => item.id !== event.doc_id)
    return
  }

  const patch: DocumentInfo = {
    id: event.doc_id,
    kb_id: event.kb_id,
    filename: event.filename ?? '',
    status: event.status ?? 'processing',
    error_msg: event.error_msg ?? null,
    chunk_count: event.chunk_count ?? 0,
    created_at: event.created_at ?? '',
  }

  const index = docs.value.findIndex((item) => item.id === event.doc_id)
  if (index === -1) {
    // 新文档：插到最前，与后端按 id 倒序保持一致
    docs.value.unshift(patch)
  } else {
    docs.value[index] = patch
  }
}

/**
 * SSE 连接异常：降级为低频轮询兜底。
 *
 * 注意：这里不能 close 掉 EventSource —— 浏览器自带断线自动重连，
 * 一旦主动 close，onOpen 永远不会再触发，页面就永久退化成"只拉一次"。
 * 因此只启动轮询，连接恢复后由 onOpen 停掉。
 */
function startFallbackPolling() {
  if (fallbackTimer != null) return

  fallbackTimer = window.setInterval(async () => {
    await loadDetail(false, true)
    // 不再因为"当前没有处理中的文档"就停轮询：
    // SSE 断开期间新上传的文档同样需要状态更新，只能等连接恢复后再停。
  }, FALLBACK_INTERVAL)
}

function stopFallbackPolling() {
  if (fallbackTimer != null) {
    window.clearInterval(fallbackTimer)
    fallbackTimer = null
  }
}

/** 建立 SSE 订阅；连接正常时停掉降级轮询 */
function connectEvents() {
  subscription?.close()
  subscription = subscribeDocEvents(kbId.value, {
    onEvent: applyEvent,
    onOpen: () => stopFallbackPolling(),
    onError: () => startFallbackPolling(),
  })
}

/** 自定义上传：直接用封装的 API，便于错误处理 */
async function handleUpload(options: { file: File }) {
  // 从空闲进入新一轮上传时重置计数，避免上一轮的成功数污染本轮判断
  if (pendingUploads === 0) succeededUploads = 0

  pendingUploads += 1
  uploading.value = true
  try {
    const uploaded = await uploadDocument(kbId.value, options.file)
    succeededUploads += 1
    ElMessage.success('上传成功，正在后台解析')
    // 正常情况由 SSE 的 created 事件插入；SSE 断开（降级轮询中）时先占位，避免界面无反馈
    if (fallbackTimer != null) {
      docs.value.unshift(uploaded)
    }
  } catch {
    // 请求层已统一弹窗
  } finally {
    pendingUploads -= 1
    uploading.value = pendingUploads > 0
    // 本轮所有上传都结束，且至少成功一个，才刷新知识库详情。
    // 全失败时列表没有任何变化，再拉一次纯属浪费。
    if (pendingUploads === 0 && succeededUploads > 0) {
      await loadDetail(false, true)
    }
  }
}

function uploadError(err: Error) {
  ElMessage.error(`上传失败: ${err.message}`)
}

function statusType(status: string): 'success' | 'warning' | 'danger' {
  if (status === 'completed') return 'success'
  if (status === 'processing') return 'warning'
  return 'danger'
}

function statusText(status: string): string {
  if (status === 'completed') return '已完成'
  if (status === 'processing') return '处理中'
  return '失败'
}

async function remove(doc: DocumentInfo) {
  try {
    await ElMessageBox.confirm(`确定删除文档「${doc.filename}」吗？`, '确认删除', {
      type: 'warning',
    })
  } catch {
    // 用户点取消：不做任何事
    return
  }

  try {
    await deleteDocument(doc.id)
    ElMessage.success('已删除')
    // 本地先行移除；SSE 的 deleted 事件到达时已不存在，天然幂等
    docs.value = docs.value.filter((item) => item.id !== doc.id)
  } catch {
    // 删除失败：请求层已统一弹窗，列表保持原样
  }
}

onMounted(async () => {
  await loadDetail(true)
  connectEvents()
})

onUnmounted(() => {
  subscription?.close()
  subscription = null
  stopFallbackPolling()
})
</script>

<template>
  <div class="doc-page">
    <el-card>
      <template #header>
        <div class="card-header">
          <div>
            <span class="title">文档管理</span>
            <span class="subtitle" v-if="kb">· {{ kb.name }}</span>
          </div>
          <el-button size="small" @click="$router.back()">返回</el-button>
        </div>
      </template>

      <div class="upload-area">
        <el-upload
          ref="uploadRef"
          :auto-upload="true"
          :show-file-list="false"
          :multiple="true"
          accept=".txt,.md,.pdf,.docx"
          :http-request="handleUpload"
          :on-error="uploadError"
          :disabled="uploading"
        >
          <el-button type="primary" :loading="uploading">
            {{ uploading ? '上传中...' : '选择文件上传' }}
          </el-button>
          <template #tip>
            <div class="el-upload__tip">
              支持 .txt / .md / .pdf / .docx（Word），单文件不超过 10MB；上传后自动解析分块
            </div>
          </template>
        </el-upload>
      </div>

      <el-table :data="docs" v-loading="loading" border style="width: 100%">
        <el-table-column prop="id" label="ID" width="70" />
        <el-table-column prop="filename" label="文件名" min-width="180" />
        <el-table-column label="状态" width="110">
          <template #default="{ row }">
            <el-tag :type="statusType(row.status)" size="small">
              {{ statusText(row.status) }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="chunk_count" label="切片数" width="90" />
        <el-table-column label="失败原因" min-width="220">
          <template #default="{ row }">
            <span :class="row.error_msg ? 'error-text' : 'muted'">
              {{ row.error_msg || '—' }}
            </span>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="90" fixed="right">
          <template #default="{ row }">
            <el-button link type="danger" size="small" @click="remove(row)">删除</el-button>
          </template>
        </el-table-column>
        <template #empty>
          <el-empty description="还没有文档，上传一个试试" />
        </template>
      </el-table>
    </el-card>
  </div>
</template>

<style scoped>
.doc-page {
  padding: 24px;
  background: var(--page-bg, #eef1f7);
  min-height: calc(100vh - var(--shell-offset, 124px));
  box-sizing: border-box;
}

.card-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
}

.title {
  font-weight: 500;
}

.subtitle {
  color: #606266;
  font-size: 14px;
}

.upload-area {
  margin-bottom: 16px;
}

.error-text {
  color: #f56c6c;
}

.muted {
  color: #909399;
}
</style>
