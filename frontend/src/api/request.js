import axios from 'axios'
import { ElMessage } from 'element-plus'
import { API_BASE } from '../config'

const request = axios.create({
  baseURL: API_BASE,
  timeout: 15000,
})

// 总管理员是否已经在界面上选定了“只接某一条流”。
// 这里直接读 localStorage，避免 request.js 反过来依赖 Pinia（store 内部又调 api，容易成环）。
function currentStreamScope() {
  try {
    const user = JSON.parse(localStorage.getItem('userInfo') || 'null')
    if (!user || user.role !== 'super_admin') return null
    // 一级 / 二级永远只认账号所属流，由后端保证，不需要前端传
    const raw = localStorage.getItem('activeStreamId')
    const sid = Number(raw)
    return raw && Number.isInteger(sid) && sid > 0 ? sid : null
  } catch (e) {
    return null
  }
}

// 请求拦截：统一带上 JWT，以及总管理员选定的数据流
request.interceptors.request.use((config) => {
  const token = localStorage.getItem('token')
  if (token) {
    config.headers.Authorization = `Bearer ${token}`
  }

  // skipStreamScope：数据流列表这类“选择器自己要用”的接口不能被当前选择限制，
  // 否则选中的流一旦被停用，列表都拉不出来，人就卡死在错误页里。
  if (!config.skipStreamScope) {
    const sid = currentStreamScope()
    if (sid) {
      config.params = { ...(config.params || {}), stream_id: sid }
    }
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
    } else if (status === 404 && /数据流不存在|数据流已停用/.test(msg)) {
      // 选中的流被停用 / 删除：清掉本地选择并通知界面切回总览，
      // 否则之后每个请求都 404，整站看起来像坏了
      localStorage.removeItem('activeStreamId')
      localStorage.removeItem('activeStreamName')
      window.dispatchEvent(
        new CustomEvent('app:stream-changed', { detail: { streamId: null, invalid: true } })
      )
      ElMessage.warning(msg)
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
