<template>
  <div class="dashboard">
    <div class="top-row">
      <el-card class="panel video-panel" shadow="never">
        <template #header>
          <div class="panel-head">
            <span class="panel-title">实时分拣画面</span>
            <div class="panel-head-right">
              <el-tag
                v-if="store.isSuperAdmin"
                :type="store.activeStreamId ? 'success' : 'warning'"
                size="small"
                effect="plain"
                class="stream-tag"
              >
                {{ streamTagText }}
              </el-tag>
              <el-radio-group v-model="camMode" size="small" @change="onModeChange">
                <el-radio-button value="camera">摄像头直连</el-radio-button>
                <el-radio-button value="device">设备上报</el-radio-button>
              </el-radio-group>
              <!-- 推送灯：三态。"已连接"之外的两种都要让人一眼看出数据可能不是新的 -->
              <el-tag :type="socketTagType" size="small" effect="dark" :title="socketHint">
                {{ socketText }}
              </el-tag>
              <!-- 板子还活着吗：超过 120 秒没收到任何上报就标红，避免"人在别处，屏上还在跑" -->
              <el-tag
                :type="deviceState.online ? 'success' : deviceState.never ? 'info' : 'danger'"
                size="small"
                effect="dark"
                class="device-tag"
                :title="deviceState.last_seen ? '最后上报：' + deviceState.last_seen + (deviceState.last_ip ? '（' + deviceState.last_ip + '）' : '') : '还没有任何设备上报'"
              >
                {{ deviceTagText }}
              </el-tag>
              <el-button text size="small" @click="reloadStream">重连画面</el-button>
            </div>
          </div>
        </template>

        <div class="video-wrap">
          <img
            v-if="streamUrl && !imageError"
            :src="streamUrl"
            class="video"
            alt="实时画面"
            @error="imageError = true"
          />
          <div v-else class="video-placeholder">
            <el-icon class="ph-icon"><VideoCamera /></el-icon>
            <p v-if="needsStreamPick">多路实时画面无法同时显示</p>
            <p v-else-if="imageError">画面加载失败，点右上角「重连画面」</p>
            <p v-else-if="camMode === 'camera' && !camStatus.running">摄像头采集未启动，点下方「启动采集」</p>
            <p v-else>暂无实时画面</p>
            <span v-if="needsStreamPick">请先在顶部选择要接入的数据流，选完这里只显示那一路的画面</span>
            <span v-else-if="camMode === 'device'">等待 OpenMV 通过 /api/device/frame 上传实时帧</span>
            <span v-else>画面只在内存里流转，不落盘；只有识别到果实才会截图存档</span>
          </div>

          <div class="video-meta">
            <span v-if="camMode === 'camera'">
              已读 {{ camStatus.frames || 0 }} 帧 · {{ camStatus.fps || 0 }} fps
            </span>
            <span v-else>最近帧：{{ lastFrameText }}</span>
            <span v-if="latest">
              最新判别：{{ latest.fruit_type }} ·
              <b :class="latest.result === 'good' ? 'ok' : 'bad'">
                {{ latest.result === 'good' ? '合格' : '不合格' }}
              </b>
            </span>
          </div>
        </div>

        <!-- 采集控制条：只在摄像头直连模式下出现 -->
        <div v-if="camMode === 'camera'" class="cam-bar">
          <div class="cam-line">
            <el-tag :type="camStatus.running ? 'success' : 'info'" size="small" effect="dark">
              {{ camStatus.running ? '采集运行中' : '采集未启动' }}
            </el-tag>
            <span v-if="camStatus.running" class="cam-text">
              {{ camStatus.width }}×{{ camStatus.height }} · {{ camStatus.source }}
            </span>
            <span v-else class="cam-text">由后端直接打开摄像头，适合没有 OpenMV 板子时演示</span>
            <span v-if="camStatus.error" class="cam-text cam-err">{{ camStatus.error }}</span>
          </div>

          <div class="cam-line">
            <el-button
              size="small"
              type="primary"
              :loading="camLoading"
              :disabled="!isAdmin || camStatus.running || needsStreamPick"
              @click="startCamera"
            >
              启动采集
            </el-button>
            <el-button
              size="small"
              :disabled="!isAdmin || !camStatus.running"
              @click="stopCamera"
            >
              停止采集
            </el-button>

            <span class="cam-sep"></span>

            <span class="cam-label">识别</span>
            <el-switch
              v-model="switches.detect"
              size="small"
              :disabled="!isAdmin || !camStatus.running"
              @change="(v) => patchSwitch('detect', v)"
            />
            <span class="cam-label">命中存图</span>
            <el-switch
              v-model="switches.snapshot"
              size="small"
              :disabled="!isAdmin || !camStatus.running"
              @change="(v) => patchSwitch('snapshot', v)"
            />
            <span class="cam-label">录像</span>
            <el-switch
              v-model="switches.record"
              size="small"
              :disabled="!isAdmin || !camStatus.running || !camStatus.video_supported"
              @change="(v) => patchSwitch('record', v)"
            />
            <span v-if="needsStreamPick" class="cam-hint">
              总管理员请先在顶部选择要接入的数据流，再启动采集
            </span>
            <span v-else-if="!isAdmin" class="cam-hint">操作员只能看，启停与开关需要管理员</span>
            <span v-else-if="!camStatus.video_supported" class="cam-hint">
              当前 opencv 写不了 mp4，录像暂不可用
            </span>
          </div>

          <div v-if="camStatus.running" class="cam-line">
            <span class="cam-text">
              命中 {{ camStatus.hits }} 次 · 存图 {{ camStatus.snapshots }} 张 · 录像 {{ camStatus.videos }} 段
            </span>
            <span class="cam-text">门槛：置信度 ≥ {{ camStatus.min_confidence }}、最小面积 {{ camStatus.min_area }} px</span>
            <span v-if="camStatus.last_hit" class="cam-text">最近命中 {{ camStatus.last_hit }}</span>
          </div>

          <div class="cam-line">
            <span class="cam-hint">
              颜色阈值是演示值，对着人脸或桌面会误判（常见是判成桃子/芒果）；要准就对着真实果实调参数页的 H/S/V
            </span>
          </div>
        </div>

        <!-- 录像文件：只存在硬盘上，库里不记录，所以这里直接扫目录 -->
        <div v-if="camMode === 'camera'" class="video-box">
          <div class="video-head">
            <span class="video-title">录像文件</span>
            <span class="cam-hint">在 backend/uploads/videos 下，删了就没了；超过清理周期的会自动删掉</span>
            <el-button size="small" text type="primary" @click="loadVideos">刷新</el-button>
          </div>

          <div v-if="!videos.length" class="cam-hint video-empty">
            还没有录像。打开上方「录像」开关，识别到果实时会自动存一段（命中前约 3 秒 + 之后 2 秒）。
          </div>

          <div v-for="v in videos" :key="v.name" class="video-row">
            <span class="video-name" :title="v.name">{{ v.name }}</span>
            <span class="video-meta">{{ v.size_text }} · {{ v.create_time }}</span>
            <el-button link type="primary" size="small" @click="playVideo(v)">播放</el-button>
            <el-button link type="danger" size="small" :disabled="!isAdmin" @click="removeVideo(v)">
              删除
            </el-button>
          </div>
        </div>
      </el-card>

      <div class="stat-col">
        <el-card v-for="item in statCards" :key="item.key" class="stat-card" shadow="never">
          <div class="stat-label">{{ item.label }}</div>
          <div class="stat-value" :style="{ color: item.color }">{{ item.value }}</div>
          <div class="stat-foot">{{ item.foot }}</div>
        </el-card>
      </div>
    </div>

    <div class="bottom-row">
      <el-card class="panel chart-panel" shadow="never">
        <template #header>
          <div class="panel-head">
            <span class="panel-title">分拣趋势与良品率</span>
            <el-tooltip
              class="stat-hint-wrap"
              content="统计接口走 1 分钟缓存：刚分拣的记录会先在页面上本地累加，最多 1 分钟后与服务端对齐，数字不会往回跳"
              placement="top"
            >
              <el-tag size="small" effect="plain" type="info" class="stat-hint">准实时</el-tag>
            </el-tooltip>
            <el-radio-group v-model="days" size="small" @change="loadStats">
              <el-radio-button :value="1">今日</el-radio-button>
              <el-radio-button :value="7">近 7 天</el-radio-button>
            </el-radio-group>
          </div>
        </template>
        <div ref="chartRef" v-loading="statsInit" class="chart"></div>
      </el-card>

      <el-card class="panel list-panel" shadow="never">
        <template #header>
          <div class="panel-head">
            <span class="panel-title">最近分拣</span>
            <el-button text size="small" @click="goRecord">查看全部</el-button>
          </div>
        </template>

        <div class="recent-list">
          <div v-for="row in recent" :key="row.id" class="recent-item">
            <div class="recent-main">
              <span class="fruit">{{ row.fruit_type }}</span>
              <el-tag
                :type="row.result === 'good' ? 'success' : 'danger'"
                size="small"
                effect="light"
              >
                {{ row.result === 'good' ? '合格' : '不合格' }}
              </el-tag>
            </div>
            <div class="recent-meta">
              <span>{{ Math.round(row.confidence * 1000) / 10 }}%</span>
              <span>{{ row.area }} px</span>
              <span>{{ shortTime(row.create_time) }}</span>
            </div>
          </div>
          <el-empty v-if="!recent.length" description="暂无分拣记录" :image-size="70" />
        </div>
      </el-card>
    </div>

    <!-- 录像预览：直接放后端 /uploads/videos 下的 mp4 -->
    <el-dialog
      v-model="videoDialog"
      :title="playing?.name || '录像预览'"
      width="720px"
      destroy-on-close
    >
      <video
        v-if="playing"
        :src="playing.fullUrl"
        controls
        autoplay
        class="video-player"
      ></video>
      <p v-if="playing" class="cam-hint video-dialog-tip">
        {{ playing.size_text }} · {{ playing.create_time }} · 打不开就说明浏览器缺 mp4 解码器，用本地播放器打开这个文件
      </p>
      <template #footer>
        <el-button @click="videoDialog = false">关闭</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { ref, computed, onMounted, onBeforeUnmount, nextTick } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { VideoCamera } from '@element-plus/icons-vue'
// 按需引入：只打用到的柱状图、折线图和几个组件，
// 避免把 echarts 全量（含地图、关系图、3D 等）打进首屏。
import * as echarts from 'echarts/core'
import { BarChart, LineChart } from 'echarts/charts'
import { TooltipComponent, LegendComponent, GridComponent, AxisPointerComponent } from 'echarts/components'
import { CanvasRenderer } from 'echarts/renderers'

echarts.use([
  BarChart,
  LineChart,
  TooltipComponent,
  LegendComponent,
  GridComponent,
  AxisPointerComponent,
  CanvasRenderer,
])
import { recordApi, deviceApi } from '../api'
import { getSocket, closeSocket, SOCKET_STATUS, getSocketStatus, onSocketStatus } from '../utils/socket'
import { useUserStore } from '../store/user'
import { API_BASE } from '../config'

const store = useUserStore()
const router = useRouter()
const isAdmin = computed(() => !!store.isAdmin)

// 总管理员跨全部流，但一路 MJPEG 画面只能显示一条流；
// 没在顶部选流时就是“总览”，此时不挂画面、也不允许起采集，避免和某条流抢摄像头。
const needsStreamPick = computed(() => !!store.isSuperAdmin && !store.activeStreamId)
const streamTagText = computed(() => {
  if (!store.isSuperAdmin) return store.streamName || ''
  if (!store.activeStreamId) return '总览：全部数据流'
  return '接入：' + (store.activeStreamName || '数据流 #' + store.activeStreamId)
})

const chartRef = ref(null)
let chart = null
let refreshTimer = null

const days = ref(1)
const summary = ref({ today_total: 0, today_good: 0, today_bad: 0, good_rate: 0 })
// 统计接口带缓存：首屏拉第一次时给图表一个骨架，之后静默刷新
const statsInit = ref(true)
const trend = ref({ labels: [], total: [], good: [], rate: [] })
const byType = ref([])

// 「快照 + 增量」合并用：记录最早一条还没被服务端快照计入的推送
let pendingAt = 0
let pendingTotal = 0
let pendingGood = 0
const recent = ref([])
const latest = ref(null)
const lastFrameAt = ref(null)
// 推送连接三态：已连接 / 重连中 / 已断开（M8）
const socketStatus = ref(getSocketStatus())
let socketUnsub = null
let socketOffTimer = null
let socketHadOffline = false
const streamUrl = ref('')
const imageError = ref(false)

// 设备在线状态：板端每推一帧或上报一条结果，后端就把时间记下来
const deviceState = ref({
  online: false,
  never: true,
  ago_text: '暂无设备上报',
  last_seen: '',
  last_ip: '',
})
let deviceTimer = null

const deviceTagText = computed(() => {
  const s = deviceState.value
  if (s.online) return '设备在线'
  if (s.never) return '暂无设备上报'
  return '设备离线 · ' + s.ago_text
})

// 摄像头直连（后端采集服务）
const camMode = ref('camera') // camera=后端直连摄像头，device=等设备端上传
const camStatus = ref({})
const camLoading = ref(false)
const switches = ref({ detect: true, snapshot: true, record: false })
let camTimer = null

// 录像文件列表（后端直接扫 uploads/videos，没有表）
const videos = ref([])
const videoDialog = ref(false)
const playing = ref(null)
let lastVideoCount = -1

const statCards = computed(() => [
  { key: 'total', label: '今日总数', value: summary.value.today_total, color: '#1f2937', foot: '今日累计上报' },
  { key: 'good', label: '合格', value: summary.value.today_good, color: '#22c55e', foot: 'result = good' },
  { key: 'bad', label: '不合格', value: summary.value.today_bad, color: '#ef4444', foot: 'result = bad' },
  { key: 'rate', label: '良品率', value: `${summary.value.good_rate}%`, color: '#1677ff', foot: '合格 / 总数' },
])

const lastFrameText = computed(() => {
  if (!lastFrameAt.value) return '—'
  const d = new Date(lastFrameAt.value)
  const pad = (n) => String(n).padStart(2, '0')
  return `${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`
})

function shortTime(value) {
  if (!value) return '—'
  return String(value).slice(5, 16)
}

function reloadStream() {
  if (!store.token) return
  // 总管理员还没选流：不挂任何画面，占位区会提示去顶部选择
  if (needsStreamPick.value) {
    streamUrl.value = ''
    imageError.value = false
    return
  }
  imageError.value = false
  // 两种画面源：
  //   /api/device/live   —— 后端自己抓的帧，全程在内存里，不落盘
  //   /api/device/stream —— 设备端（OpenMV / pc_camera_device.py）上传的帧（按流分目录）
  const path = camMode.value === 'camera' ? '/api/device/live' : '/api/device/stream'
  // 这张图是 <img src> 直接拉，不走 axios 拦截器，流参数要手动拼
  const sid = store.isSuperAdmin ? store.activeStreamId : store.userInfo?.stream_id
  const scope = sid ? `&stream_id=${sid}` : ''
  streamUrl.value = `${API_BASE}${path}?token=${encodeURIComponent(store.token)}&t=${Date.now()}${scope}`
}

function onModeChange() {
  streamUrl.value = ''
  imageError.value = false
  if (camMode.value === 'camera') pollCamera()
  else reloadStream()
}

// 采集状态：3 秒轮询一次。只有它有帧了才去接流，
// 否则会挂一个永远没画面的请求，看着像“卡住了”。
async function pollCamera() {
  // 总管理员全量视图下没有“当前那一路”，采集状态一并清空，避免显示成别流的
  if (needsStreamPick.value) {
    camStatus.value = {}
    streamUrl.value = ''
    return
  }
  try {
    const res = await deviceApi.cameraStatus()
    const s = res.data || {}
    camStatus.value = s
    switches.value = {
      detect: !!s.detect,
      snapshot: !!s.snapshot,
      record: !!s.record,
    }
    if (camMode.value === 'camera') {
      if (s.running && s.has_frame) {
        if (!streamUrl.value) reloadStream()
      } else {
        streamUrl.value = ''
      }
      // 录像段数变了就刷一次列表（默认 -1，首次也会刷）
      if (s.videos !== lastVideoCount) {
        lastVideoCount = s.videos ?? 0
        loadVideos()
      }
    }
  } catch (e) {
    // 状态查不到就保持上一次的值，等下一轮
  }
}

async function startCamera() {
  // 总管理员没选流时后端会直接拒（避免记录落进无主的流），这里先给出明确提示
  if (needsStreamPick.value) {
    ElMessage.warning('请先在顶部选择要接入的数据流，再启动采集')
    return
  }
  camLoading.value = true
  try {
    const res = await deviceApi.startCamera({
      fps: 8,
      detect: switches.value.detect,
      snapshot: switches.value.snapshot,
      record: switches.value.record,
    })
    camStatus.value = res.data || {}
    if (res.code === 0) {
      ElMessage.success('采集已启动')
      streamUrl.value = ''
      reloadStream()
    } else {
      ElMessage.error(res.msg || '启动失败')
    }
  } catch (e) {
    // 失败原因由拦截器提示
  } finally {
    camLoading.value = false
  }
}

async function stopCamera() {
  try {
    const res = await deviceApi.stopCamera()
    camStatus.value = res.data || {}
    streamUrl.value = ''
    ElMessage.success('采集已停止，摄像头已释放')
  } catch (e) {
    // 失败原因由拦截器提示
  }
}

// 三个开关互相独立：识别 / 命中存图 / 录像
async function patchSwitch(key, value) {
  try {
    const res = await deviceApi.cameraConfig({ [key]: value })
    camStatus.value = res.data || {}
    ElMessage.success(
      key === 'detect'
        ? `识别已${value ? '开启' : '关闭'}`
        : key === 'snapshot'
          ? `命中存图已${value ? '开启' : '关闭'}`
          : `录像已${value ? '开启' : '关闭'}`
    )
  } catch (e) {
    switches.value[key] = !value // 发不出去就回滚，别让界面撒谎
  }
}

// 录像文件：打开采集时才用得上，所以列表只在摄像头直连模式下显示
async function loadVideos() {
  try {
    const res = await deviceApi.videoList()
    const items = res.data?.items || []
    videos.value = items.map((v) => ({ ...v, fullUrl: `${API_BASE}${v.url}` }))
  } catch (e) {
    // 拦截器已提示，保持旧列表
  }
}

function playVideo(v) {
  playing.value = v
  videoDialog.value = true
}

async function removeVideo(v) {
  try {
    await ElMessageBox.confirm(
      `确认删除录像「${v.name}」？文件会从硬盘上直接删掉，不可恢复。`,
      '删除录像',
      { type: 'warning', confirmButtonText: '删除', cancelButtonText: '再想想' }
    )
  } catch (e) {
    return // 点了取消
  }
  try {
    await deviceApi.deleteVideo(v.name)
    ElMessage.success('已删除')
    if (playing.value?.name === v.name) {
      videoDialog.value = false
      playing.value = null
    }
    await loadVideos()
  } catch (e) {
    // 原因由拦截器提示
  }
}

async function loadStats() {
  try {
    const res = await recordApi.stats(days.value)
    const d = res.data || {}
    const snap = Number(d.snapshot_ts || 0)
    const s = { ...(d.summary || {}) }

    // 服务端快照比「最早的未计入推送」还旧 → 说明有几条还在缓存兜里，
    // 把它们补回快照上，否则每 60 秒数字会往回跳一次。
    if (snap && pendingAt && snap < pendingAt) {
      s.today_total = (s.today_total || 0) + pendingTotal
      s.today_good = (s.today_good || 0) + pendingGood
      s.today_bad = s.today_total - s.today_good
      s.good_rate = s.today_total
        ? Number(((s.today_good / s.today_total) * 100).toFixed(1))
        : 0
    } else if (snap >= pendingAt) {
      // 快照已经包含这些记录了，本地增量可以清空
      pendingAt = 0
      pendingTotal = 0
      pendingGood = 0
    }

    summary.value = s
    trend.value = d.trend || trend.value
    byType.value = d.by_type || []
    await nextTick()
    renderChart()
  } finally {
    statsInit.value = false
  }
}

async function loadRecent() {
  const res = await recordApi.list({ page: 1, page_size: 8 })
  recent.value = res.data.items || []
  if (recent.value.length) latest.value = recent.value[0]
}

function renderChart() {
  if (!chartRef.value) return
  if (!chart) chart = echarts.init(chartRef.value)

  const t = trend.value
  chart.setOption(
    {
      tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' } },
      legend: { top: 0, itemWidth: 12, itemHeight: 12 },
      grid: { left: 46, right: 46, top: 44, bottom: 28, containLabel: false },
      xAxis: {
        type: 'category',
        data: t.labels,
        axisTick: { show: false },
        axisLine: { lineStyle: { color: '#dfe8f5' } },
        axisLabel: { color: '#6b7a90' },
      },
      yAxis: [
        {
          type: 'value',
          name: '数量',
          nameTextStyle: { color: '#6b7a90' },
          axisLabel: { color: '#6b7a90' },
          splitLine: { lineStyle: { color: '#eef3fa' } },
        },
        {
          type: 'value',
          name: '良品率 %',
          min: 0,
          max: 100,
          nameTextStyle: { color: '#6b7a90' },
          axisLabel: { color: '#6b7a90', formatter: '{value}%' },
          splitLine: { show: false },
        },
      ],
      series: [
        {
          name: '分拣数量',
          type: 'bar',
          data: t.total,
          barMaxWidth: 26,
          itemStyle: { color: '#1677ff', borderRadius: [4, 4, 0, 0] },
        },
        {
          name: '良品率',
          type: 'line',
          yAxisIndex: 1,
          data: t.rate,
          smooth: true,
          symbol: 'circle',
          symbolSize: 6,
          itemStyle: { color: '#22c55e' },
          lineStyle: { width: 2, color: '#22c55e' },
        },
      ],
      animationDuration: 600,
    },
    true
  )
  chart.resize()
}

function bumpSummary(row) {
  const s = summary.value
  s.today_total += 1
  if (row.result === 'good') s.today_good += 1
  else s.today_bad += 1
  s.good_rate = s.today_total ? Number(((s.today_good / s.today_total) * 100).toFixed(1)) : 0

  // 同步记到「未计入服务端快照」的增量里，供 loadStats 合并
  if (!pendingAt) pendingAt = Date.now() / 1000
  pendingTotal += 1
  if (row.result === 'good') pendingGood += 1
}

function scheduleStatsRefresh() {
  if (refreshTimer) return
  refreshTimer = setTimeout(async () => {
    refreshTimer = null
    try {
      await loadStats()
    } catch (e) {
      // 统计数据下次再校，不打断实时推送
    }
  }, 2000)
}

// 推送是否属于“我当前正在看的流”：
//   总管理员选了流 → 只认这条流；全量视图 → 不过滤（汇总本来就该全收）
//   一级 / 二级 → 只认自己账号所属的流（设备帧是全局广播，必须靠这个挡掉别流的）
function matchesCurrentStream(payload) {
  const expected = store.isSuperAdmin ? store.activeStreamId : store.userInfo?.stream_id
  if (!expected) return true
  return !payload?.stream_id || payload.stream_id === expected
}

const socketTagType = computed(() => {
  if (socketStatus.value === SOCKET_STATUS.ONLINE) return 'success'
  if (socketStatus.value === SOCKET_STATUS.RECONNECTING) return 'warning'
  return 'info'
})

const socketText = computed(() => {
  if (socketStatus.value === SOCKET_STATUS.ONLINE) return '实时推送已连接'
  if (socketStatus.value === SOCKET_STATUS.RECONNECTING) return '推送断开，重连中…'
  return '推送未连接'
})

const socketHint = computed(() =>
  socketStatus.value === SOCKET_STATUS.ONLINE
    ? '新记录会实时出现在本页'
    : '此时页面上的数字可能不是最新的，先确认设备与网络是否正常'
)

/**
 * 掉线先不弹窗：网络抖一下通常 3 秒内自己就连回来了，弹了反而吓人。
 * 超过 5 秒还断着才提醒一次，恢复时再补一句"已恢复"。
 */
function handleSocketStatus(detail) {
  const next = detail.status
  socketStatus.value = next

  if (next === SOCKET_STATUS.ONLINE) {
    if (socketOffTimer) {
      clearTimeout(socketOffTimer)
      socketOffTimer = null
    }
    if (socketHadOffline) ElMessage.success('实时推送已恢复')
    socketHadOffline = false
    return
  }

  socketHadOffline = true
  if (socketOffTimer) return
  socketOffTimer = setTimeout(() => {
    socketOffTimer = null
    if (socketStatus.value === SOCKET_STATUS.ONLINE) return
    if (socketStatus.value === SOCKET_STATUS.OFFLINE) {
      ElMessage.error('实时推送已断开，请检查网络或重新登录')
    } else {
      ElMessage.warning('实时推送断开，正在自动重连…')
    }
  }, 5000)
}

function bindSocket() {
  const socket = getSocket()
  socketStatus.value = getSocketStatus()

  // 连接状态统一由 utils/socket.js 广播，这里只负责"变字 + 提醒"
  socketUnsub = onSocketStatus(handleSocketStatus)

  // 新分拣记录：直接插到列表头部并本地累加，再延时向服务端校正一次
  socket.on('new_record', (payload) => {
    if (!payload || !payload.id) return
    if (!matchesCurrentStream(payload)) return
    latest.value = payload
    recent.value = recent.value.filter((item) => item.id !== payload.id)
    recent.value.unshift(payload)
    if (recent.value.length > 8) recent.value.pop()
    bumpSummary(payload)
    scheduleStatsRefresh()
  })

  // 实时帧到达：更新“最近帧”时间；设备上报模式下第一次收到就启动画面
  socket.on('live_frame', (payload) => {
    if (!matchesCurrentStream(payload)) return
    lastFrameAt.value = payload?.ts || Date.now()
    if (camMode.value === 'device' && !streamUrl.value) reloadStream()
  })
}

function goRecord() {
  router.push('/record')
}

async function pollDeviceState() {
  try {
    const res = await deviceApi.status()
    if (res?.data) deviceState.value = res.data
  } catch (e) {
    // 轮询失败不弹提示，避免断网时刷屏；标签保持上一次的状态
  }
}

function onResize() {
  if (chart) chart.resize()
}

// 顶部切了数据流：把上一路留下来的画面、记录、统计全部清掉再重拉，
// 否则切过去的第一秒还能看到别条流的数字，很容易被当成“数据串了”
function onStreamChanged() {
  streamUrl.value = ''
  imageError.value = false
  latest.value = null
  recent.value = []
  lastFrameAt.value = null
  pollDeviceState()
  pollCamera()
  loadStats().catch(() => {})
  loadRecent().catch(() => {})
}

onMounted(async () => {
  bindSocket()
  window.addEventListener('resize', onResize)
  window.addEventListener('app:stream-changed', onStreamChanged)

  // 设备在线状态：进来问一次，之后 10 秒刷新（判定阈值是 120 秒，太频繁没必要）
  pollDeviceState()
  deviceTimer = setInterval(pollDeviceState, 10000)

  // 先问一次采集状态：没在跑就不再挂一个永远没画面的流
  await pollCamera()
  camTimer = setInterval(pollCamera, 3000)

  try {
    await Promise.all([loadStats(), loadRecent()])
  } catch (e) {
    // 请求失败已在拦截器提示，页面保持空态
  }
})

onBeforeUnmount(() => {
  window.removeEventListener('resize', onResize)
  window.removeEventListener('app:stream-changed', onStreamChanged)
  if (socketUnsub) {
    socketUnsub()
    socketUnsub = null
  }
  if (socketOffTimer) {
    clearTimeout(socketOffTimer)
    socketOffTimer = null
  }
  if (deviceTimer) {
    clearInterval(deviceTimer)
    deviceTimer = null
  }
  if (camTimer) {
    clearInterval(camTimer)
    camTimer = null
  }
  if (refreshTimer) {
    clearTimeout(refreshTimer)
    refreshTimer = null
  }
  if (chart) {
    chart.dispose()
    chart = null
  }
  closeSocket()
})
</script>

<style scoped>
.dashboard {
  display: flex;
  flex-direction: column;
  gap: 16px;
  height: 100%;
}

.panel {
  border-radius: 10px;
  border: 1px solid var(--app-border);
}

.panel-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}

.panel-title {
  font-weight: 600;
  font-size: 15px;
}

/* 「准实时」提示：靠右贴着今日/近 7 天切换 */
.stat-hint-wrap {
  margin-left: auto;
}

.stat-hint {
  cursor: default;
}

.panel-head-right {
  display: flex;
  align-items: center;
  gap: 10px;
}

/* 当前接入流的标签：流名可能较长，超出就省略，别把右边的控件挤走 */
.stream-tag {
  max-width: 190px;
  overflow: hidden;
}

.stream-tag :deep(.el-tag__content) {
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}

.top-row {
  display: flex;
  gap: 16px;
  align-items: stretch;
}

.video-panel {
  flex: 1 1 60%;
  min-width: 0;
}

.video-wrap {
  position: relative;
  border-radius: 8px;
  overflow: hidden;
  background: #0b1526;
}

.video {
  display: block;
  width: 100%;
  height: 360px;
  object-fit: contain;
  background: #0b1526;
}

.video-placeholder {
  height: 360px;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 8px;
  color: #8fa6c4;
}

.ph-icon {
  font-size: 42px;
  color: #33506f;
}

.video-placeholder p {
  margin: 0;
  font-size: 14px;
  color: #c7d6ea;
}

.video-placeholder span {
  font-size: 12px;
  color: #7d94b2;
}

.video-meta {
  display: flex;
  justify-content: space-between;
  gap: 12px;
  padding: 8px 12px;
  background: rgba(255, 255, 255, 0.04);
  border-top: 1px solid rgba(255, 255, 255, 0.08);
  color: #a9bcce;
  font-size: 12px;
}

.video-meta .ok {
  color: #4ade80;
}

.video-meta .bad {
  color: #f87171;
}

/* 采集控制条：与深色画面区同一套配色 */
.cam-bar {
  margin-top: 12px;
  padding: 10px 12px;
  border-radius: 8px;
  background: #f7f9fc;
  border: 1px solid var(--app-border);
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.cam-line {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}

.cam-label {
  color: var(--el-text-color-secondary);
  font-size: 12px;
}

.cam-text {
  color: var(--el-text-color-secondary);
  font-size: 12px;
}

.cam-err {
  color: #ef4444;
}

.cam-hint {
  color: #d97706;
  font-size: 12px;
}

/* 录像文件列表 */
.video-box {
  margin-top: 10px;
  padding-top: 10px;
  border-top: 1px dashed var(--app-border);
}

.video-head {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-bottom: 4px;
}

.video-title {
  font-size: 13px;
  font-weight: 600;
  color: #303133;
}

.video-empty {
  color: #909399;
  margin: 6px 0 2px;
}

.video-row {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 5px 0;
  border-bottom: 1px dashed #f2f3f5;
}

.video-name {
  flex: 1;
  min-width: 0;
  font-family: Consolas, Monaco, monospace;
  font-size: 12px;
  color: #606266;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}

.video-meta {
  font-size: 12px;
  color: #909399;
  white-space: nowrap;
}

.video-player {
  width: 100%;
  max-height: 460px;
  background: #000;
  border-radius: 4px;
}

.video-dialog-tip {
  margin: 8px 0 0;
}

.cam-sep {
  width: 1px;
  height: 16px;
  background: var(--app-border);
  margin: 0 4px;
}

.stat-col {
  flex: 0 0 280px;
  display: grid;
  grid-template-columns: 1fr 1fr;
  grid-template-rows: 1fr 1fr;
  gap: 16px;
}

.stat-card {
  border-radius: 10px;
  border: 1px solid var(--app-border);
  display: flex;
  flex-direction: column;
  justify-content: center;
}

.stat-card :deep(.el-card__body) {
  padding: 18px;
}

.stat-label {
  font-size: 13px;
  color: var(--app-text-sub);
}

.stat-value {
  font-size: 30px;
  font-weight: 700;
  line-height: 1.25;
  margin: 4px 0 2px;
}

.stat-foot {
  font-size: 12px;
  color: #98a5b8;
}

.bottom-row {
  display: flex;
  gap: 16px;
  flex: 1;
  min-height: 320px;
}

.chart-panel {
  flex: 1 1 62%;
  min-width: 0;
  display: flex;
  flex-direction: column;
}

.chart {
  width: 100%;
  height: 300px;
}

.list-panel {
  flex: 1 1 38%;
  min-width: 260px;
}

.recent-list {
  max-height: 304px;
  overflow-y: auto;
}

.recent-item {
  padding: 8px 4px;
  border-bottom: 1px dashed #e9eff8;
}

.recent-item:last-child {
  border-bottom: none;
}

.recent-main {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.fruit {
  font-weight: 600;
  color: var(--app-text);
}

.recent-meta {
  display: flex;
  gap: 14px;
  margin-top: 3px;
  font-size: 12px;
  color: #98a5b8;
}

@media (max-width: 1200px) {
  .top-row {
    flex-direction: column;
  }

  .stat-col {
    flex: none;
    grid-template-columns: repeat(4, 1fr);
    grid-template-rows: none;
  }

  .bottom-row {
    flex-direction: column;
  }
}

/* ---------- 手机适配（≤768px） ---------- */
@media (max-width: 768px) {
  /* 标题和右侧控件挤不下时换行，不要互相压 */
  .panel-head {
    flex-wrap: wrap;
    align-items: flex-start;
    gap: 8px;
  }

  .panel-head-right {
    flex-wrap: wrap;
    gap: 8px;
  }

  .top-row {
    gap: 12px;
  }

  /* 4 个统计卡在手机上排成 2×2，数值才不会被裁 */
  .stat-col {
    grid-template-columns: repeat(2, 1fr);
    gap: 10px;
  }

  .stat-card :deep(.el-card__body) {
    padding: 12px 14px;
  }

  .stat-value {
    font-size: 24px;
  }

  .bottom-row {
    gap: 12px;
    min-height: 0;
  }

  .list-panel {
    min-width: 0;
  }

  .chart {
    height: 240px;
  }

  .video {
    height: 220px;
  }

  .video-placeholder {
    height: 220px;
    padding: 0 16px;
    text-align: center;
  }

  .ph-icon {
    font-size: 32px;
  }

  .video-meta {
    flex-wrap: wrap;
    gap: 6px;
  }

  .recent-list {
    max-height: none;
  }

  .video-row {
    gap: 8px;
  }
}

@media (max-width: 480px) {
  .chart {
    height: 210px;
  }

  .video {
    height: 180px;
  }

  .video-placeholder {
    height: 180px;
  }

  .stat-value {
    font-size: 21px;
  }

  .stat-label,
  .stat-foot {
    font-size: 11px;
  }

  .recent-meta {
    gap: 10px;
  }

  .cam-text {
    width: 100%;
  }
}
</style>
