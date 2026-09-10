import { defineStore } from 'pinia'
import { ref } from 'vue'
import type { Entity, EntityCreateRequest, Relationship, GraphData, CharacterStatusSummary, EntityStatus } from '@/types'
import { entityApi } from '@/api/entities'

export const useEntityStore = defineStore('entity', () => {
  const entities = ref<Entity[]>([])
  const currentEntity = ref<Entity | null>(null)
  const relationships = ref<Relationship[]>([])
  const graphData = ref<GraphData | null>(null)
  const statusSummary = ref<CharacterStatusSummary[]>([])
  const statusHistory = ref<EntityStatus[]>([])
  const loading = ref(false)
  const error = ref<string | null>(null)

  /**
   * 归一化后端实体对象。
   *
   * 后端 /entities 返回的是 `entity_type`，而前端 4 个页面（CharacterList /
   * CharacterDetail / CharacterStatusBoard / EntityGraphView，共 8 处）读的都是
   * `row.type` —— 字段名不匹配导致 `type` 恒为 undefined：
   *   - 类型列渲染成空白的 el-tag（getTypeTagType(undefined) → 'info' 且无文字）
   *   - tableRowClassName 的 `entity-row-${row.type}` 退化成 "entity-row-undefined"
   * 同时后端不返回 `statuses`，而 CharacterList 的「状态概要」列直接 v-for 它，
   * 这里一并补上空数组，避免该列永远显示 "--"。
   *
   * 在 store 层做一次归一化，四处消费点无需改动。
   */
  function normalizeEntity(raw: any): Entity {
    if (!raw || typeof raw !== 'object') return raw
    return {
      ...raw,
      entity_type: raw.entity_type ?? raw.type,
      type: raw.type ?? raw.entity_type,
      statuses: raw.statuses ?? [],
      aliases: raw.aliases ?? [],
    }
  }

  async function fetchEntities(projectId: string, filters?: { type?: string }) {
    loading.value = true
    try {
      const res = await entityApi.list(projectId, filters)
      const list = (res as any).data || res || []
      entities.value = (Array.isArray(list) ? list : []).map(normalizeEntity)
    } catch (e: any) {
      error.value = e.message
      throw e
    } finally {
      loading.value = false
    }
  }

  async function fetchEntity(projectId: string, entityId: string) {
    loading.value = true
    try {
      const res = await entityApi.get(projectId, entityId)
      currentEntity.value = normalizeEntity((res as any).data || res)
      return currentEntity.value
    } catch (e: any) {
      error.value = e.message
      throw e
    } finally {
      loading.value = false
    }
  }

  async function createEntity(projectId: string, data: EntityCreateRequest) {
    try {
      const res = await entityApi.create(projectId, data)
      const entity = normalizeEntity((res as any).data || res)
      entities.value.push(entity)
      return entity
    } catch (e: any) {
      error.value = e.message
      throw e
    }
  }

  async function updateEntity(projectId: string, entityId: string, data: any) {
    try {
      const res = await entityApi.update(projectId, entityId, data)
      const updated = (res as any).data || res
      const idx = entities.value.findIndex(e => e.entity_id === entityId)
      if (idx >= 0) entities.value[idx] = updated
      if (currentEntity.value?.entity_id === entityId) currentEntity.value = updated
      return updated
    } catch (e: any) {
      error.value = e.message
      throw e
    }
  }

  async function deleteEntity(projectId: string, entityId: string) {
    try {
      await entityApi.delete(projectId, entityId)
      entities.value = entities.value.filter(e => e.entity_id !== entityId)
    } catch (e: any) {
      error.value = e.message
      throw e
    }
  }

  async function updateStatus(projectId: string, entityId: string, data: any) {
    try {
      await entityApi.updateStatus(projectId, entityId, data)
    } catch (e: any) {
      error.value = e.message
      throw e
    }
  }

  async function lockStatus(projectId: string, entityId: string, statusId: string) {
    try {
      await entityApi.lockStatus(projectId, entityId, statusId)
    } catch (e: any) {
      error.value = e.message
      throw e
    }
  }

  async function unlockStatus(projectId: string, entityId: string, statusId: string) {
    try {
      await entityApi.unlockStatus(projectId, entityId, statusId)
    } catch (e: any) {
      error.value = e.message
      throw e
    }
  }

  async function fetchGraph(projectId: string) {
    try {
      const res = await entityApi.getGraph(projectId)
      graphData.value = (res as any).data || res
      return graphData.value
    } catch (e: any) {
      error.value = e.message
      throw e
    }
  }

  async function fetchStatusSummary(projectId: string) {
    try {
      const res = await entityApi.getStatusSummary(projectId)
      statusSummary.value = (res as any).data || res || []
    } catch (e: any) {
      error.value = e.message
      throw e
    }
  }

  async function fetchStatusHistory(projectId: string, entityId: string) {
    try {
      const res = await entityApi.getStatusHistory(projectId, entityId)
      statusHistory.value = (res as any).data || res || []
    } catch (e: any) {
      error.value = e.message
      throw e
    }
  }

  async function fetchRelationships(projectId: string) {
    try {
      const res = await entityApi.listRelationships(projectId)
      relationships.value = (res as any).data || res || []
    } catch (e: any) {
      error.value = e.message
      throw e
    }
  }

  return {
    entities, currentEntity, relationships, graphData, statusSummary, statusHistory,
    loading, error,
    fetchEntities, fetchEntity, createEntity, updateEntity, deleteEntity,
    updateStatus, lockStatus, unlockStatus, fetchGraph, fetchStatusSummary, fetchStatusHistory,
    fetchRelationships,
  }
})
