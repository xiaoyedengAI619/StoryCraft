import { defineStore } from 'pinia'
import { ref } from 'vue'
import type { Project, ProjectCreateRequest } from '@/types'
import { projectApi } from '@/api/projects'

/** 将后端 ProjectResponse 映射为前端 Project 类型 */
function mapToProject(item: any): Project {
  const p = item.project || item
  const cfg = p.config || {}
  return {
    project_id: p.project_id || item.project_id,
    title: p.title || '',
    genre: cfg.genre || '',
    status: p.status || 'created',
    current_chapter: item.current_chapter ?? 0,
    total_chapters: item.chapter_count ?? 0,
    target_word_count: cfg.target_word_count ?? 0,
    created_at: p.created_at || '',
    updated_at: p.updated_at || '',
    description: p.description || '',
    tags: cfg.plot_tags || [],
    // config 原始字段
    time_setting: cfg.time_setting || '',
    world_setting: cfg.world_setting || '',
    custom_rules: cfg.custom_rules || '',
    temperature: cfg.temperature ?? 0.8,
    max_tokens: cfg.max_tokens ?? 2000,
    emotion_tags: cfg.emotion_tags || [],
  }
}

export const useProjectStore = defineStore('project', () => {
  const currentProject = ref<Project | null>(null)
  const projects = ref<Project[]>([])
  const loading = ref(false)
  const error = ref<string | null>(null)

  async function fetchProjects() {
    loading.value = true
    error.value = null
    try {
      const res = await projectApi.list()
      const raw = (res as any).data
      projects.value = Array.isArray(raw) ? raw.map(mapToProject) : []
    } catch (e: any) {
      error.value = e?.message || '加载失败'
      throw e
    } finally {
      loading.value = false
    }
  }

  async function createProject(data: ProjectCreateRequest) {
    loading.value = true
    error.value = null
    try {
      const res = await projectApi.create(data)
      const raw = (res as any).data
      if (!raw) throw new Error('创建失败')
      const project = mapToProject(raw)
      projects.value.unshift(project)
      return project
    } catch (e: any) {
      error.value = e?.message || '创建失败'
      throw e
    } finally {
      loading.value = false
    }
  }

  async function fetchProject(projectId: string) {
    loading.value = true
    error.value = null
    try {
      const res = await projectApi.get(projectId)
      const raw = (res as any).data
      if (!raw) throw new Error('项目不存在')
      currentProject.value = mapToProject(raw)
      return currentProject.value
    } catch (e: any) {
      error.value = e?.message || '加载失败'
      throw e
    } finally {
      loading.value = false
    }
  }

  async function updateProject(projectId: string, data: any) {
    try {
      await projectApi.update(projectId, data)
      // 重新 fetch 获取最新数据（后端返回的 ProjectResponse 需要完整映射）
      if (currentProject.value?.project_id === projectId) {
        await fetchProject(projectId)
      }
      return currentProject.value
    } catch (e: any) {
      error.value = e.message
      throw e
    }
  }

  async function updateStatus(projectId: string, status: string) {
    try {
      await projectApi.updateStatus(projectId, status)
      if (currentProject.value?.project_id === projectId) {
        currentProject.value = { ...currentProject.value, status: status as any }
      }
    } catch (e: any) {
      error.value = e.message
      throw e
    }
  }

  async function deleteProject(projectId: string) {
    try {
      await projectApi.delete(projectId)
      projects.value = projects.value.filter(p => p.project_id !== projectId)
      if (currentProject.value?.project_id === projectId) {
        currentProject.value = null
      }
    } catch (e: any) {
      error.value = e.message
      throw e
    }
  }

  return {
    currentProject,
    projects,
    loading,
    error,
    fetchProjects,
    createProject,
    fetchProject,
    updateProject,
    updateStatus,
    deleteProject,
  }
})
