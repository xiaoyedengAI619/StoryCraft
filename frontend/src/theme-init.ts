/**
 * 主题初始化 — 从 index.html 内联脚本迁移出来，避免 CSP unsafe-inline
 * 在 main.ts 之前作为独立入口引入
 */
;(function () {
  const theme = localStorage.getItem('storycraft-theme')
  if (theme === 'light') {
    document.documentElement.classList.remove('dark')
  } else {
    document.documentElement.classList.add('dark')
  }
  document.body.classList.add('loaded')
})()
