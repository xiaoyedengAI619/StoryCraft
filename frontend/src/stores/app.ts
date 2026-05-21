import { defineStore } from 'pinia'
import { ref, computed } from 'vue'

export const useAppStore = defineStore('app', () => {
  const sidebarCollapsed = ref(false)
  const rightPanelVisible = ref(false)
  const rightPanelContent = ref<string | null>(null)
  const currentProjectId = ref<string | null>(null)
  const breadcrumbs = ref<{ title: string; path?: string }[]>([])

  const isMobile = ref(window.innerWidth < 1024)
  const isTablet = ref(window.innerWidth >= 1024 && window.innerWidth < 1440)

  function handleResize() {
    isMobile.value = window.innerWidth < 1024
    isTablet.value = window.innerWidth >= 1024 && window.innerWidth < 1440
    if (isMobile.value) {
      sidebarCollapsed.value = true
    }
  }

  // 初始化 resize 监听
  if (typeof window !== 'undefined') {
    window.addEventListener('resize', handleResize)
    handleResize()
  }

  function toggleSidebar() {
    sidebarCollapsed.value = !sidebarCollapsed.value
  }

  function openRightPanel(content: string) {
    rightPanelVisible.value = true
    rightPanelContent.value = content
  }

  function closeRightPanel() {
    rightPanelVisible.value = false
    rightPanelContent.value = null
  }

  function setCurrentProject(projectId: string | null) {
    currentProjectId.value = projectId
  }

  function setBreadcrumbs(items: { title: string; path?: string }[]) {
    breadcrumbs.value = items
  }

  const sidebarWidth = computed(() => {
    if (isMobile.value) return 0
    if (sidebarCollapsed.value) return 60
    return 220
  })

  return {
    sidebarCollapsed,
    rightPanelVisible,
    rightPanelContent,
    currentProjectId,
    breadcrumbs,
    isMobile,
    isTablet,
    sidebarWidth,
    toggleSidebar,
    openRightPanel,
    closeRightPanel,
    setCurrentProject,
    setBreadcrumbs,
  }
})
