import { ref, watch } from 'vue'

const THEME_KEY = 'storycraft-theme'
const isDark = ref(localStorage.getItem(THEME_KEY) !== 'light')

export function useTheme() {
  function applyTheme() {
    const html = document.documentElement
    if (isDark.value) {
      html.classList.add('dark')
    } else {
      html.classList.remove('dark')
    }
    localStorage.setItem(THEME_KEY, isDark.value ? 'dark' : 'light')
  }

  function toggleTheme() {
    isDark.value = !isDark.value
    applyTheme()
  }

  function setTheme(dark: boolean) {
    isDark.value = dark
    applyTheme()
  }

  // 初始应用
  applyTheme()

  return {
    isDark,
    toggleTheme,
    setTheme,
  }
}
