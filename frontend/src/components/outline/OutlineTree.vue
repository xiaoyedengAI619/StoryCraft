<template>
  <div class="outline-tree" @click="closeContextMenu">
    <el-tree
      ref="treeRef"
      :data="treeData"
      node-key="id"
      default-expand-all
      :props="{ label: 'label', children: 'children' }"
      highlight-current
      draggable
      :allow-drop="allowDrop"
      :allow-drag="allowDrag"
      @node-drop="handleDrop"
      @node-contextmenu="handleContextMenu"
    >
      <template #default="{ data }">
        <span class="tree-node" @click="$emit('nodeClick', data)">
          <el-tag v-if="data.type === 'volume'" size="small" type="primary">{{ data.label }}</el-tag>
          <span v-else class="chapter-node">
            <el-icon v-if="data.status === 'completed'" class="node-done"><CircleCheckFilled /></el-icon>
            <el-icon v-else-if="data.status === 'writing'" class="node-active"><Edit /></el-icon>
            <el-icon v-else-if="data.status === 'draft'" class="node-draft"><WarningFilled /></el-icon>
            <span>{{ data.label }}</span>
          </span>
        </span>
      </template>
    </el-tree>

    <!-- 右键菜单 -->
    <Teleport to="body">
      <div
        v-if="contextMenu.visible"
        class="ot-context-menu"
        :style="{ left: contextMenu.x + 'px', top: contextMenu.y + 'px' }"
        @click.stop
      >
        <div
          v-if="contextMenu.node.type === 'volume'"
          class="ot-menu-item"
          @click="contextAction('addChapter')"
        >
          <el-icon><Plus /></el-icon>
          <span>添加章节</span>
        </div>
        <div
          v-if="contextMenu.node.type === 'volume'"
          class="ot-menu-item"
          @click="contextAction('rename')"
        >
          <el-icon><EditPen /></el-icon>
          <span>重命名卷</span>
        </div>
        <div
          v-if="contextMenu.node.type === 'chapter'"
          class="ot-menu-item"
          @click="contextAction('rename')"
        >
          <el-icon><EditPen /></el-icon>
          <span>重命名章节</span>
        </div>
        <div
          v-if="contextMenu.node.type === 'chapter'"
          class="ot-menu-item ot-menu-danger"
          @click="contextAction('deleteChapter')"
        >
          <el-icon><Delete /></el-icon>
          <span>删除章节</span>
        </div>
        <div
          v-if="contextMenu.node.type === 'volume'"
          class="ot-menu-item ot-menu-danger"
          @click="contextAction('deleteVolume')"
        >
          <el-icon><Delete /></el-icon>
          <span>删除卷</span>
        </div>
        <div
          class="ot-menu-item"
          @click="contextAction('addVolume')"
        >
          <el-icon><FolderAdd /></el-icon>
          <span>添加新卷</span>
        </div>
      </div>
    </Teleport>
  </div>
</template>

<script setup lang="ts">
import { ref, computed } from 'vue'
import { ElMessageBox } from 'element-plus'
import {
  CircleCheckFilled, Edit, WarningFilled,
  Plus, EditPen, Delete, FolderAdd,
} from '@element-plus/icons-vue'
import type { Volume, Chapter } from '@/types'

const props = defineProps<{
  volumes: Volume[]
  chapters: Chapter[]
}>()

const emit = defineEmits<{
  nodeClick: [data: any]
  reorder: [payload: { nodeId: string; newIndex: number; parentId: string | null }]
  rename: [payload: { nodeId: string; type: 'volume' | 'chapter'; currentLabel: string }]
  deleteChapter: [payload: { chapterNumber: number }]
  deleteVolume: [payload: { volumeId: string }]
  addChapter: [payload: { volumeId?: string }]
  addVolume: []
}>()

const treeRef = ref<any>(null)

const contextMenu = ref<{
  visible: boolean
  x: number
  y: number
  node: any
}>({ visible: false, x: 0, y: 0, node: {} })

// --- TreeNode 结构 ---
interface TreeNode {
  id: string
  label: string
  type: 'volume' | 'chapter'
  status?: string
  children?: TreeNode[]
  chapterNumber?: number
  volumeId?: string
}

const treeData = computed<TreeNode[]>(() => {
  if (!props.volumes.length) {
    return props.chapters.map(ch => ({
      id: `ch_${ch.chapter_number}`,
      label: `第${ch.chapter_number}章 ${ch.title || '未命名'}`,
      type: 'chapter' as const,
      status: ch.status,
      chapterNumber: ch.chapter_number,
    }))
  }

  return props.volumes.map(vol => {
    const volChapters = props.chapters.filter(
      ch => ch.chapter_number >= vol.volume_number * 10 - 9 &&
            ch.chapter_number <= vol.volume_number * 10
    )
    return {
      id: `vol_${vol.volume_id}`,
      label: `第${vol.volume_number}卷 ${vol.title}`,
      type: 'volume' as const,
      volumeId: vol.volume_id,
      children: volChapters.map(ch => ({
        id: `ch_${ch.chapter_number}`,
        label: `第${ch.chapter_number}章 ${ch.title || '未命名'}`,
        type: 'chapter' as const,
        status: ch.status,
        chapterNumber: ch.chapter_number,
      })),
    }
  })
})

// --- 拖拽逻辑 ---
function allowDrag(node: any): boolean {
  return true
}

function allowDrop(draggingNode: any, dropNode: any, type: string): boolean {
  // 卷只能与其他卷互换位置，章节只能在同一卷内排序
  const dragType = draggingNode.data.type
  const dropType = dropNode.data.type

  if (dragType === 'volume' && dropType === 'volume') {
    return type === 'before' || type === 'after'
  }
  if (dragType === 'chapter' && dropType === 'chapter') {
    return true
  }
  return false
}

function handleDrop(draggingNode: any, dropNode: any, dropType: string) {
  const dragData = draggingNode.data
  let parentId: string | null = null

  if (dropType === 'inner' && dropNode.data.type === 'volume') {
    parentId = dropNode.data.id
  } else if (dropNode.parent && dropNode.parent.data) {
    parentId = dropNode.parent.data.id
  }

  emit('reorder', {
    nodeId: dragData.id,
    newIndex: dropType === 'before' ? dropNode.data.chapterNumber || 0 : (dropNode.data.chapterNumber || 0) + 1,
    parentId,
  })
}

// --- 右键菜单 ---
// el-tree 的 node-contextmenu 回调签名是 (evt: Event, data, node, nodeInstance)。
// 参数类型必须用宽泛的 Event —— MouseEvent/PointerEvent 都窄于它，会被判定为不兼容。
function handleContextMenu(event: Event, data: any) {
  event.preventDefault()
  // el-tree 实际派发鼠标事件，但回调签名声明为 Event；取坐标时按 MouseEvent 收窄。
  const mouse = event as MouseEvent
  contextMenu.value = {
    visible: true,
    x: mouse.clientX,
    y: mouse.clientY,
    node: data,
  }
}

function closeContextMenu() {
  contextMenu.value.visible = false
}

async function contextAction(action: string) {
  const node = contextMenu.value.node
  closeContextMenu()

  switch (action) {
    case 'rename':
      emit('rename', {
        nodeId: node.id,
        type: node.type,
        currentLabel: node.label,
      })
      break
    case 'deleteChapter':
      try {
        await ElMessageBox.confirm(
          `确定删除"${node.label}"？此操作不可撤销。`,
          '删除章节',
          { confirmButtonText: '删除', cancelButtonText: '取消', type: 'warning' }
        )
      } catch { return }
      emit('deleteChapter', { chapterNumber: node.chapterNumber })
      break
    case 'deleteVolume':
      try {
        await ElMessageBox.confirm(
          `确定删除"${node.label}"及其中所有章节？`,
          '删除卷',
          { confirmButtonText: '删除', cancelButtonText: '取消', type: 'warning' }
        )
      } catch { return }
      emit('deleteVolume', { volumeId: node.volumeId })
      break
    case 'addChapter':
      emit('addChapter', { volumeId: node.volumeId })
      break
    case 'addVolume':
      emit('addVolume')
      break
  }
}
</script>

<style scoped>
.outline-tree {
  padding: var(--sc-space-xs);
  user-select: none;
}

.tree-node {
  display: flex;
  align-items: center;
  gap: 4px;
  cursor: pointer;
  padding: 2px 0;
}

.chapter-node {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: var(--sc-font-size-caption);
  color: var(--sc-text-primary);
}

.node-done { color: var(--sc-success); }
.node-active { color: var(--sc-primary); }
.node-draft { color: var(--sc-text-disabled); }

/* 右键菜单（Teleport 到 body） */
.ot-context-menu {
  position: fixed;
  z-index: 9999;
  background: var(--sc-bg-elevated);
  border: 1px solid var(--sc-border);
  border-radius: var(--sc-radius-md);
  box-shadow: var(--sc-shadow-lg);
  padding: 4px;
  min-width: 160px;
}

.ot-menu-item {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 6px 12px;
  font-size: var(--sc-font-size-caption);
  color: var(--sc-text-primary);
  border-radius: var(--sc-radius-sm);
  cursor: pointer;
}

.ot-menu-item:hover {
  background: var(--sc-bg-hover);
}

.ot-menu-danger {
  color: var(--sc-danger);
}

.ot-menu-danger:hover {
  background: rgba(245, 108, 108, 0.1);
}
</style>
