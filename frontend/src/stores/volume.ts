import { defineStore } from 'pinia'
import { ref } from 'vue'
import type { Volume, BeatSheet, Timeline } from '@/types'
import { volumeApi } from '@/api/volumes'

export const useVolumeStore = defineStore('volume', () => {
  const volumes = ref<Volume[]>([])
  const currentVolume = ref<Volume | null>(null)
  const beatSheet = ref<BeatSheet | null>(null)
  const timeline = ref<Timeline | null>(null)
  const loading = ref(false)
  const error = ref<string | null>(null)

  async function fetchVolumes(projectId: string) {
    loading.value = true
    try {
      const res = await volumeApi.list(projectId)
      volumes.value = (res as any).data || res || []
    } catch (e: any) {
      error.value = e.message
      throw e
    } finally {
      loading.value = false
    }
  }

  async function fetchVolume(projectId: string, volumeId: string) {
    loading.value = true
    try {
      const res = await volumeApi.get(projectId, volumeId)
      currentVolume.value = (res as any).data || res
      return currentVolume.value
    } catch (e: any) {
      error.value = e.message
      throw e
    } finally {
      loading.value = false
    }
  }

  async function createVolume(projectId: string, data: any) {
    try {
      const res = await volumeApi.create(projectId, data)
      const volume = (res as any).data || res
      volumes.value.push(volume)
      return volume
    } catch (e: any) {
      error.value = e.message
      throw e
    }
  }

  async function updateVolume(projectId: string, volumeId: string, data: any) {
    try {
      const res = await volumeApi.update(projectId, volumeId, data)
      const updated = (res as any).data || res
      const idx = volumes.value.findIndex(v => v.volume_id === volumeId)
      if (idx >= 0) volumes.value[idx] = updated
      return updated
    } catch (e: any) {
      error.value = e.message
      throw e
    }
  }

  async function deleteVolume(projectId: string, volumeId: string) {
    try {
      await volumeApi.delete(projectId, volumeId)
      volumes.value = volumes.value.filter(v => v.volume_id !== volumeId)
    } catch (e: any) {
      error.value = e.message
      throw e
    }
  }

  async function fetchBeatSheet(projectId: string, volumeId: string) {
    try {
      const res = await volumeApi.getBeatSheet(projectId, volumeId)
      beatSheet.value = (res as any).data || res
      return beatSheet.value
    } catch (e: any) {
      error.value = e.message
    }
  }

  async function saveBeatSheet(projectId: string, volumeId: string, data: {
    core_conflict?: string; climax?: string; promise?: any;
    catalyst?: any; crisis_chain?: any[]; mid_reversal?: any;
    lowest_point?: any; payoff?: any;
  }) {
    try {
      const res = await volumeApi.saveBeatSheet(projectId, volumeId, data)
      beatSheet.value = (res as any).data || res
    } catch (e: any) {
      error.value = e.message
      throw e
    }
  }

  async function fetchTimeline(projectId: string, volumeId: string) {
    try {
      const res = await volumeApi.getTimeline(projectId, volumeId)
      timeline.value = (res as any).data || res
    } catch (e: any) {
      error.value = e.message
    }
  }

  async function saveTimeline(projectId: string, volumeId: string, data: { timeline: any[] }) {
    try {
      const res = await volumeApi.saveTimeline(projectId, volumeId, data)
      timeline.value = (res as any).data || res
    } catch (e: any) {
      error.value = e.message
      throw e
    }
  }

  return {
    volumes, currentVolume, beatSheet, timeline, loading, error,
    fetchVolumes, fetchVolume, createVolume, updateVolume, deleteVolume,
    fetchBeatSheet, saveBeatSheet, fetchTimeline, saveTimeline,
  }
})
