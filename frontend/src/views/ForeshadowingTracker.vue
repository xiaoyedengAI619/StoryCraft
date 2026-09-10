<template>
  <div class="sc-page">
    <div class="page-header">
      <h2>伏笔追踪</h2>
    </div>

    <!-- 状态筛选 -->
    <div class="status-filter">
      <el-radio-group v-model="statusFilter" size="default" @change="handleFilterChange">
        <el-radio-button label="">全部</el-radio-button>
        <el-radio-button label="planted">已埋</el-radio-button>
        <el-radio-button label="partial">部分回收</el-radio-button>
        <el-radio-button label="resolved">已回收</el-radio-button>
      </el-radio-group>
    </div>

    <LoadingOverlay :visible="stateStore.loading" text="加载伏笔数据..." />

    <div v-if="stateStore.error" class="error-state">
      <el-alert :title="stateStore.error" type="error" show-icon :closable="false" />
    </div>

    <EmptyState v-if="!stateStore.loading && foreshadowingList.length === 0 && !stateStore.error" description="暂无伏笔记录" />

    <template v-if="foreshadowingList.length > 0">
      <el-table :data="foreshadowingList" stripe style="width: 100%" row-key="foreshadowing_id">
        <el-table-column prop="content" label="伏笔内容" min-width="280" show-overflow-tooltip />
        <el-table-column prop="planted_chapter" label="埋笔章节" width="110" align="center">
          <template #default="{ row }">第 {{ row.planted_chapter }} 章</template>
        </el-table-column>
        <el-table-column prop="target_chapter" label="目标章节" width="110" align="center">
          <template #default="{ row }">
            <span v-if="row.target_chapter">第 {{ row.target_chapter }} 章</span>
            <span v-else style="color: var(--sc-text-secondary)">未指定</span>
          </template>
        </el-table-column>
        <el-table-column prop="resolved_chapter" label="回收章节" width="110" align="center">
          <template #default="{ row }">
            <span v-if="row.resolved_chapter">第 {{ row.resolved_chapter }} 章</span>
            <span v-else style="color: var(--sc-text-secondary)">-</span>
          </template>
        </el-table-column>
        <el-table-column prop="status" label="状态" width="110" align="center">
          <template #default="{ row }">
            <el-tag
              :type="row.status === 'resolved' ? 'success' : row.status === 'partial' ? 'warning' : 'info'"
              size="small"
            >
              {{ row.status === 'resolved' ? '已回收' : row.status === 'partial' ? '部分回收' : '已埋' }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="importance" label="重要性" width="100" align="center">
          <template #default="{ row }">
            <el-tag
              :type="importanceTagType(row.importance)"
              size="small"
            >
              {{ row.importance === 'critical' ? '关键' : row.importance === 'major' ? '重要' : '次要' }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="关联实体" width="200">
          <template #default="{ row }">
            <template v-if="row.related_entities?.length">
              <el-tag
                v-for="entity in row.related_entities"
                :key="entity"
                size="small"
                style="margin-right: 4px; margin-bottom: 4px"
              >
                {{ entity }}
              </el-tag>
            </template>
            <span v-else style="color: var(--sc-text-secondary)">-</span>
          </template>
        </el-table-column>
      </el-table>
    </template>
  </div>
</template>

<script setup lang="ts">
import { ref, onMounted } from 'vue'
import { useRoute } from 'vue-router'
import { useStateStore } from '@/stores/state'
import LoadingOverlay from '@/components/common/LoadingOverlay.vue'
import EmptyState from '@/components/common/EmptyState.vue'
import type { TagType } from '@/types'

const route = useRoute()
const stateStore = useStateStore()
const projectId = route.params.id as string

/**
 * 伏笔重要度的标签样式。
 * 之前直接在模板里写三元表达式并以 '' 表示"无样式"，而 '' 不是 el-tag 的合法 type，
 * 因此抽成函数并把"无强调"映射为 'primary'。
 */
function importanceTagType(importance: string): TagType {
  if (importance === 'critical') return 'danger'
  if (importance === 'major') return 'warning'
  return 'primary'
}
const statusFilter = ref('')

const foreshadowingList = ref<any[]>([])

onMounted(async () => {
  await loadData()
})

async function loadData() {
  try {
    await stateStore.fetchForeshadowing(projectId, statusFilter.value ? { status: statusFilter.value } : undefined)
    foreshadowingList.value = stateStore.foreshadowing as any[]
  } catch { /* handled by store */ }
}

async function handleFilterChange() {
  try {
    await stateStore.fetchForeshadowing(projectId, statusFilter.value ? { status: statusFilter.value } : undefined)
    foreshadowingList.value = stateStore.foreshadowing as any[]
  } catch { /* handled by store */ }
}
</script>

<style scoped>
.page-header {
  margin-bottom: 20px;
}

.page-header h2 {
  margin: 0;
  font-size: 1.5rem;
  color: var(--sc-text-primary);
}

.status-filter {
  margin-bottom: 20px;
}

.error-state {
  margin-bottom: 20px;
}
</style>
