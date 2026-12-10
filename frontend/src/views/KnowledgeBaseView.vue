<script setup lang="ts">
import { ref, computed, onMounted, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  listKnowledgeBases,
  createKnowledgeBase,
  updateKnowledgeBase,
  deleteKnowledgeBase,
  type KnowledgeBase,
} from '@/api/knowledgeBase'
import { searchAll, type DocumentHit } from '@/api/search'

const router = useRouter()
const route = useRoute()
const list = ref<KnowledgeBase[]>([])
const loading = ref(false)

/** 顶部搜索框会带 ?q= 过来，这里按名称/描述做前端过滤 */
const keyword = computed(() => String(route.query.q ?? '').trim())

const filtered = computed(() => {
  const q = keyword.value.toLowerCase()
  if (!q) return list.value
  return list.value.filter(
    (kb) =>
      kb.name.toLowerCase().includes(q) ||
      (kb.description ?? '').toLowerCase().includes(q),
  )
})

// ---------- 文档搜索结果 ----------
// 知识库列表接口不带文档，文档名匹配必须走后端搜索接口，
// 否则「搜文档名」永远是空结果（这就是之前的 bug）。
const docHits = ref<DocumentHit[]>([])
const docLoading = ref(false)

async function loadDocHits(q: string) {
  if (!q) {
    docHits.value = []
    return
  }
  docLoading.value = true
  try {
    const result = await searchAll(q, 50)
    docHits.value = result.documents
  } catch {
    // 请求层已统一弹窗，这里只清空结果
    docHits.value = []
  } finally {
    docLoading.value = false
  }
}

// 顶栏再次搜索时只有 query 变，组件被复用、onMounted 不会再触发，
// 所以必须监听 keyword（immediate 兼顾首次带 ?q= 进入页面）
watch(keyword, (q) => void loadDocHits(q), { immediate: true })

const STATUS_TEXT: Record<string, string> = {
  processing: '解析中',
  completed: '已完成',
  failed: '失败',
}

function statusText(status: string): string {
  return STATUS_TEXT[status] ?? status
}

function statusTagType(status: string): 'success' | 'warning' | 'danger' {
  if (status === 'completed') return 'success'
  if (status === 'processing') return 'warning'
  return 'danger'
}

/** 知识库表格为空时的提示，区分「没数据」和「搜索没命中」 */
const emptyText = computed(() => {
  if (!keyword.value) return '还没有知识库，点右上角新建一个'
  if (docHits.value.length) {
    return `知识库名称/描述里没有「${keyword.value}」，可看下方文档结果`
  }
  return `没有匹配「${keyword.value}」的知识库或文档`
})

// 新建/编辑弹窗状态
const dialogVisible = ref(false)
const dialogMode = ref<'create' | 'edit'>('create')
const editingId = ref<number | null>(null)
const form = ref({ name: '', description: '', is_public: false })

async function load() {
  loading.value = true
  try {
    list.value = await listKnowledgeBases()
  } catch {
    // 请求层已统一弹窗，这里只恢复 loading
  } finally {
    loading.value = false
  }
}

function openCreate() {
  dialogMode.value = 'create'
  editingId.value = null
  form.value = { name: '', description: '', is_public: false }
  dialogVisible.value = true
}

function openEdit(kb: KnowledgeBase) {
  dialogMode.value = 'edit'
  editingId.value = kb.id
  form.value = {
    name: kb.name,
    description: kb.description ?? '',
    is_public: kb.is_public,
  }
  dialogVisible.value = true
}

async function submit() {
  const name = form.value.name.trim()
  if (!name) {
    ElMessage.warning('名称不能为空')
    return
  }
  try {
    if (dialogMode.value === 'create') {
      await createKnowledgeBase({
        name,
        description: form.value.description.trim() || undefined,
        is_public: form.value.is_public,
      })
      ElMessage.success('创建成功')
    } else if (editingId.value != null) {
      await updateKnowledgeBase(editingId.value, {
        name,
        description: form.value.description.trim(),
        is_public: form.value.is_public,
      })
      ElMessage.success('更新成功')
    }
    dialogVisible.value = false
    await load()
  } catch {
    // 请求层已统一弹窗，弹窗保持打开方便用户重试
  }
}

async function remove(kb: KnowledgeBase) {
  try {
    await ElMessageBox.confirm(
      `确定删除「${kb.name}」吗？其下所有文档和切片也会被删除，且不可恢复。`,
      '确认删除',
      { type: 'warning' },
    )
    await deleteKnowledgeBase(kb.id)
    ElMessage.success('已删除')
    await load()
  } catch {
    // 点取消或请求失败：取消无提示，失败已由请求层统一弹窗
  }
}

function openDocuments(kb: KnowledgeBase) {
  router.push(`/kb/${kb.id}`)
}

onMounted(load)
</script>

<template>
  <div class="kb-page">
    <el-card>
      <template #header>
        <div class="card-header">
          <div class="header-left">
            <span>知识库管理</span>
            <el-tag v-if="keyword" size="small" closable @close="router.push('/kb')">
              搜索：{{ keyword }}
            </el-tag>
          </div>
          <el-button type="primary" size="small" @click="openCreate">新建知识库</el-button>
        </div>
      </template>

      <el-table :data="filtered" v-loading="loading" border style="width: 100%">
        <el-table-column prop="id" label="ID" width="70" />
        <el-table-column prop="name" label="名称" min-width="160" />
        <el-table-column prop="description" label="描述" min-width="200">
          <template #default="{ row }">
            <span class="muted">{{ row.description || '—' }}</span>
          </template>
        </el-table-column>
        <el-table-column label="可见性" width="100">
          <template #default="{ row }">
            <el-tag :type="row.is_public ? 'success' : 'info'" size="small">
              {{ row.is_public ? '公开' : '私有' }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="240" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" size="small" @click="openDocuments(row)">文档</el-button>
            <el-button link type="primary" size="small" @click="openEdit(row)">编辑</el-button>
            <el-button link type="danger" size="small" @click="remove(row)">删除</el-button>
          </template>
        </el-table-column>
        <template #empty>
          <el-empty :description="emptyText" />
        </template>
      </el-table>
    </el-card>

    <!-- 文档搜索结果：只有真的命中才显示，避免和知识库空状态重复报「没找到」 -->
    <el-card v-if="docHits.length" class="doc-results">
      <template #header>
        <div class="card-header">
          <div class="header-left">
            <span>匹配的文档</span>
            <el-tag v-if="docHits.length" size="small" type="success">
              {{ docHits.length }}
            </el-tag>
          </div>
        </div>
      </template>

      <el-table :data="docHits" v-loading="docLoading" border style="width: 100%">
        <el-table-column prop="filename" label="文件名" min-width="260" />
        <el-table-column prop="kb_name" label="所属知识库" min-width="160" />
        <el-table-column label="状态" width="100">
          <template #default="{ row }">
            <el-tag :type="statusTagType(row.status)" size="small">
              {{ statusText(row.status) }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="chunk_count" label="分块" width="80" />
        <el-table-column label="操作" width="100" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" size="small" @click="router.push(`/kb/${row.kb_id}`)">
              打开
            </el-button>
          </template>
        </el-table-column>
      </el-table>
    </el-card>

    <el-dialog
      v-model="dialogVisible"
      :title="dialogMode === 'create' ? '新建知识库' : '编辑知识库'"
      width="480px"
    >
      <el-form label-width="80px">
        <el-form-item label="名称" required>
          <el-input v-model="form.name" maxlength="255" placeholder="给知识库起个名字" />
        </el-form-item>
        <el-form-item label="描述">
          <el-input v-model="form.description" type="textarea" :rows="3" placeholder="可选" />
        </el-form-item>
        <el-form-item label="可见性">
          <el-switch
            v-model="form.is_public"
            active-text="公开"
            inactive-text="私有"
          />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dialogVisible = false">取消</el-button>
        <el-button type="primary" @click="submit">确定</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.kb-page {
  padding: 24px;
  background: var(--page-bg, #eef1f7);
  min-height: calc(100vh - var(--shell-offset, 124px));
  box-sizing: border-box;
}

.card-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  font-weight: 500;
}

.header-left {
  display: flex;
  align-items: center;
  gap: 10px;
}

.muted {
  color: #909399;
}

.doc-results {
  margin-top: 16px;
}
</style>
