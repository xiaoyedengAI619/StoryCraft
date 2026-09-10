<template>
  <div class="sc-page">
    <div class="sc-page-header">
      <h1 class="sc-page-title">角色管理</h1>
      <div class="sc-page-actions">
        <el-button @click="$router.push(`/project/${projectId}/characters/status-board`)">
          <el-icon><List /></el-icon>
          状态总览
        </el-button>
        <el-button @click="$router.push(`/project/${projectId}/characters/graph`)">
          <el-icon><Connection /></el-icon>
          关系图谱
        </el-button>
        <el-button type="primary" @click="openCreateDialog">
          <el-icon><Plus /></el-icon>
          新增实体
        </el-button>
      </div>
    </div>

    <!-- 搜索栏 -->
    <div class="search-section">
      <el-input
        v-model="searchQuery"
        placeholder="搜索实体名称..."
        clearable
        :prefix-icon="Search"
        class="search-input"
        @input="onSearch"
      />
    </div>

    <!-- 类型筛选标签页 -->
    <div class="filter-tabs">
      <el-radio-group v-model="activeTypeFilter" @change="onFilterChange">
        <el-radio-button value="">全部</el-radio-button>
        <el-radio-button value="character">角色</el-radio-button>
        <el-radio-button value="location">地点</el-radio-button>
        <el-radio-button value="item">物品</el-radio-button>
        <el-radio-button value="faction">势力</el-radio-button>
      </el-radio-group>
    </div>

    <!-- 加载状态 -->
    <LoadingOverlay :visible="loading" text="加载实体列表中..." />

    <!-- 错误状态 -->
    <el-alert
      v-if="error && !loading"
      :title="error"
      type="error"
      show-icon
      :closable="false"
      class="error-alert"
    >
      <template #default>
        <el-button size="small" @click="loadEntities">重试</el-button>
      </template>
    </el-alert>

    <!-- 空状态 -->
    <EmptyState
      v-if="!loading && !error && entities.length === 0"
      :description="'暂无实体，点击右上角「新增实体」开始创建'"
    />

    <!-- 实体列表表格 -->
    <div v-if="entities.length > 0" class="table-section">
      <el-table
        :data="filteredEntities"
        stripe
        style="width: 100%"
        :row-class-name="tableRowClassName"
        @row-click="goToDetail"
      >
        <el-table-column prop="name" label="名称" min-width="160">
          <template #default="{ row }">
            <span class="entity-name">{{ row.name }}</span>
          </template>
        </el-table-column>
        <el-table-column prop="type" label="类型" width="100">
          <template #default="{ row }">
            <el-tag :type="getTypeTagType(row.type)" size="small">
              {{ getTypeText(row.type) }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="状态概要" min-width="200">
          <template #default="{ row }">
            <div class="status-tags">
              <StatusBadge
                v-for="status in (row.statuses || []).slice(0, 3)"
                :key="status.status_id"
                :status="status.value"
                :locked="status.locked"
                size="small"
              />
              <el-tag v-if="(row.statuses || []).length > 3" size="small" type="info">
                +{{ (row.statuses || []).length - 3 }}
              </el-tag>
              <span v-if="!(row.statuses || []).length" class="no-status">--</span>
            </div>
          </template>
        </el-table-column>
        <el-table-column prop="created_at" label="创建时间" width="180">
          <template #default="{ row }">
            {{ formatDate(row.created_at) }}
          </template>
        </el-table-column>
      </el-table>
    </div>

    <!-- 创建实体对话框 -->
    <el-dialog
      v-model="showCreateDialog"
      title="新增实体"
      width="520px"
      :close-on-click-modal="false"
    >
      <el-form
        ref="createFormRef"
        :model="createForm"
        :rules="createFormRules"
        label-position="top"
      >
        <el-form-item label="名称" prop="name">
          <el-input v-model="createForm.name" placeholder="请输入实体名称" />
        </el-form-item>
        <el-form-item label="类型" prop="type">
          <el-select v-model="createForm.type" placeholder="请选择实体类型" style="width: 100%">
            <el-option label="角色" value="character" />
            <el-option label="地点" value="location" />
            <el-option label="物品" value="item" />
            <el-option label="势力" value="faction" />
          </el-select>
        </el-form-item>
        <el-form-item label="描述" prop="description">
          <el-input
            v-model="createForm.description"
            type="textarea"
            :rows="3"
            placeholder="请输入实体描述"
          />
        </el-form-item>
        <el-form-item label="别名" prop="aliases">
          <el-input
            v-model="aliasesInput"
            placeholder="多个别名用逗号分隔，例如：张三, 三哥"
          />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="showCreateDialog = false">取消</el-button>
        <el-button type="primary" :loading="submitting" @click="submitCreate">
          确定
        </el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, onMounted } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { Search } from '@element-plus/icons-vue'
import type { Entity, EntityCreateRequest, TagType } from '@/types'
import type { FormInstance, FormRules } from 'element-plus'
import { useEntityStore } from '@/stores/entity'
import EmptyState from '@/components/common/EmptyState.vue'
import LoadingOverlay from '@/components/common/LoadingOverlay.vue'
import StatusBadge from '@/components/common/StatusBadge.vue'

const route = useRoute()
const router = useRouter()
const entityStore = useEntityStore()

const projectId = computed(() => route.params.id as string)

const searchQuery = ref('')
const activeTypeFilter = ref('')
const showCreateDialog = ref(false)
const submitting = ref(false)
const createFormRef = ref<FormInstance>()
const aliasesInput = ref('')

const createForm = ref<EntityCreateRequest>({
  name: '',
  type: 'character',
  description: '',
  aliases: [],
})

const createFormRules: FormRules = {
  name: [{ required: true, message: '请输入实体名称', trigger: 'blur' }],
  type: [{ required: true, message: '请选择实体类型', trigger: 'change' }],
}

const entities = computed(() => entityStore.entities)
const loading = computed(() => entityStore.loading)
const error = computed(() => entityStore.error)

const filteredEntities = computed(() => {
  let list = entities.value
  if (searchQuery.value) {
    const q = searchQuery.value.toLowerCase()
    list = list.filter(
      (e: Entity) =>
        e.name.toLowerCase().includes(q) ||
        (e.aliases || []).some((a) => a.toLowerCase().includes(q))
    )
  }
  return list
})

function tableRowClassName({ row }: { row: Entity }) {
  return `entity-row-${row.type}`
}

function getTypeText(type: string): string {
  const map: Record<string, string> = {
    character: '角色',
    location: '地点',
    item: '物品',
    faction: '势力',
  }
  return map[type] || type
}

function getTypeTagType(type: string): TagType {
  const map: Record<string, TagType> = {
    character: 'primary',
    location: 'success',
    item: 'warning',
    faction: 'danger',
  }
  return map[type] || 'info'
}

function formatDate(dateStr: string): string {
  if (!dateStr) return '--'
  try {
    return new Date(dateStr).toLocaleString('zh-CN')
  } catch {
    return dateStr
  }
}

function onSearch() {
  // 前端过滤，无需重新请求
}

function onFilterChange() {
  loadEntities()
}

function goToDetail(row: Entity) {
  router.push(`/project/${projectId.value}/characters/${row.entity_id}`)
}

function openCreateDialog() {
  createForm.value = { name: '', type: 'character', description: '', aliases: [] }
  aliasesInput.value = ''
  showCreateDialog.value = true
}

async function submitCreate() {
  if (!createFormRef.value) return
  await createFormRef.value.validate(async (valid) => {
    if (!valid) return
    submitting.value = true
    try {
      const data: EntityCreateRequest = {
        ...createForm.value,
        aliases: aliasesInput.value
          .split(',')
          .map((s) => s.trim())
          .filter(Boolean),
      }
      await entityStore.createEntity(projectId.value, data)
      showCreateDialog.value = false
      await loadEntities()
    } catch {
      // 错误已在 store 中处理
    } finally {
      submitting.value = false
    }
  })
}

async function loadEntities() {
  try {
    await entityStore.fetchEntities(projectId.value, {
      type: activeTypeFilter.value || undefined,
    } as any)
  } catch {
    // 错误已在 store 中处理
  }
}

onMounted(() => {
  loadEntities()
})
</script>

<style scoped>
.sc-page {
  padding: var(--sc-space-lg);
  max-width: 1200px;
  margin: 0 auto;
}

.sc-page-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: var(--sc-space-lg);
}

.sc-page-title {
  font-size: 1.5rem;
  font-weight: 600;
  color: var(--sc-text-primary, #e2e8f0);
  margin: 0;
}

.sc-page-actions {
  display: flex;
  gap: 0.5rem;
}

.search-section {
  margin-bottom: var(--sc-space-md);
}

.search-input {
  max-width: 400px;
}

.filter-tabs {
  margin-bottom: var(--sc-space-lg);
}

.table-section {
  margin-top: var(--sc-space-md);
}

.entity-name {
  color: var(--sc-primary, #6366f1);
  font-weight: 500;
  cursor: pointer;
}

.status-tags {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
  align-items: center;
}

.no-status {
  color: var(--sc-text-secondary, #94a3b8);
  font-size: 0.8rem;
}

.error-alert {
  margin-bottom: var(--sc-space-md);
}
</style>
