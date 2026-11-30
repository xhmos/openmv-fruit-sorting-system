import axios from 'axios'
import { ElMessage } from 'element-plus'
import { API_BASE } from '../config'

const request = axios.create({
  baseURL: API_BASE,
  timeout: 15000,
})

// 请求拦截：统一带上 JWT
request.interceptors.request.use((config) => {
  const token = localStorage.getItem('token')
  if (token) {
    config.headers.Authorization = `Bearer ${token}`
  }
  return config
})

// 响应拦截：统一拆包 + 统一报错 + 401 跳登录
request.interceptors.response.use(
  (response) => {
    // 文件下载（导出 Excel）不走 code 校验，把完整响应交给调用方
    if (response.config.responseType === 'blob') {
      return response
    }

    const body = response.data
    if (body && body.code !== 0) {
      ElMessage.error(body.msg || '请求失败')
      return Promise.reject(new Error(body.msg || '请求失败'))
    }
    return body
  },
  (error) => {
    const status = error.response?.status
    const body = error.response?.data
    const msg = (body && body.msg) || ''

    if (status === 401) {
      // 登录接口自己的 401 是「账号或密码错误」，不是登录过期：
      // 不清缓存、不跳转，只把后端给的原因提示出来
      if ((error.config?.url || '').includes('/api/auth/login')) {
        ElMessage.error(msg || '账号或密码错误')
        return Promise.reject(error)
      }

      localStorage.removeItem('token')
      localStorage.removeItem('userInfo')
      // 关键：只清 localStorage 是不够的。Pinia 内存里还留着旧 token，
      // 路由守卫读到的仍是「已登录」，会把刚被踢下线的用户又送回主界面，
      // 于是出现「显示未登录却停在第一个界面」。这里发事件让 store 同步清空。
      window.dispatchEvent(new CustomEvent('app:unauthorized'))

      if (!window.location.hash.startsWith('#/login')) {
        ElMessage.error(msg || '登录已过期，请重新登录')
        // 改 hash 不会重建 Pinia，但上面已经清了 store，守卫会正确停在登录页
        window.location.hash = '#/login'
      }
    } else if (status === 403) {
      ElMessage.error(msg || '没有权限执行该操作')
    } else if (status === 429) {
      ElMessage.error(msg || '操作过于频繁，请稍后再试')
    } else if (status === 400) {
      ElMessage.error(msg || '参数不合法')
    } else {
      ElMessage.error(msg || '服务异常，请稍后再试')
    }

    return Promise.reject(error)
  }
)

export default request
