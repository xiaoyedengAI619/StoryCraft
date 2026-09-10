import { createRouter, createWebHistory } from 'vue-router'
import type { RouteRecordRaw } from 'vue-router'
import { useAppStore } from '@/stores/app'

const routes: RouteRecordRaw[] = [
  {
    path: '/',
    name: 'Dashboard',
    component: () => import('@/views/AppDashboard.vue'),
    meta: { title: '项目总览' },
  },
  {
    path: '/project/new',
    name: 'ProjectCreate',
    component: () => import('@/views/ProjectCreateWizard.vue'),
    meta: { title: '创建项目' },
  },
  {
    path: '/project/:id',
    name: 'ProjectHub',
    component: () => import('@/views/ProjectHub.vue'),
    meta: { title: '项目总览' },
  },
  {
    path: '/project/:id/settings',
    name: 'ProjectSettings',
    component: () => import('@/views/ProjectSettings.vue'),
    meta: { title: '项目设置' },
  },
  {
    path: '/project/:id/definition',
    name: 'ProjectDefinition',
    component: () => import('@/views/ProjectDefinitionEditor.vue'),
    meta: { title: '项目定义' },
  },
  {
    path: '/project/:id/world',
    name: 'WorldSetting',
    component: () => import('@/views/WorldSettingEditor.vue'),
    meta: { title: '世界观设定' },
  },
  {
    path: '/project/:id/characters',
    name: 'CharacterList',
    component: () => import('@/views/CharacterList.vue'),
    meta: { title: '角色管理' },
  },
  {
    path: '/project/:id/characters/:cid',
    name: 'CharacterDetail',
    component: () => import('@/views/CharacterDetail.vue'),
    meta: { title: '角色详情' },
  },
  {
    path: '/project/:id/characters/status-board',
    name: 'CharacterStatusBoard',
    component: () => import('@/views/CharacterStatusBoard.vue'),
    meta: { title: '角色状态总览' },
  },
  {
    path: '/project/:id/characters/graph',
    name: 'EntityGraph',
    component: () => import('@/views/EntityGraphView.vue'),
    meta: { title: '实体关系图' },
  },
  {
    path: '/project/:id/outline',
    name: 'OutlineWorkspace',
    component: () => import('@/views/OutlineWorkspace.vue'),
    meta: { title: '大纲' },
  },
  {
    path: '/project/:id/detailed-outline',
    name: 'DetailedOutline',
    component: () => import('@/views/DetailedOutlineView.vue'),
    meta: { title: '细纲' },
  },
  {
    path: '/project/:id/chapter-outline',
    name: 'ChapterOutline',
    component: () => import('@/views/ChapterOutlineView.vue'),
    meta: { title: '章纲' },
  },
  {
    path: '/project/:id/chapter-outline/:chapterNum',
    name: 'ChapterOutlineChapter',
    component: () => import('@/views/ChapterOutlineView.vue'),
    meta: { title: '章纲' },
  },
  {
    path: '/project/:id/volumes',
    name: 'VolumeManager',
    component: () => import('@/views/VolumeManager.vue'),
    meta: { title: '分卷管理' },
  },
  {
    path: '/project/:id/volumes/:vid',
    name: 'VolumeDetail',
    component: () => import('@/views/VolumeDetail.vue'),
    meta: { title: '分卷详情' },
  },
  {
    path: '/project/:id/write',
    name: 'WritingWorkspace',
    component: () => import('@/views/WritingWorkspace.vue'),
    meta: { title: '写作工作区' },
  },
  {
    path: '/project/:id/write/:chapterNum',
    name: 'WritingWorkspaceChapter',
    component: () => import('@/views/WritingWorkspace.vue'),
    meta: { title: '写作工作区' },
  },
  {
    path: '/project/:id/review',
    name: 'ChapterReview',
    component: () => import('@/views/ChapterReviewView.vue'),
    meta: { title: '章节审查' },
  },
  {
    path: '/project/:id/diagnostics',
    name: 'DiagnosticsDashboard',
    component: () => import('@/views/DiagnosticsDashboard.vue'),
    meta: { title: '诊断面板' },
  },
  {
    path: '/project/:id/foreshadowing',
    name: 'ForeshadowingTracker',
    component: () => import('@/views/ForeshadowingTracker.vue'),
    meta: { title: '伏笔追踪' },
  },
  {
    path: '/project/:id/strands',
    name: 'StrandPanel',
    component: () => import('@/views/StrandPanel.vue'),
    meta: { title: '支线管理' },
  },
  {
    path: '/project/:id/trends',
    name: 'TrendsDashboard',
    component: () => import('@/views/TrendsDashboard.vue'),
    meta: { title: '趋势分析' },
  },
  {
    path: '/project/:id/rhythm',
    name: 'RhythmPlanner',
    component: () => import('@/views/RhythmPlanner.vue'),
    meta: { title: '节奏规划' },
  },
  {
    path: '/project/:id/pipeline',
    name: 'PipelineGraph',
    component: () => import('@/views/PipelineGraphDebug.vue'),
    meta: { title: '管道调试' },
  },
  {
    path: '/project/:id/conversations',
    name: 'ConversationList',
    component: () => import('@/views/ConversationList.vue'),
    meta: { title: '对话历史' },
  },
  {
    path: '/project/:id/conversations/:sid',
    name: 'ConversationChat',
    component: () => import('@/views/ConversationChat.vue'),
    meta: { title: 'AI 创作讨论' },
  },
]

const router = createRouter({
  history: createWebHistory(),
  routes,
})

// 自动设置 currentProjectId（确保侧边栏项目导航始终可见）
router.beforeEach((to) => {
  const id = to.params.id as string
  if (id) {
    const appStore = useAppStore()
    if (appStore.currentProjectId !== id) {
      appStore.setCurrentProject(id)
    }
  }
})

// 自动设置页面标题
router.afterEach((to) => {
  document.title = to.meta.title ? `${to.meta.title} - StoryCraft` : 'StoryCraft'
})

export default router
