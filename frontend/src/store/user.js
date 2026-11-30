import { defineStore } from 'pinia'
import { authApi } from '../api'

function readCachedUser() {
  try {
    return JSON.parse(localStorage.getItem('userInfo') || 'null')
  } catch (e) {
    return null
  }
}

// 令牌还能不能用：解出 JWT 里的 exp，已过期就当没登录。
// 为什么需要它：之前 isLogin 只看「本地有没有 token」，令牌过期后（或后端换了签名密钥，
// 旧令牌全部作废）本地那串还躺着，路由守卫照样放行进主界面，页面里每个接口都 401，
// 用户看到的就是「明明没登录，却停在主界面」。
// 说明：签名是否正确只有后端知道，这里只管「明显过期」的情况，签名无效交给 401 兜底。
function isTokenUsable(token) {
  if (!token) return false
  const parts = token.split('.')
  if (parts.length !== 3) return false
  try {
    // JWT 用的是 base64url，atob 不认 '-' '_'，还要补齐 4 的倍数
    let b64 = parts[1].replace(/-/g, '+').replace(/_/g, '/')
    while (b64.length % 4 !== 0) b64 += '='
    const payload = JSON.parse(window.atob(b64))
    if (typeof payload.exp !== 'number') return true
    // 留 30 秒余量，避免请求飞在半路时令牌刚好过期
    return payload.exp * 1000 - 30000 > Date.now()
  } catch (e) {
    // 解析不了就别乱踢人，交给后端的 401 判定
    return true
  }
}

function readCachedToken() {
  const token = localStorage.getItem('token') || ''
  if (token && !isTokenUsable(token)) {
    // 上次留下的令牌已经过期，顺手清掉缓存，别让路由守卫误判成已登录
    localStorage.removeItem('token')
    localStorage.removeItem('userInfo')
    return ''
  }
  return token
}

export const useUserStore = defineStore('user', {
  state: () => ({
    // 先算 token 再读 userInfo：token 过期被清掉时，userInfo 也读不到
    token: readCachedToken(),
    userInfo: readCachedUser(),
  }),

  getters: {
    // 除了「有没有」，还要确认「过没过期」
    isLogin: (state) => Boolean(state.token) && isTokenUsable(state.token),
    isAdmin: (state) => state.userInfo?.role === 'admin',
    username: (state) => state.userInfo?.username || '',
    roleText: (state) => (state.userInfo?.role === 'admin' ? '管理员' : '操作员'),
  },

  actions: {
    async login(form) {
      const res = await authApi.login(form)
      this.token = res.data.token
      this.userInfo = res.data.user
      localStorage.setItem('token', this.token)
      localStorage.setItem('userInfo', JSON.stringify(this.userInfo))
      return res.data
    },

    async refreshMe() {
      const res = await authApi.me()
      this.userInfo = res.data
      localStorage.setItem('userInfo', JSON.stringify(this.userInfo))
      return res.data
    },

    async logout() {
      try {
        await authApi.logout()
      } catch (e) {
        // 令牌已失效也要清掉本地状态，不能卡在登录态
      }
      this.clear()
    },

    clear() {
      this.token = ''
      this.userInfo = null
      localStorage.removeItem('token')
      localStorage.removeItem('userInfo')
    },
  },
})
