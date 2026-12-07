<script setup lang="ts">
import { ref, onMounted } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  listKnowledgeBases,
  createKnowledgeBase,
  updateKnowledgeBase,
  deleteKnowledgeBase,
  type KnowledgeBase,
} from '@/api/knowledgeBase'

const router = useRouter()
const list = ref<KnowledgeBase[]>([])
const loading = ref(false)

// 新建/编辑弹窗状态
const dialogVisible = ref(false)
const dialogMode = ref<'create' | 'edit'>('create')
const editingId = ref<number | null>(null)
const form = ref({ name: '', description: '', is_public: false })

async function load() {
  loading.value = true
  try {
    list.value = await listKnowledgeBases()
  } catch (err) {
    ElMessage.error(`加载失败: ${(err as Error).message}`)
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
  } catch (err) {
    ElMessage.error(`操作失败: ${(err as Error).message}`)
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
  } catch (err) {
    // 用户点取消时 ElMessageBox 会 reject，不当成错误提示
    if ((err as string) !== 'cancel' && (err as Error).message !== 'cancel') {
      ElMessage.error(`删除失败: ${(err as Error).message}`)
    }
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
          <span>知识库管理</span>
          <el-button type="primary" size="small" @click="openCreate">新建知识库</el-button>
        </div>
      </template>

      <el-table :data="list" v-loading="loading" border style="width: 100%">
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
          <el-empty description="还没有知识库，点右上角新建一个" />
        </template>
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
  background: #f5f7fa;
  min-height: calc(100vh - 60px);
  box-sizing: border-box;
}

.card-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  font-weight: 500;
}

.muted {
  color: #909399;
}
</style>
