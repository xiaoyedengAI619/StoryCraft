<template>
  <div class="sc-page">
    <div class="page-header">
      <h2>世界观设定</h2>
    </div>

    <LoadingOverlay :visible="loading" text="加载世界观数据..." />

    <div v-if="!loading" class="page-body">
      <el-tabs v-model="activeTab" type="border-card">
        <!-- Tab 1: 修炼体系 -->
        <el-tab-pane label="修炼体系" name="cultivation">
          <div class="tab-toolbar">
            <el-button type="primary" :icon="Plus" @click="addRealm">新增境界</el-button>
            <el-button :icon="Check" @click="saveCultivation" :loading="savingCultivation">保存修炼体系</el-button>
          </div>
          <el-table :data="editingRealms" border stripe style="width: 100%; margin-top: 12px;">
            <el-table-column prop="order" label="序号" width="80" />
            <el-table-column prop="name" label="境界名称" width="160">
              <template #default="{ row, $index }">
                <template v-if="row._editing">
                  <el-input v-model="row.name" size="small" />
                </template>
                <template v-else>{{ row.name }}</template>
              </template>
            </el-table-column>
            <el-table-column prop="description" label="描述" min-width="260">
              <template #default="{ row }">
                <template v-if="row._editing">
                  <el-input v-model="row.description" size="small" />
                </template>
                <template v-else>{{ row.description }}</template>
              </template>
            </el-table-column>
            <el-table-column prop="abilities" label="能力" min-width="220">
              <template #default="{ row }">
                <template v-if="row._editing">
                  <el-input v-model="row._abilitiesStr" size="small" placeholder="多个能力用逗号分隔" />
                </template>
                <template v-else>
                  <el-tag v-for="a in row.abilities" :key="a" size="small" class="ability-tag">{{ a }}</el-tag>
                </template>
              </template>
            </el-table-column>
            <el-table-column prop="lifespan" label="寿元" width="120">
              <template #default="{ row }">
                <template v-if="row._editing">
                  <el-input v-model="row.lifespan" size="small" />
                </template>
                <template v-else>{{ row.lifespan || '-' }}</template>
              </template>
            </el-table-column>
            <el-table-column label="操作" width="140" fixed="right">
              <template #default="{ row, $index }">
                <template v-if="row._editing">
                  <el-button type="primary" size="small" :icon="Check" @click="confirmRealm($index)">确认</el-button>
                  <el-button size="small" @click="cancelRealm($index)">取消</el-button>
                </template>
                <template v-else>
                  <el-button type="primary" link size="small" :icon="Edit" @click="editRealm($index)">编辑</el-button>
                  <el-button type="danger" link size="small" :icon="Delete" @click="removeRealm($index)">删除</el-button>
                </template>
              </template>
            </el-table-column>
          </el-table>
          <EmptyState v-if="!editingRealms.length" description="暂无修炼境界，点击「新增境界」添加" />
        </el-tab-pane>

        <!-- Tab 2: 势力 -->
        <el-tab-pane label="势力" name="factions">
          <div class="tab-toolbar">
            <el-button type="primary" :icon="Plus" @click="openFactionDialog()">新增势力</el-button>
            <el-button :icon="Check" @click="saveFactions" :loading="savingFactions">保存势力</el-button>
          </div>
          <div v-if="editingFactions.length" class="faction-grid">
            <el-card
              v-for="(f, idx) in editingFactions"
              :key="f.faction_id || idx"
              class="faction-card"
              shadow="hover"
            >
              <template #header>
                <div class="faction-card-header">
                  <span class="faction-name">{{ f.name || '未命名' }}</span>
                  <el-tag size="small" type="info">{{ f.type || '未知类型' }}</el-tag>
                </div>
              </template>
              <p class="faction-desc">{{ f.description || '暂无描述' }}</p>
              <div class="faction-meta">
                <span class="faction-influence">
                  影响力：
                  <el-rate v-model="f.influence" :max="5" disabled show-score text-color="#ff9900" />
                </span>
              </div>
              <div class="faction-actions">
                <el-button type="primary" link size="small" :icon="Edit" @click="openFactionDialog(idx)">编辑</el-button>
                <el-button type="danger" link size="small" :icon="Delete" @click="removeFaction(idx)">删除</el-button>
              </div>
            </el-card>
          </div>
          <EmptyState v-else description="暂无势力，点击「新增势力」添加" />

          <!-- 势力编辑对话框 -->
          <el-dialog
            v-model="factionDialogVisible"
            :title="editingFactionIdx !== null ? '编辑势力' : '新增势力'"
            width="520px"
          >
            <el-form :model="factionForm" label-position="top">
              <el-form-item label="势力名称">
                <el-input v-model="factionForm.name" placeholder="例如：天剑宗" />
              </el-form-item>
              <el-form-item label="势力类型">
                <el-select v-model="factionForm.type" placeholder="选择类型" style="width: 100%;">
                  <el-option label="宗门" value="宗门" />
                  <el-option label="家族" value="家族" />
                  <el-option label="王国" value="王国" />
                  <el-option label="组织" value="组织" />
                  <el-option label="散修联盟" value="散修联盟" />
                  <el-option label="商会" value="商会" />
                  <el-option label="其他" value="其他" />
                </el-select>
              </el-form-item>
              <el-form-item label="描述">
                <el-input v-model="factionForm.description" type="textarea" :rows="3" placeholder="势力背景描述..." />
              </el-form-item>
              <el-form-item label="影响力">
                <el-rate v-model="factionForm.influence" :max="5" />
              </el-form-item>
              <el-form-item label="总部">
                <el-input v-model="factionForm.headquarters" placeholder="势力总部所在地" />
              </el-form-item>
              <el-form-item label="首领">
                <el-input v-model="factionForm.leader" placeholder="势力首领" />
              </el-form-item>
            </el-form>
            <template #footer>
              <el-button @click="factionDialogVisible = false">取消</el-button>
              <el-button type="primary" @click="confirmFaction">确定</el-button>
            </template>
          </el-dialog>
        </el-tab-pane>

        <!-- Tab 3: 地点 -->
        <el-tab-pane label="地点" name="locations">
          <div class="tab-toolbar">
            <el-button type="primary" :icon="Plus" @click="addLocation">新增地点</el-button>
            <el-button :icon="Check" @click="saveLocations" :loading="savingLocations">保存地点</el-button>
          </div>
          <el-table :data="editingLocations" border stripe style="width: 100%; margin-top: 12px;">
            <el-table-column prop="name" label="名称" width="160">
              <template #default="{ row }">
                <template v-if="row._editing">
                  <el-input v-model="row.name" size="small" />
                </template>
                <template v-else>{{ row.name }}</template>
              </template>
            </el-table-column>
            <el-table-column prop="type" label="类型" width="120">
              <template #default="{ row }">
                <template v-if="row._editing">
                  <el-select v-model="row.type" size="small" style="width: 100%;">
                    <el-option label="大陆" value="大陆" />
                    <el-option label="城市" value="城市" />
                    <el-option label="宗门" value="宗门" />
                    <el-option label="秘境" value="秘境" />
                    <el-option label="森林" value="森林" />
                    <el-option label="山脉" value="山脉" />
                    <el-option label="海域" value="海域" />
                    <el-option label="其他" value="其他" />
                  </el-select>
                </template>
                <template v-else>
                  <el-tag size="small" type="info">{{ row.type }}</el-tag>
                </template>
              </template>
            </el-table-column>
            <el-table-column prop="description" label="描述" min-width="240">
              <template #default="{ row }">
                <template v-if="row._editing">
                  <el-input v-model="row.description" size="small" />
                </template>
                <template v-else>{{ row.description }}</template>
              </template>
            </el-table-column>
            <el-table-column prop="significance" label="重要性" width="180">
              <template #default="{ row }">
                <template v-if="row._editing">
                  <el-input v-model="row.significance" size="small" />
                </template>
                <template v-else>{{ row.significance || '-' }}</template>
              </template>
            </el-table-column>
            <el-table-column prop="parent_location" label="父级地点" width="150">
              <template #default="{ row }">
                <template v-if="row._editing">
                  <el-input v-model="row.parent_location" size="small" placeholder="可选" />
                </template>
                <template v-else>{{ row.parent_location || '-' }}</template>
              </template>
            </el-table-column>
            <el-table-column label="操作" width="140" fixed="right">
              <template #default="{ row, $index }">
                <template v-if="row._editing">
                  <el-button type="primary" size="small" :icon="Check" @click="confirmLocation($index)">确认</el-button>
                  <el-button size="small" @click="cancelLocation($index)">取消</el-button>
                </template>
                <template v-else>
                  <el-button type="primary" link size="small" :icon="Edit" @click="editLocation($index)">编辑</el-button>
                  <el-button type="danger" link size="small" :icon="Delete" @click="removeLocation($index)">删除</el-button>
                </template>
              </template>
            </el-table-column>
          </el-table>
          <EmptyState v-if="!editingLocations.length" description="暂无地点，点击「新增地点」添加" />
        </el-tab-pane>

        <!-- Tab 4: 铁则 -->
        <el-tab-pane label="铁则" name="rules">
          <div class="tab-toolbar">
            <el-button type="primary" :icon="Plus" @click="addRule">新增铁则</el-button>
            <el-button :icon="Check" @click="saveRules" :loading="savingRules">保存铁则</el-button>
          </div>
          <el-table :data="editingRules" border stripe style="width: 100%; margin-top: 12px;">
            <el-table-column prop="content" label="规则内容" min-width="300">
              <template #default="{ row }">
                <template v-if="row._editing">
                  <el-input v-model="row.content" size="small" type="textarea" :rows="2" />
                </template>
                <template v-else>{{ row.content }}</template>
              </template>
            </el-table-column>
            <el-table-column prop="category" label="类别" width="140">
              <template #default="{ row }">
                <template v-if="row._editing">
                  <el-input v-model="row.category" size="small" placeholder="如：力量体系" />
                </template>
                <template v-else>
                  <el-tag size="small">{{ row.category }}</el-tag>
                </template>
              </template>
            </el-table-column>
            <el-table-column prop="priority" label="优先级" width="120">
              <template #default="{ row }">
                <template v-if="row._editing">
                  <el-select v-model="row.priority" size="small" style="width: 100%;">
                    <el-option label="不可变" value="immutable" />
                    <el-option label="强规则" value="strong" />
                    <el-option label="软规则" value="soft" />
                  </el-select>
                </template>
                <template v-else>
                  <el-tag
                    :type="priorityTagType(row.priority)"
                    effect="dark"
                    size="small"
                  >{{ priorityLabel(row.priority) }}</el-tag>
                </template>
              </template>
            </el-table-column>
            <el-table-column prop="consequences_of_breaking" label="违反后果" min-width="200">
              <template #default="{ row }">
                <template v-if="row._editing">
                  <el-input v-model="row.consequences_of_breaking" size="small" placeholder="可选" />
                </template>
                <template v-else>{{ row.consequences_of_breaking || '-' }}</template>
              </template>
            </el-table-column>
            <el-table-column label="操作" width="140" fixed="right">
              <template #default="{ row, $index }">
                <template v-if="row._editing">
                  <el-button type="primary" size="small" :icon="Check" @click="confirmRule($index)">确认</el-button>
                  <el-button size="small" @click="cancelRule($index)">取消</el-button>
                </template>
                <template v-else>
                  <el-button type="primary" link size="small" :icon="Edit" @click="editRule($index)">编辑</el-button>
                  <el-button type="danger" link size="small" :icon="Delete" @click="removeRule($index)">删除</el-button>
                </template>
              </template>
            </el-table-column>
          </el-table>
          <EmptyState v-if="!editingRules.length" description="暂无铁则，点击「新增铁则」添加" />
        </el-tab-pane>
      </el-tabs>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, onMounted, watch } from 'vue'
import { useRoute } from 'vue-router'
import { ElMessage } from 'element-plus'
import { Plus, Check, Edit, Delete } from '@element-plus/icons-vue'
import { useWorldSettingStore } from '@/stores/worldSetting'
import LoadingOverlay from '@/components/common/LoadingOverlay.vue'
import EmptyState from '@/components/common/EmptyState.vue'
import type { CultivationRealm, Faction, WorldLocation, HardRule, TagType } from '@/types'

const route = useRoute()
const projectId = route.params.id as string
const store = useWorldSettingStore()

const activeTab = ref('cultivation')
const loading = ref(false)

// ---- 修炼体系 ----
const editingRealms = ref<(CultivationRealm & { _editing?: boolean; _abilitiesStr?: string; _isNew?: boolean })[]>([])
const savingCultivation = ref(false)

function addRealm() {
  editingRealms.value.push({
    name: '',
    order: editingRealms.value.length + 1,
    description: '',
    abilities: [],
    lifespan: '',
    _editing: true,
    _abilitiesStr: '',
    _isNew: true,
  })
}

function editRealm(index: number) {
  const realm = editingRealms.value[index]
  realm._editing = true
  realm._abilitiesStr = (realm.abilities || []).join('，')
}

function confirmRealm(index: number) {
  const realm = editingRealms.value[index]
  realm.abilities = (realm._abilitiesStr || '').split(/[,，]/).map((s: string) => s.trim()).filter(Boolean)
  realm._editing = false
  realm._isNew = false
}

function cancelRealm(index: number) {
  const realm = editingRealms.value[index]
  if (realm._isNew) {
    editingRealms.value.splice(index, 1)
  } else {
    realm._editing = false
    realm._abilitiesStr = ''
  }
}

function removeRealm(index: number) {
  editingRealms.value.splice(index, 1)
}

async function saveCultivation() {
  savingCultivation.value = true
  try {
    const clean = editingRealms.value.map(({ _editing, _abilitiesStr, _isNew, ...rest }) => rest)
    await store.updateWorldSetting(projectId, {
      cultivation_system: {
        realms: clean,
        power_cap: (store.worldSetting as any)?.cultivation_system?.power_cap || '',
        rules: (store.worldSetting as any)?.cultivation_system?.rules || [],
      },
    })
    ElMessage.success('修炼体系保存成功')
  } catch (e: any) {
    ElMessage.error('保存失败：' + (e.message || '未知错误'))
  } finally {
    savingCultivation.value = false
  }
}

// ---- 势力 ----
const editingFactions = ref<Faction[]>([])
const savingFactions = ref(false)
const factionDialogVisible = ref(false)
const editingFactionIdx = ref<number | null>(null)
const factionForm = ref<Partial<Faction>>({
  name: '',
  type: '',
  description: '',
  influence: 1,
  headquarters: '',
  leader: '',
})

function openFactionDialog(idx?: number) {
  if (idx !== undefined) {
    editingFactionIdx.value = idx
    const f = editingFactions.value[idx]
    factionForm.value = { ...f }
  } else {
    editingFactionIdx.value = null
    factionForm.value = {
      name: '',
      type: '',
      description: '',
      influence: 1,
      headquarters: '',
      leader: '',
    }
  }
  factionDialogVisible.value = true
}

function confirmFaction() {
  const data = { ...factionForm.value } as Faction
  if (!data.faction_id) {
    data.faction_id = `faction_${Date.now()}`
  }
  if (editingFactionIdx.value !== null) {
    editingFactions.value[editingFactionIdx.value] = data
  } else {
    editingFactions.value.push(data)
  }
  factionDialogVisible.value = false
}

function removeFaction(idx: number) {
  editingFactions.value.splice(idx, 1)
}

async function saveFactions() {
  savingFactions.value = true
  try {
    await store.updateWorldSetting(projectId, { factions: editingFactions.value })
    ElMessage.success('势力保存成功')
  } catch (e: any) {
    ElMessage.error('保存失败：' + (e.message || '未知错误'))
  } finally {
    savingFactions.value = false
  }
}

// ---- 地点 ----
const editingLocations = ref<(WorldLocation & { _editing?: boolean; _isNew?: boolean })[]>([])
const savingLocations = ref(false)

function addLocation() {
  editingLocations.value.push({
    location_id: `loc_${Date.now()}`,
    name: '',
    type: '',
    description: '',
    significance: '',
    parent_location: '',
    _editing: true,
    _isNew: true,
  })
}

function editLocation(index: number) {
  editingLocations.value[index]._editing = true
}

function confirmLocation(index: number) {
  const loc = editingLocations.value[index]
  loc._editing = false
  loc._isNew = false
}

function cancelLocation(index: number) {
  const loc = editingLocations.value[index]
  if (loc._isNew) {
    editingLocations.value.splice(index, 1)
  } else {
    loc._editing = false
  }
}

function removeLocation(index: number) {
  editingLocations.value.splice(index, 1)
}

async function saveLocations() {
  savingLocations.value = true
  try {
    const clean = editingLocations.value.map(({ _editing, _isNew, ...rest }) => rest)
    await store.updateWorldSetting(projectId, { locations: clean })
    ElMessage.success('地点保存成功')
  } catch (e: any) {
    ElMessage.error('保存失败：' + (e.message || '未知错误'))
  } finally {
    savingLocations.value = false
  }
}

// ---- 铁则 ----
const editingRules = ref<(HardRule & { _editing?: boolean; _isNew?: boolean })[]>([])
const savingRules = ref(false)

function addRule() {
  editingRules.value.push({
    rule_id: `rule_${Date.now()}`,
    content: '',
    category: '',
    priority: 'strong',
    consequences_of_breaking: '',
    _editing: true,
    _isNew: true,
  })
}

function editRule(index: number) {
  editingRules.value[index]._editing = true
}

function confirmRule(index: number) {
  const rule = editingRules.value[index]
  rule._editing = false
  rule._isNew = false
}

function cancelRule(index: number) {
  const rule = editingRules.value[index]
  if (rule._isNew) {
    editingRules.value.splice(index, 1)
  } else {
    rule._editing = false
  }
}

function removeRule(index: number) {
  editingRules.value.splice(index, 1)
}

async function saveRules() {
  savingRules.value = true
  try {
    const clean = editingRules.value.map(({ _editing, _isNew, ...rest }) => rest)
    await store.updateHardRules(projectId, clean)
    ElMessage.success('铁则保存成功')
  } catch (e: any) {
    ElMessage.error('保存失败：' + (e.message || '未知错误'))
  } finally {
    savingRules.value = false
  }
}

function priorityTagType(priority: string): TagType {
  switch (priority) {
    case 'immutable': return 'danger'
    case 'strong': return 'warning'
    case 'soft': return 'primary'
    default: return 'info'
  }
}

function priorityLabel(priority: string) {
  switch (priority) {
    case 'immutable': return '不可变'
    case 'strong': return '强规则'
    case 'soft': return '软规则'
    default: return priority
  }
}

// ---- 初始化 ----
onMounted(async () => {
  loading.value = true
  try {
    const data = await store.fetchWorldSetting(projectId)
    if (data) {
      editingRealms.value = (data as any).cultivation_system?.realms?.map((r: any) => ({ ...r })) || []
      editingFactions.value = (data as any).factions?.map((f: any) => ({ ...f })) || []
      editingLocations.value = (data as any).locations?.map((l: any) => ({ ...l })) || []
      editingRules.value = (data as any).hard_rules?.map((r: any) => ({ ...r })) || []
    }
  } catch (e: any) {
    ElMessage.error('加载世界观数据失败：' + (e.message || '未知错误'))
  } finally {
    loading.value = false
  }
})
</script>

<style scoped>
.sc-page {
  padding: var(--sc-space-lg);
  height: 100%;
  overflow-y: auto;
}

.page-header {
  margin-bottom: var(--sc-space-md);
}

.page-header h2 {
  font-size: var(--sc-font-size-h2);
  color: var(--sc-text-primary);
  margin: 0;
}

.tab-toolbar {
  display: flex;
  gap: var(--sc-space-sm);
  margin-bottom: var(--sc-space-sm);
}

.ability-tag {
  margin: 2px;
}

/* 势力卡片网格 */
.faction-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(320px, 1fr));
  gap: var(--sc-space-md);
  margin-top: var(--sc-space-md);
}

.faction-card {
  background: var(--sc-bg-card);
  border-color: var(--sc-border);
}

.faction-card-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
}

.faction-name {
  font-weight: 600;
  font-size: var(--sc-font-size-h3);
  color: var(--sc-text-primary);
}

.faction-desc {
  color: var(--sc-text-secondary);
  font-size: var(--sc-font-size-caption);
  margin: 0 0 var(--sc-space-sm) 0;
  line-height: 1.5;
}

.faction-meta {
  margin-bottom: var(--sc-space-sm);
}

.faction-influence {
  display: flex;
  align-items: center;
  gap: var(--sc-space-xs);
  font-size: var(--sc-font-size-small);
  color: var(--sc-text-secondary);
}

.faction-actions {
  display: flex;
  gap: var(--sc-space-xs);
  justify-content: flex-end;
}
</style>
