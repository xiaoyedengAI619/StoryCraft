<template>
  <div class="sc-page">
    <div class="sc-page-header">
      <div class="sc-page-header-left">
        <el-button text @click="$router.back()">
          <el-icon><ArrowLeft /></el-icon>
          返回
        </el-button>
        <h1 class="sc-page-title">{{ entity?.name || '实体详情' }}</h1>
      </div>
      <div class="sc-page-actions">
        <el-button v-if="!isEditing" type="primary" @click="isEditing = true">
          <el-icon><Edit /></el-icon>
          编辑
        </el-button>
        <el-button v-else type="success" :loading="saving" @click="saveEntity">
          <el-icon><Check /></el-icon>
          保存
        </el-button>
        <el-button v-if="isEditing" @click="cancelEdit">取消</el-button>
      </div>
    </div>

    <!-- 加载状态 -->
    <LoadingOverlay :visible="loading" text="加载实体详情中..." />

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
        <el-button size="small" @click="loadEntity">重试</el-button>
      </template>
    </el-alert>

    <!-- 实体内容 -->
    <div v-if="entity && !loading" class="entity-content">
      <!-- 基本信息 -->
      <el-card class="info-card">
        <template #header>
          <span class="card-title">基本信息</span>
        </template>
        <el-descriptions :column="2" border>
          <el-descriptions-item label="名称">
            <template v-if="isEditing">
              <el-input v-model="editForm.name" size="small" />
            </template>
            <template v-else>
              {{ entity.name }}
            </template>
          </el-descriptions-item>
          <el-descriptions-item label="类型">
            <template v-if="isEditing">
              <el-select v-model="editForm.type" size="small" style="width: 100%">
                <el-option label="角色" value="character" />
                <el-option label="地点" value="location" />
                <el-option label="物品" value="item" />
                <el-option label="势力" value="faction" />
              </el-select>
            </template>
            <template v-else>
              <el-tag :type="getTypeTagType(entity.type)" size="small">
                {{ getTypeText(entity.type) }}
              </el-tag>
            </template>
          </el-descriptions-item>
          <el-descriptions-item label="别名">
            <template v-if="isEditing">
              <el-input
                v-model="aliasesEditInput"
                size="small"
                placeholder="逗号分隔"
              />
            </template>
            <template v-else>
              <span v-if="(entity.aliases || []).length > 0">
                <el-tag
                  v-for="alias in entity.aliases"
                  :key="alias"
                  size="small"
                  class="alias-tag"
                >
                  {{ alias }}
                </el-tag>
              </span>
              <span v-else class="no-data">--</span>
            </template>
          </el-descriptions-item>
          <el-descriptions-item label="创建时间">
            {{ formatDate(entity.created_at) }}
          </el-descriptions-item>
        </el-descriptions>

        <div class="description-section">
          <label class="section-label">描述</label>
          <template v-if="isEditing">
            <el-input
              v-model="editForm.description"
              type="textarea"
              :rows="4"
              placeholder="请输入实体描述"
            />
          </template>
          <template v-else>
            <p class="description-text">{{ entity.description || '暂无描述' }}</p>
          </template>
        </div>
      </el-card>

      <!-- 属性列表 -->
      <el-card v-if="(entity.attributes || []).length > 0" class="info-card">
        <template #header>
          <span class="card-title">属性</span>
        </template>
        <el-table :data="entity.attributes" stripe size="small">
          <el-table-column prop="name" label="属性名" width="160" />
          <el-table-column prop="value" label="属性值" />
          <el-table-column prop="stage" label="阶段" width="120">
            <template #default="{ row }">
              {{ row.stage || '--' }}
            </template>
          </el-table-column>
          <el-table-column label="锁定" width="80">
            <template #default="{ row }">
              <el-icon v-if="row.locked" color="#E6A23C"><Lock /></el-icon>
              <span v-else>--</span>
            </template>
          </el-table-column>
        </el-table>
      </el-card>

      <!-- 状态时间线 -->
      <el-card class="info-card">
        <template #header>
          <span class="card-title">状态历史</span>
        </template>
        <LoadingOverlay v-if="historyLoading" :visible="true" variant="skeleton" :rows="3" />
        <EmptyState
          v-else-if="statusHistory.length === 0"
          description="暂无状态记录"
          :image-size="80"
        />
        <el-timeline v-else>
          <el-timeline-item
            v-for="status in statusHistory"
            :key="status.status_id"
            :timestamp="formatDate(status.timestamp)"
            placement="top"
            :color="status.locked ? '#E6A23C' : '#409EFF'"
          >
            <div class="timeline-item">
              <div class="timeline-header">
                <strong>{{ status.status_type }}</strong>
                <StatusBadge
                  :status="status.value"
                  :locked="status.locked"
                  size="small"
                />
              </div>
              <p v-if="status.note" class="timeline-note">{{ status.note }}</p>
              <div class="timeline-meta">
                <span v-if="status.chapter_number">第{{ status.chapter_number }}章</span>
                <el-tag v-if="status.locked" type="warning" size="small">已锁定</el-tag>
              </div>
            </div>
          </el-timeline-item>
        </el-timeline>
      </el-card>

      <!-- 关系列表 -->
      <el-card class="info-card">
        <template #header>
          <span class="card-title">关联关系</span>
        </template>
        <LoadingOverlay v-if="relLoading" :visible="true" variant="skeleton" :rows="3" />
        <EmptyState
          v-else-if="entityRelationships.length === 0"
          description="暂无关联关系"
          :image-size="80"
        />
        <el-table v-else :data="entityRelationships" stripe size="small">
          <el-table-column label="关联实体" width="160">
            <template #default="{ row }">
              <span class="relation-link">
                {{ getTargetEntityName(row) }}
              </span>
            </template>
          </el-table-column>
          <el-table-column label="关系类型" width="120">
            <template #default="{ row }">
              <el-tag size="small">{{ getRelationTypeText(row.relation_type) }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column label="强度" width="80">
            <template #default="{ row }">
              {{ row.strength || '--' }}
            </template>
          </el-table-column>
          <el-table-column label="阶段" width="100">
            <template #default="{ row }">
              {{ row.stage || '--' }}
            </template>
          </el-table-column>
          <el-table-column label="摘要" min-width="200">
            <template #default="{ row }">
              {{ row.summary || '--' }}
            </template>
          </el-table-column>
        </el-table>
      </el-card>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, onMounted } from 'vue'
import { useRoute } from 'vue-router'
import { ElMessage } from 'element-plus'
import type { Entity, EntityUpdateRequest, Relationship, EntityStatus, TagType } from '@/types'
import { useEntityStore } from '@/stores/entity'
import EmptyState from '@/components/common/EmptyState.vue'
import LoadingOverlay from '@/components/common/LoadingOverlay.vue'
import StatusBadge from '@/components/common/StatusBadge.vue'

const route = useRoute()
const entityStore = useEntityStore()

const projectId = computed(() => route.params.id as string)
const cid = computed(() => route.params.cid as string)

const isEditing = ref(false)
const saving = ref(false)
const aliasesEditInput = ref('')
const historyLoading = ref(false)
const relLoading = ref(false)

const editForm = ref<EntityUpdateRequest>({
  name: '',
  type: 'character',
  description: '',
  aliases: [],
})

const entity = computed(() => entityStore.currentEntity)
const error = computed(() => entityStore.error)
const loading = computed(() => entityStore.loading)
const statusHistory = computed(() => entityStore.statusHistory)
const relationships = computed(() => entityStore.relationships)

const entityRelationships = computed(() => {
  return relationships.value.filter(
    (r: Relationship) =>
      r.source_entity_id === cid.value || r.target_entity_id === cid.value
  )
})

function getTargetEntityName(rel: Relationship): string {
  if (rel.source_entity_id === cid.value) {
    return `→ ${getEntityNameById(rel.target_entity_id)}`
  }
  return `${getEntityNameById(rel.source_entity_id)} →`
}

function getEntityNameById(id: string): string {
  const e = entityStore.entities.find((en: Entity) => en.entity_id === id)
  return e?.name || id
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

function getRelationTypeText(type: string): string {
  const map: Record<string, string> = {
    friend: '朋友',
    enemy: '敌人',
    lover: '恋人',
    family: '家人',
    mentor: '师徒',
    rival: '对手',
  }
  return map[type] || type
}

function formatDate(dateStr: string): string {
  if (!dateStr) return '--'
  try {
    return new Date(dateStr).toLocaleString('zh-CN')
  } catch {
    return dateStr
  }
}

function cancelEdit() {
  isEditing.value = false
  if (entity.value) {
    editForm.value = {
      name: entity.value.name,
      type: entity.value.type,
      description: entity.value.description || '',
      aliases: [...(entity.value.aliases || [])],
    }
    aliasesEditInput.value = (entity.value.aliases || []).join(', ')
  }
}

async function saveEntity() {
  if (!entity.value) return
  saving.value = true
  try {
    const data: EntityUpdateRequest = {
      ...editForm.value,
      aliases: aliasesEditInput.value
        .split(',')
        .map((s) => s.trim())
        .filter(Boolean),
    }
    await entityStore.updateEntity(projectId.value, cid.value, data)
    isEditing.value = false
    ElMessage.success('保存成功')
  } catch {
    ElMessage.error('保存失败')
  } finally {
    saving.value = false
  }
}

async function loadEntity() {
  try {
    await entityStore.fetchEntity(projectId.value, cid.value)
    if (entity.value) {
      editForm.value = {
        name: entity.value.name,
        type: entity.value.type,
        description: entity.value.description || '',
        aliases: [...(entity.value.aliases || [])],
      }
      aliasesEditInput.value = (entity.value.aliases || []).join(', ')
    }
  } catch {
    // 错误已在 store 中处理
  }
}

async function loadStatusHistory() {
  historyLoading.value = true
  try {
    await entityStore.fetchStatusHistory(projectId.value, cid.value)
  } catch {
    // 错误已在 store 中处理
  } finally {
    historyLoading.value = false
  }
}

async function loadRelationships() {
  relLoading.value = true
  try {
    await entityStore.fetchRelationships(projectId.value)
  } catch {
    // 错误已在 store 中处理
  } finally {
    relLoading.value = false
  }
}

onMounted(async () => {
  await loadEntity()
  await Promise.all([loadStatusHistory(), loadRelationships()])
})
</script>

<style scoped>
.sc-page {
  padding: var(--sc-space-lg);
  max-width: 1000px;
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

.sc-page-actions {
  display: flex;
  gap: 0.5rem;
}

.entity-content {
  display: flex;
  flex-direction: column;
  gap: var(--sc-space-lg);
}

.info-card {
  background: var(--sc-bg-card, #1a1f2e);
  border: 1px solid rgba(255, 255, 255, 0.06);
}

.card-title {
  font-size: 1rem;
  font-weight: 600;
  color: var(--sc-text-primary, #e2e8f0);
}

.description-section {
  margin-top: var(--sc-space-md);
}

.section-label {
  display: block;
  font-size: 0.9rem;
  font-weight: 500;
  color: var(--sc-text-secondary, #94a3b8);
  margin-bottom: 0.5rem;
}

.description-text {
  color: var(--sc-text-secondary, #94a3b8);
  line-height: 1.6;
  margin: 0;
  white-space: pre-wrap;
}

.alias-tag {
  margin-right: 4px;
  margin-bottom: 2px;
}

.no-data {
  color: var(--sc-text-secondary, #94a3b8);
}

.timeline-item {
  padding-bottom: 0.5rem;
}

.timeline-header {
  display: flex;
  align-items: center;
  gap: 0.5rem;
  margin-bottom: 0.25rem;
  color: var(--sc-text-primary, #e2e8f0);
}

.timeline-note {
  margin: 0.25rem 0;
  font-size: 0.85rem;
  color: var(--sc-text-secondary, #94a3b8);
}

.timeline-meta {
  display: flex;
  align-items: center;
  gap: 0.5rem;
  margin-top: 0.25rem;
  font-size: 0.8rem;
  color: var(--sc-text-secondary, #94a3b8);
}

.relation-link {
  color: var(--sc-primary, #6366f1);
  font-weight: 500;
}

.error-alert {
  margin-bottom: var(--sc-space-md);
}
</style>
