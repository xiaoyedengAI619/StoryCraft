# StoryCraft Frontend - Vue 3 前端

## 🚀 技术栈

- **Vue 3** - 渐进式 JavaScript 框架
- **Vite** - 下一代前端构建工具
- **Vue Router** - 官方路由管理器
- **Pinia** - 官方状态管理库
- **Axios** - HTTP 客户端

## 📁 项目结构

```
frontend/
├── src/
│   ├── api/              # API 接口封装
│   │   └── index.js      # 统一的 API 调用
│   ├── assets/           # 静态资源
│   │   └── main.css      # 全局样式
│   ├── components/       # 可复用组件
│   ├── views/            # 页面组件
│   │   ├── ProjectList.vue       # 项目列表
│   │   ├── CreateProject.vue     # 创建项目
│   │   ├── ProjectDetail.vue     # 项目详情
│   │   ├── CharacterManage.vue   # 人物管理
│   │   ├── OutlineGenerate.vue   # 大纲生成
│   │   └── ContentWrite.vue      # 正文创作
│   ├── stores/           # Pinia 状态管理
│   │   └── project.js    # 项目状态
│   ├── router/           # 路由配置
│   │   └── index.js
│   ├── App.vue           # 根组件
│   └── main.js           # 入口文件
├── index.html            # HTML 模板
├── vite.config.js        # Vite 配置
└── package.json          # 依赖配置
```

## 🎯 核心功能

### 1. 项目管理
- ✅ 创建项目（题材选择、标签配置）
- ✅ 项目列表展示
- ✅ 项目详情查看
- ⏳ 项目编辑和删除

### 2. 人物管理
- ⏳ 创建人物
- ⏳ 人物列表
- ⏳ 人物关系图谱
- ⏳ 语义搜索人物

### 3. 内容生成
- ⏳ 大纲生成
- ⏳ 细纲生成
- ⏳ 章纲生成
- ⏳ 正文流式生成

## 🛠️ 开发指南

### 安装依赖
```bash
cd frontend
npm install
```

### 启动开发服务器
```bash
npm run dev
```

访问 `http://localhost:5173`

### 构建生产版本
```bash
npm run build
```

### 预览生产版本
```bash
npm run preview
```

## 📚 技术要点

### 1. Vue 3 Composition API

使用 `<script setup>` 语法糖：

```vue
<script setup>
import { ref, onMounted } from 'vue'

const count = ref(0)

onMounted(() => {
  console.log('组件已挂载')
})
</script>
```

**面试考点：**
- Composition API vs Options API 的区别
- `ref` vs `reactive` 的使用场景
- 生命周期钩子的变化

### 2. Pinia 状态管理

```javascript
export const useProjectStore = defineStore('project', () => {
  const currentProject = ref(null)

  async function fetchProject(id) {
    // 异步操作
  }

  return { currentProject, fetchProject }
})
```

**面试考点：**
- Pinia vs Vuex 的优势
- 为什么选择 Pinia
- 状态管理的最佳实践

### 3. Vue Router

```javascript
const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', component: ProjectList },
    { path: '/project/:id', component: ProjectDetail }
  ]
})
```

**面试考点：**
- 路由模式（Hash vs History）
- 路由守卫的使用
- 动态路由参数

### 4. Axios 封装

```javascript
const api = axios.create({
  baseURL: '/api/v1',
  timeout: 30000
})

// 请求拦截器
api.interceptors.request.use(config => {
  // 添加 token
  return config
})

// 响应拦截器
api.interceptors.response.use(
  response => response.data,
  error => Promise.reject(error)
)
```

**面试考点：**
- 拦截器的作用
- 如何处理请求错误
- 如何实现请求重试

### 5. 流式响应处理

```javascript
async function generateContentStream(data, onChunk) {
  const response = await fetch('/api/v1/generate/content/stream', {
    method: 'POST',
    body: JSON.stringify(data)
  })

  const reader = response.body.getReader()
  const decoder = new TextDecoder()

  while (true) {
    const { done, value } = await reader.read()
    if (done) break

    const chunk = decoder.decode(value)
    onChunk(chunk)  // 实时回调
  }
}
```

**面试考点：**
- Stream API 的使用
- 如何实现实时更新
- 用户体验优化

## 🎨 样式设计

### 设计系统

- **主色调**: `#667eea` (紫色)
- **辅助色**: `#764ba2` (深紫)
- **背景色**: `#f5f7fa` (浅灰)
- **卡片阴影**: `0 2px 10px rgba(0, 0, 0, 0.1)`
- **圆角**: `12px`

### 响应式设计

```css
@media (max-width: 768px) {
  .grid-2, .grid-3 {
    grid-template-columns: 1fr;
  }
}
```

## 🔧 配置说明

### Vite 代理配置

```javascript
export default defineConfig({
  server: {
    proxy: {
      '/api': {
        target: 'http://localhost:8000',
        changeOrigin: true
      }
    }
  }
})
```

**作用：**
- 解决开发环境跨域问题
- 前端 5173 端口代理到后端 8000 端口

## 📝 面试准备

### Q: 为什么选择 Vue 3 而不是 React？

A:
1. **学习曲线平缓**：模板语法更接近 HTML
2. **性能优秀**：Composition API + Proxy 响应式
3. **生态完善**：Vue Router + Pinia 官方支持
4. **项目规模适中**：Vue 更适合中小型项目

### Q: Composition API 的优势？

A:
1. **更好的逻辑复用**：通过 composables 复用逻辑
2. **更好的类型推导**：TypeScript 支持更好
3. **更灵活的代码组织**：按功能而非选项组织
4. **更小的打包体积**：Tree-shaking 友好

### Q: 为什么用 Pinia 而不是 Vuex？

A:
1. **更简单的 API**：没有 mutations，直接修改 state
2. **更好的 TypeScript 支持**：完全类型安全
3. **模块化**：每个 store 独立，不需要嵌套
4. **官方推荐**：Vue 3 官方推荐的状态管理方案

### Q: 如何优化 Vue 应用性能？

A:
1. **懒加载路由**：`component: () => import('./View.vue')`
2. **v-show vs v-if**：频繁切换用 v-show
3. **computed 缓存**：避免重复计算
4. **虚拟滚动**：长列表使用虚拟滚动
5. **代码分割**：按需加载组件

## 🚧 待实现功能

- [ ] 人物管理完整功能
- [ ] 大纲生成界面
- [ ] 细纲和章纲生成
- [ ] 正文流式生成界面
- [ ] 人物关系图谱可视化
- [ ] 项目导出功能
- [ ] 用户认证和权限
- [ ] 暗黑模式

## 📖 学习资源

- [Vue 3 官方文档](https://cn.vuejs.org/)
- [Vite 官方文档](https://cn.vitejs.dev/)
- [Pinia 官方文档](https://pinia.vuejs.org/zh/)
- [Vue Router 官方文档](https://router.vuejs.org/zh/)

## 📄 License

MIT License
