import request from './request'

// 认证
export const authApi = {
  login: (data) => request.post('/api/auth/login', data),
  // 注册一级管理员（同时创建独立数据流），注册即生效
  register: (data) => request.post('/api/auth/register', data),
  me: () => request.get('/api/auth/me'),
  logout: () => request.post('/api/auth/logout'),
  // 头像：FormData 里字段名必须是 file；不要手动设 Content-Type，让浏览器自己带 boundary
  uploadAvatar: (formData) => request.post('/api/auth/avatar', formData, { timeout: 30000 }),
  resetAvatar: () => request.delete('/api/auth/avatar'),
  // 自助改密码：必须带原密码，改完前端要重新登录
  changePassword: (data) => request.post('/api/auth/password', data),
}

// 数据流（租户）
export const streamApi = {
  // 总管理员：列出数据流及一级管理员、二级数量
  // skipStreamScope：这个接口本身就是给“选流”用的，不能被当前选择过滤，
  // 否则选中的流被停用后连列表都拉不出来
  // params 支持 keyword / limit / active_only：流多的时候下拉改远程搜索，
  // 不传 limit 后端默认只给 50 条（M8）
  list: (params = {}) => request.get('/api/stream/list', { params, skipStreamScope: true }),
  // 当前登录用户所属数据流
  current: () => request.get('/api/stream/current'),
}

// 分拣记录
export const recordApi = {
  list: (params) => request.get('/api/record/list', { params }),
  stats: (days = 7) => request.get('/api/record/stats', { params: { days } }),
  remove: (id) => request.delete(`/api/record/${id}`),
  batchRemove: (ids) => request.post('/api/record/batch-delete', { ids }),
  exportExcel: (params) => request.get('/api/record/export', { params, responseType: 'blob' }),
}

// 安全中心（仅管理员）：谁在尝试攻击我们、用了什么方式、试了多少次
export const securityApi = {
  // 总览：今日/周期统计、趋势、方式分布、来源 IP、最近明细
  overview: (days = 7) => request.get('/api/security/overview', { params: { days } }),
  // 明细列表：支持按方式 / 级别 / IP / 路径关键字过滤
  events: (params) => request.get('/api/security/events', { params }),
  // 配置体检：调试模式、密钥强度、设备令牌、HTTPS 等
  checklist: () => request.get('/api/security/checklist'),
  // 清理历史（默认 90 天前）
  purge: (days = 90) => request.delete('/api/security/events', { params: { days } }),
  // 整站容量上限：开放注册名额、安全事件条数上限（仅总管理员可读改）
  limits: () => request.get('/api/security/limits'),
  updateLimits: (data) => request.put('/api/security/limits', data),
  // 操作日志：自己人干了什么（改参数、删记录、重置密码），和上面的攻击事件是两个方向
  operations: (params) => request.get('/api/security/operations', { params }),
}

// 识别参数
export const settingApi = {
  list: () => request.get('/api/setting/list'),
  update: (settings) => request.put('/api/setting/update', { settings }),
}

// 用户管理（除 list 外都要求管理员）
export const userApi = {
  list: (params) => request.get('/api/user/list', { params }),
  create: (data) => request.post('/api/user/create', data),
  // 配额：总管理员返回全局默认，一级管理员返回本流已用/上限并可修改
  quota: () => request.get('/api/user/quota'),
  setQuota: (maxOperators) => request.put('/api/user/quota', { max_operators: maxOperators }),
  setStatus: (id, isActive) => request.put(`/api/user/${id}/status`, { is_active: isActive }),
  resetPassword: (id, password) => request.put(`/api/user/${id}/password`, { password }),
  setRole: (id, role) => request.put(`/api/user/${id}/role`, { role }),
  remove: (id) => request.delete(`/api/user/${id}`),
}

// 系统设备识别（摄像头 / 串口清单）与「我的设备」
export const systemApi = {
  // 扫描要起 PowerShell 枚举 PnP 设备，实测约 4 秒、机器忙时更久，
  // 所以单独把超时放宽到 60 秒，避免被 axios 默认的 15 秒掐断后报「服务异常」
  devices: (force = false) =>
    request.get('/api/system/devices', {
      params: { force: force ? 1 : 0 },
      timeout: 60000,
    }),

  // 已保存设备（增删改连要求管理员，列表只要求登录）
  // 新增/连接这两个动作会在后端触发一次设备探测（缓存没命中时等于一次扫描），同样放宽超时
  savedList: () => request.get('/api/system/saved'),
  saveDevice: (data) => request.post('/api/system/saved', data, { timeout: 60000 }),
  removeDevice: (id) => request.delete(`/api/system/saved/${id}`),
  connectDevice: (id) =>
    request.post(`/api/system/saved/${id}/connect`, null, { timeout: 60000 }),
  toggleAuto: (id, autoConnect) =>
    request.patch(`/api/system/saved/${id}`, { auto_connect: autoConnect }),

  // 探测未知设备：只测能不能连，不写库
  probe: (devType, target) =>
    request.post('/api/system/probe', { dev_type: devType, target }, { timeout: 30000 }),

  // 运行指标（M9，仅总管理员）：QPS、依赖健康、写队列积压、各流在线
  // 内部要扫 Redis 键、查依赖，比普通接口慢，单独放宽到 20 秒
  metrics: () => request.get('/api/system/metrics', { timeout: 20000 }),

  // 机械臂：先取当前登录用户的权限身份（能否扫描/连接）
  armPermission: () => request.get('/api/system/arm/permission'),
  // 扫描机械臂/控制板串口（只读枚举，不打开串口），force=true 强制重扫
  armPorts: (force = false) =>
    request.get('/api/system/arm/ports', {
      params: { force: force ? 1 : 0 },
      timeout: 60000,
    }),
}

// 机械臂动作模板（上传文本指令文件、预览步骤、删除/手动下发）
export const armTemplateApi = {
  list: () => request.get('/api/arm/templates'),
  detail: (id) => request.get(`/api/arm/templates/${id}`),
  // formData: file + name + trigger + note
  upload: (formData) =>
    request.post('/api/arm/templates', formData, { timeout: 30000 }),
  remove: (id) => request.delete(`/api/arm/templates/${id}`),
  run: (id) => request.post(`/api/arm/templates/${id}/run`, {}, { timeout: 30000 }),
}

// 摄像头采集服务（后端直连摄像头，画面只在内存里流转，不落盘）
export const deviceApi = {
  // 只是一次内存状态读取，很快
  cameraStatus: () => request.get('/api/device/camera/status'),
  // 启动要真的打开摄像头，被占用或驱动初始化慢时可能要几秒，放宽到 30 秒
  startCamera: (data = {}) =>
    request.post('/api/device/camera/start', data, { timeout: 30000 }),
  stopCamera: () => request.post('/api/device/camera/stop', {}, { timeout: 20000 }),
  // 运行中切开关：detect / snapshot / record 互相独立
  cameraConfig: (data) => request.patch('/api/device/camera/config', data),

  // 录像文件：直接扫 uploads/videos 目录，没有单独建表
  videoList: () => request.get('/api/device/videos'),
  deleteVideo: (name) => request.delete(`/api/device/videos/${encodeURIComponent(name)}`),

  // 设备在线状态（板端最后上报时间 + 是否离线），看板每 10 秒轮询一次
  status: () => request.get('/api/device/status'),
}

// 模型训练（真实图片）：上传样本、划分、训练、转 TFLite
export const trainApi = {
  // 数据集统计只是一次目录扫描，很快
  dataset: () => request.get('/api/train/dataset'),

  // 上传样本：多文件 + 类别，最大 30 张、单张 2MB，留足 60 秒
  upload: (formData) => request.post('/api/train/upload', formData, { timeout: 60000 }),

  // 划分数据集要跑一次 python 脚本，几十秒内完成，给到 180 秒
  split: () => request.post('/api/train/split', {}, { timeout: 180000 }),

  // 启动训练只是拉起子进程，接口本身秒回，真正耗时在后台
  start: (params) => request.post('/api/train/start', params, { timeout: 30000 }),

  // 状态轮询：读状态文件 + 日志尾部
  status: () => request.get('/api/train/status'),
  cancel: () => request.post('/api/train/cancel', {}, { timeout: 30000 }),

  // 量化转换
  convert: (calib = 100) =>
    request.post('/api/train/convert', { calib }, { timeout: 30000 }),

  models: () => request.get('/api/train/models'),
}
