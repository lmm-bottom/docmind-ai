<script setup lang="ts">
import { ref, onMounted, onUnmounted, computed } from 'vue'
import { useRoute } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  listDocuments,
  uploadDocument,
  deleteDocument,
  type DocumentInfo,
} from '@/api/knowledgeBase'
import { getKnowledgeBase, type KnowledgeBase } from '@/api/knowledgeBase'

const route = useRoute()
const kbId = computed(() => Number(route.params.id))
const kb = ref<KnowledgeBase | null>(null)
const docs = ref<DocumentInfo[]>([])
const loading = ref(false)

// 上传相关
const uploading = ref(false)
const uploadRef = ref()

let pollTimer: number | null = null

async function loadKb() {
  try {
    kb.value = await getKnowledgeBase(kbId.value)
  } catch {
    kb.value = null
  }
}

async function loadDocs() {
  loading.value = true
  try {
    docs.value = await listDocuments(kbId.value)
  } catch (err) {
    ElMessage.error(`加载文档失败: ${(err as Error).message}`)
  } finally {
    loading.value = false
  }
}

/** 自定义上传：直接用封装的 API，便于错误处理 */
async function handleUpload(options: { file: File }) {
  uploading.value = true
  try {
    await uploadDocument(kbId.value, options.file)
    ElMessage.success('上传成功，正在后台解析')
    await loadDocs()
    ensurePolling()
  } catch (err) {
    ElMessage.error(`上传失败: ${(err as Error).message}`)
  } finally {
    uploading.value = false
  }
}

function uploadError(err: Error) {
  ElMessage.error(`上传失败: ${err.message}`)
}

/** 只要列表里还有 processing 的文档，就定时轮询状态 */
function ensurePolling() {
  const hasProcessing = docs.value.some((d) => d.status === 'processing')
  if (hasProcessing && pollTimer == null) {
    pollTimer = window.setInterval(pollOnce, 1500)
  } else if (!hasProcessing && pollTimer != null) {
    window.clearInterval(pollTimer)
    pollTimer = null
  }
}

async function pollOnce() {
  try {
    docs.value = await listDocuments(kbId.value)
    ensurePolling()
  } catch {
    // 轮询失败不打断用户，下次继续
  }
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
    await deleteDocument(doc.id)
    ElMessage.success('已删除')
    await loadDocs()
  } catch (err) {
    if ((err as Error).message !== 'cancel') {
      ElMessage.error(`删除失败: ${(err as Error).message}`)
    }
  }
}

onMounted(async () => {
  await Promise.all([loadKb(), loadDocs()])
  ensurePolling()
})

onUnmounted(() => {
  if (pollTimer != null) window.clearInterval(pollTimer)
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
  background: #f5f7fa;
  min-height: calc(100vh - 60px);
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
