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

  async function fetchEntities(projectId: string, filters?: { type?: string }) {
    loading.value = true
    try {
      const res = await entityApi.list(projectId, filters)
      entities.value = (res as any).data || res || []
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
      currentEntity.value = (res as any).data || res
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
      const entity = (res as any).data || res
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
