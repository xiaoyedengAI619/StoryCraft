// Axios 实例配置
import axios from 'axios'
import type { AxiosInstance, InternalAxiosRequestConfig, AxiosResponse } from 'axios'
import axiosRetry from 'axios-retry'
import * as Sentry from '@sentry/vue'

const api: AxiosInstance = axios.create({
  baseURL: import.meta.env.VITE_API_BASE_URL || '/api/v1',
  timeout: 60000, // SSE 场景需要较长超时
})

// 请求重试：超时或 5xx 自动重试 2 次，指数退避
axiosRetry(api, {
  retries: 2,
  retryDelay: axiosRetry.exponentialDelay,
  retryCondition: (error) => {
    return error.code === 'ECONNABORTED' || (error.response?.status ?? 0) >= 500
  },
})

// 请求拦截器
api.interceptors.request.use(
  (config: InternalAxiosRequestConfig) => config,
  (error) => Promise.reject(error)
)

// 响应拦截器
api.interceptors.response.use(
  (response: AxiosResponse) => response.data,
  (error) => {
    const message = error.response?.data?.detail || error.message
    console.error('API 错误:', message)

    // 上报 5xx 到 Sentry
    const status = error.response?.status ?? 0
    if (status >= 500 && import.meta.env.PROD && import.meta.env.VITE_SENTRY_DSN) {
      Sentry.captureException(error, {
        contexts: {
          api: {
            url: error.config?.url,
            method: error.config?.method,
            status,
          },
        },
      })
    }

    return Promise.reject(new Error(message))
  }
)

// GET 请求去重：相同 url+params 的并发 GET 复用同一 Promise
const inflightGET = new Map<string, Promise<any>>()

/**
 * 去重 GET 请求 — 相同 url+params 的并发请求复用同一 Promise
 */
export function dedupedGet<T = any>(url: string, params?: Record<string, any>): Promise<T> {
  const key = `get:${url}:${params ? JSON.stringify(params) : ''}`
  const existing = inflightGET.get(key)
  if (existing) return existing as Promise<T>

  const promise = api.get(url, { params }).finally(() => {
    inflightGET.delete(key)
  })
  inflightGET.set(key, promise)
  return promise as Promise<T>
}

export default api
