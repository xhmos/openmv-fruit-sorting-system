import { io } from 'socket.io-client'
import { SOCKET_URL } from '../config'

let socket = null

/**
 * 连接状态做成全局的（M8）。
 *
 * 为什么不是各页面自己 listen：
 *   一次断线要同时让「实时监控」的灯变色、「分拣记录」的提示条出现，
 *   如果每个页面各挂一套监听，重连成功后总有一两个页面没刷新状态。
 *   这里统一维护一份，页面订阅同一个事件就行。
 */
export const SOCKET_STATUS = {
  ONLINE: 'online', // 已连接
  RECONNECTING: 'reconnecting', // 断了，客户端正在自动重试
  OFFLINE: 'offline', // 彻底断开（鉴权被拒 / 重试用尽 / 手动关）
}

const STATUS_EVENT = 'app:socket-status'
let status = SOCKET_STATUS.OFFLINE

export function getSocketStatus() {
  return status
}

function setStatus(next, detail = {}) {
  if (status === next) return
  status = next
  window.dispatchEvent(new CustomEvent(STATUS_EVENT, { detail: { status: next, ...detail } }))
}

/**
 * 订阅状态变化，返回取消订阅的函数。
 * 只关心「变了」，不重放当前值——订阅方自己先读一次 getSocketStatus()。
 */
export function onSocketStatus(handler) {
  const listener = (event) => handler(event.detail)
  window.addEventListener(STATUS_EVENT, listener)
  return () => window.removeEventListener(STATUS_EVENT, listener)
}

/**
 * 全局只保留一个 SocketIO 连接。
 * 握手时后端要求带 JWT（socket.io 的 auth 字段），没带或失效会被直接拒绝连接。
 */
export function getSocket() {
  if (socket) return socket

  const token = localStorage.getItem('token') || ''

  socket = io(SOCKET_URL, {
    // 直接走 websocket（12-03 线上核对后改的，原因见下）：
    //   后端是 4 个 gunicorn worker，Engine.IO 的 sid 只存在于建连的那个 worker 内存里，
    //   而 polling 是一个 HTTP 长轮询序列，第二个请求很容易被内核 accept 到另一个 worker，
    //   实测 6 次握手有 4 次回 "Invalid session" —— 用户看到的就是一直"重连中"。
    //   websocket 是一条 TCP 长连接，落在哪个 worker 就一直在哪，不会再漂移。
    // tryAllTransports 保留退路：只有在 websocket 完全连不上（比如只放行 HTTP 的代理）时，
    // 才回退到 polling，至少不会整个实时推送都不可用。
    // 早期注释里担心的「websocket 握手被拒会打 500 日志」已经不成立：
    // 鉴权拒绝现在在 connect 处理器里返回 False，客户端收到的是 44 拒绝帧。
    transports: ['websocket', 'polling'],
    tryAllTransports: true,
    auth: { token },
    reconnection: true,
    reconnectionDelay: 3000,
    reconnectionDelayMax: 10000,
    timeout: 10000,
  })

  socket.on('connect', () => {
    setStatus(SOCKET_STATUS.ONLINE)
  })

  socket.on('disconnect', (reason) => {
    // 服务端主动踢（比如 token 过期）不会再自动重连，标成彻底断开，
    // 免得界面一直显示“正在重连”，实际永远不会成功
    if (reason === 'io server disconnect' || reason === 'io client disconnect') {
      setStatus(SOCKET_STATUS.OFFLINE, { reason })
      return
    }
    setStatus(SOCKET_STATUS.RECONNECTING, { reason })
  })

  socket.on('reconnect_attempt', () => {
    setStatus(SOCKET_STATUS.RECONNECTING)
  })

  socket.on('reconnect_failed', () => {
    setStatus(SOCKET_STATUS.OFFLINE, { reason: 'reconnect_failed' })
  })

  // 鉴权被拒（token 缺失/过期/账号被禁用）时不要无限重连，免得刷服务器日志。
  // 服务端拒绝时的文案是 "Connection rejected by server"，这里用正则放宽匹配。
  socket.on('connect_error', (error) => {
    const message = String((error && error.message) || '')
    if (/reject|refus|unauthor/i.test(message)) {
      setStatus(SOCKET_STATUS.OFFLINE, { reason: 'rejected' })
      socket.disconnect()
      return
    }
    setStatus(SOCKET_STATUS.RECONNECTING, { reason: 'connect_error' })
  })

  return socket
}

export function closeSocket() {
  if (!socket) return
  socket.removeAllListeners()
  socket.disconnect()
  socket = null
  status = SOCKET_STATUS.OFFLINE
}
