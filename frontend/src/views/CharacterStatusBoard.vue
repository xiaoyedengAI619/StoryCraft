<template>
  <div class="sc-page">
    <div class="sc-page-header">
      <div class="sc-page-header-left">
        <el-button text @click="$router.push(`/project/${projectId}/characters`)">
          <el-icon><ArrowLeft /></el-icon>
          返回角色列表
        </el-button>
        <h1 class="sc-page-title">角色状态总览</h1>
      </div>
      <el-button @click="loadStatusSummary">
        <el-icon><Refresh /></el-icon>
        刷新
      </el-button>
    </div>

    <!-- 筛选 -->
    <div class="filter-section">
      <el-select
        v-model="statusTypeFilter"
        placeholder="按状态类型筛选"
        clearable
        style="width: 240px"
        @change="onFilterChange"
      >
        <el-option
          v-for="st in availableStatusTypes"
          :key="st"
          :label="st"
          :value="st"
        />
      </el-select>
    </div>

    <!-- 加载状态 -->
    <LoadingOverlay :visible="loading" text="加载状态概要中..." />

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
        <el-button size="small" @click="loadStatusSummary">重试</el-button>
      </template>
    </el-alert>

    <!-- 空状态 -->
    <EmptyState
      v-if="!loading && !error && filteredSummary.length === 0"
      description="暂无角色状态数据"
    />

    <!-- 状态总览表格 -->
    <div v-if="filteredSummary.length > 0" class="table-section">
      <el-table :data="filteredSummary" stripe style="width: 100%">
        <el-table-column label="角色名称" width="160">
          <template #default="{ row }">
            <span class="entity-name" @click="goToEntity(row.entity_id)">
              {{ row.name }}
            </span>
          </template>
        </el-table-column>
        <el-table-column label="类型" width="90">
          <template #default="{ row }">
            <el-tag :type="getTypeTagType(row.type)" size="small">
              {{ getTypeText(row.type) }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="当前状态" min-width="200">
          <template #default="{ row }">
            <div class="status-tags">
              <StatusBadge
                v-for="status in row.active_statuses"
                :key="status.status_id"
                :status="status.value"
                :locked="status.locked"
                size="small"
              />
              <span v-if="!row.active_statuses?.length" class="no-data">--</span>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="已锁定状态" min-width="200">
          <template #default="{ row }">
            <div class="status-tags">
              <StatusBadge
                v-for="status in row.locked_statuses"
                :key="status.status_id"
                :status="status.value"
                :locked="true"
                size="small"
              />
              <span v-if="!row.locked_statuses?.length" class="no-data">--</span>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="140" fixed="right">
          <template #default="{ row }">
            <div class="action-btns">
              <el-tooltip
                v-for="status in row.active_statuses"
                :key="status.status_id"
                :content="status.locked ? '解锁状态' : '锁定状态'"
                placement="top"
              >
                <el-button
                  size="small"
                  :type="status.locked ? 'warning' : 'default'"
                  :loading="lockLoading[status.status_id]"
                  @click="toggleLock(row, status)"
                >
                  <el-icon v-if="status.locked"><Unlock /></el-icon>
                  <el-icon v-else><Lock /></el-icon>
                </el-button>
              </el-tooltip>
            </div>
          </template>
        </el-table-column>
      </el-table>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, onMounted } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import type { CharacterStatusSummary, EntityStatus, TagType } from '@/types'
import { useEntityStore } from '@/stores/entity'
import EmptyState from '@/components/common/EmptyState.vue'
import LoadingOverlay from '@/components/common/LoadingOverlay.vue'
import StatusBadge from '@/components/common/StatusBadge.vue'

const route = useRoute()
const router = useRouter()
const entityStore = useEntityStore()

const projectId = computed(() => route.params.id as string)

const statusTypeFilter = ref('')
const lockLoading = ref<Record<string, boolean>>({})

const loading = computed(() => entityStore.loading)
const error = computed(() => entityStore.error)
const summary = computed(() => entityStore.statusSummary)

const availableStatusTypes = computed(() => {
  const types = new Set<string>()
  for (const s of summary.value) {
    for (const status of s.active_statuses || []) {
      types.add(status.status_type)
    }
    for (const status of s.locked_statuses || []) {
      types.add(status.status_type)
    }
  }
  return [...types].sort()
})

const filteredSummary = computed(() => {
  if (!statusTypeFilter.value) return summary.value
  const filter = statusTypeFilter.value
  return summary.value.filter((s: CharacterStatusSummary) => {
    const allStatuses = [...(s.active_statuses || []), ...(s.locked_statuses || [])]
    return allStatuses.some((st) => st.status_type === filter)
  })
})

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

function onFilterChange() {
  // 前端过滤，无需重新请求
}

function goToEntity(entityId: string) {
  router.push(`/project/${projectId.value}/characters/${entityId}`)
}

async function toggleLock(row: CharacterStatusSummary, status: EntityStatus) {
  const key = status.status_id
  lockLoading.value[key] = true
  try {
    if (status.locked) {
      await (entityStore as any).unlockStatus
        ? (entityStore as any).unlockStatus(projectId.value, row.entity_id, status.status_id)
        : entityStore.lockStatus(projectId.value, row.entity_id, status.status_id)
      ElMessage.success('已解锁状态')
    } else {
      await entityStore.lockStatus(projectId.value, row.entity_id, status.status_id)
      ElMessage.success('已锁定状态')
    }
    await loadStatusSummary()
  } catch {
    ElMessage.error('操作失败')
  } finally {
    lockLoading.value[key] = false
  }
}

async function loadStatusSummary() {
  try {
    await entityStore.fetchStatusSummary(projectId.value)
  } catch {
    // 错误已在 store 中处理
  }
}

onMounted(() => {
  loadStatusSummary()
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

.sc-page-header-left {
  display: flex;
  align-items: center;
  gap: var(--sc-space-md);
}

.sc-page-title {
  font-size: 1.5rem;
  font-weight: 600;
  color: var(--sc-text-primary, #e2e8f0);
  margin: 0;
}

.filter-section {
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

.entity-name:hover {
  text-decoration: underline;
}

.status-tags {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
  align-items: center;
}

.no-data {
  color: var(--sc-text-secondary, #94a3b8);
  font-size: 0.8rem;
}

.action-btns {
  display: flex;
  gap: 4px;
  flex-wrap: wrap;
}

.error-alert {
  margin-bottom: var(--sc-space-md);
}
</style>
