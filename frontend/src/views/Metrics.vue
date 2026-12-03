<template>
  <div class="page">
    <!-- ---------- 顶部：窗口说明 + 四个核心数字 ---------- -->
    <el-card shadow="never" class="card">
      <div class="toolbar">
        <div class="toolbar-left">
          <span class="section-title">运行指标</span>
          <el-tag size="small" type="info" effect="plain">
            最近 1 分钟 · {{ workers }} 个 worker 汇总
          </el-tag>
          <el-tag v-if="req.source === 'memory'" size="small" type="warning" effect="plain">
            未启用 Redis，仅本进程
          </el-tag>
        </div>
        <div class="toolbar-right">
          <span class="updated">{{ updated || '——' }}</span>
          <el-switch v-model="auto" size="small" active-text="每 5 秒刷新" />
          <el-button size="small" :loading="loading" @click="reload">
            <el-icon class="btn-icon"><Refresh /></el-icon>刷新
          </el-button>
        </div>
      </div>

      <div class="stat-grid">
        <div class="stat">
          <div class="stat-label">QPS</div>
          <div class="stat-value">{{ req.qps }}<span class="unit">req/s</span></div>
          <div class="stat-sub">1 分钟内共 {{ req.total }} 个请求</div>
        </div>
        <div class="stat">
          <div class="stat-label">平均耗时</div>
          <div class="stat-value">{{ req.avg_ms }}<span class="unit">ms</span></div>
          <div class="stat-sub">慢请求（≥300ms）{{ req.slow }} 次</div>
        </div>
        <div class="stat">
          <div class="stat-label">错误数</div>
          <div class="stat-value" :class="{ danger: req.errors > 0 }">
            {{ req.errors }}<span class="unit">次</span>
          </div>
          <div class="stat-sub">HTTP 5xx，1 分钟内</div>
        </div>
        <div class="stat">
          <div class="stat-label">在线数据流</div>
          <div class="stat-value">{{ streams.online }}<span class="unit">/ {{ streams.total }}</span></div>
          <div class="stat-sub">有上报记录 {{ streams.active }} 条，超时 {{ offlineSeconds }} 秒算离线</div>
        </div>
      </div>
    </el-card>

    <!-- ---------- 依赖与队列 ---------- -->
    <el-card shadow="never" class="card">
      <div class="toolbar">
        <span class="section-title">依赖与写队列</span>
      </div>
      <div class="health-grid">
        <div class="health" :class="db.ok ? 'ok' : 'bad'">
          <div class="health-name">数据库</div>
          <div class="health-value">{{ db.ok ? '正常' : '不可用' }}</div>
          <div class="health-sub">{{ db.ok ? db.latency_ms + ' ms（SELECT 1）' : (db.error || '') }}</div>
        </div>
        <div class="health" :class="redis.ok ? 'ok' : 'bad'">
          <div class="health-name">Redis</div>
          <div class="health-value">{{ redis.ok ? '正常' : '不可用' }}</div>
          <div class="health-sub">
            {{ redis.ok ? (redis.mode === 'redis' ? redis.latency_ms + ' ms（PING）' : '未配置，走进程内') : (redis.error || '') }}
          </div>
        </div>
        <div class="health" :class="pending.total > 0 ? 'warn' : 'ok'">
          <div class="health-name">写队列积压</div>
          <div class="health-value">{{ pending.total }}<span class="unit">条</span></div>
          <div class="health-sub">
            {{ pending.processes }} 个进程上报 · 每批 {{ write.batch_size }} 条 / {{ write.batch_ms }} ms
          </div>
        </div>
        <div class="health" :class="write.failed_batches > 0 ? 'warn' : 'ok'">
          <div class="health-name">失败批次</div>
          <div class="health-value">{{ write.failed_batches }}<span class="unit">批</span></div>
          <div class="health-sub">落盘待重放，自动重试</div>
        </div>
      </div>

      <div class="server-line">
        <span>进程 PID {{ server.pid }}</span>
        <span>启动于 {{ server.started_at }}</span>
        <span>已运行 {{ uptimeText }}</span>
        <span v-if="req.note">{{ req.note }}</span>
      </div>
    </el-card>

    <!-- ---------- 各流在线情况 ---------- -->
    <el-card shadow="never" class="card">
      <div class="toolbar">
        <div class="toolbar-left">
          <span class="section-title">各流在线情况</span>
          <el-tag size="small" effect="plain" type="info">
            只列最近有上报的流，最多 30 条
          </el-tag>
          <el-tag v-if="streams.truncated" size="small" type="warning" effect="plain">
            键数过多已截断（上限 2000）
          </el-tag>
        </div>
      </div>

      <el-table :data="streams.items" size="small" empty-text="最近 3 分钟内没有任何设备上报">
        <el-table-column prop="stream_id" label="流 ID" width="90" />
        <el-table-column label="流名称" min-width="160">
          <template #default="{ row }">{{ row.name || '——' }}</template>
        </el-table-column>
        <el-table-column label="状态" width="90">
          <template #default="{ row }">
            <el-tag :type="row.online ? 'success' : 'info'" size="small" effect="plain">
              {{ row.online ? '在线' : '离线' }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="最近上报" width="130">
          <template #default="{ row }">
            {{ row.last_seen_seconds === null ? '从未' : row.last_seen_seconds + ' 秒前' }}
          </template>
        </el-table-column>
        <el-table-column prop="report_total" label="累计上报" width="110" />
        <el-table-column label="来源 IP" min-width="130">
          <template #default="{ row }">{{ row.last_ip || '——' }}</template>
        </el-table-column>
      </el-table>
    </el-card>

    <!-- ---------- 原始数据：出问题时给运维看 ---------- -->
    <el-card shadow="never" class="card">
      <el-collapse>
        <el-collapse-item title="原始 JSON（排障用）" name="raw">
          <pre class="raw">{{ rawText }}</pre>
        </el-collapse-item>
      </el-collapse>
    </el-card>
  </div>
</template>

<script setup>
import { ref, computed, onMounted, onBeforeUnmount, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { Refresh } from '@element-plus/icons-vue'
import { systemApi } from '../api'

const loading = ref(false)
const auto = ref(true)
const updated = ref('')
const data = ref(null)
let timer = null

const EMPTY = {
  requests: { total: 0, qps: 0, errors: 0, slow: 0, avg_ms: 0, source: 'redis', note: '' },
  db: { ok: false, latency_ms: null },
  redis: { ok: false, mode: 'memory', latency_ms: null },
  write: { pending: { total: 0, processes: 1, source: 'memory' }, failed_batches: 0, batch_size: 0, batch_ms: 0 },
  streams: { total: 0, active: 0, online: 0, truncated: false, items: [] },
  server: { pid: 0, started_at: '', uptime_seconds: 0 },
  device_offline_seconds: 120,
}

const req = computed(() => (data.value?.requests) || EMPTY.requests)
const db = computed(() => (data.value?.db) || EMPTY.db)
const redis = computed(() => (data.value?.redis) || EMPTY.redis)
const write = computed(() => (data.value?.write) || EMPTY.write)
const pending = computed(() => write.value.pending || EMPTY.write.pending)
const streams = computed(() => (data.value?.streams) || EMPTY.streams)
const server = computed(() => (data.value?.server) || EMPTY.server)
const offlineSeconds = computed(() => data.value?.device_offline_seconds || EMPTY.device_offline_seconds)
const workers = computed(() => server.value.workers || 1)
const rawText = computed(() => (data.value ? JSON.stringify(data.value, null, 2) : ''))

const uptimeText = computed(() => {
  const s = server.value.uptime_seconds || 0
  if (s < 60) return s + ' 秒'
  if (s < 3600) return Math.floor(s / 60) + ' 分钟'
  if (s < 86400) return Math.floor(s / 3600) + ' 小时 ' + Math.floor((s % 3600) / 60) + ' 分钟'
  return Math.floor(s / 86400) + ' 天 ' + Math.floor((s % 86400) / 3600) + ' 小时'
})

async function reload() {
  loading.value = true
  try {
    const resp = await systemApi.metrics()
    data.value = resp.data.data || {}
    updated.value = new Date().toLocaleTimeString('zh-CN', { hour12: false })
  } catch (err) {
    ElMessage.error(err?.response?.data?.msg || '读取运行指标失败')
  } finally {
    loading.value = false
  }
}

function stopTimer() {
  if (timer) {
    clearInterval(timer)
    timer = null
  }
}

function startTimer() {
  stopTimer()
  if (auto.value) timer = setInterval(reload, 5000)
}

watch(auto, () => {
  startTimer()
  if (auto.value) reload()
})

onMounted(() => {
  reload()
  startTimer()
})

onBeforeUnmount(stopTimer)
</script>

<style scoped>
.page {
  display: flex;
  flex-direction: column;
  gap: 14px;
  padding: 4px 2px 12px;
}

.card {
  border-radius: 10px;
}

.toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 14px;
  flex-wrap: wrap;
}

.toolbar-left {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}

.toolbar-right {
  display: flex;
  align-items: center;
  gap: 12px;
}

.section-title {
  font-size: 16px;
  font-weight: 700;
  color: #1f3a5f;
  letter-spacing: 0.4px;
}

.updated {
  font-size: 12px;
  color: #8a94a6;
  font-variant-numeric: tabular-nums;
}

.btn-icon {
  margin-right: 2px;
}

.stat-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 12px;
}

.stat {
  padding: 14px 16px;
  border-radius: 10px;
  background: linear-gradient(180deg, #f7faff 0%, #eef4fd 100%);
  border: 1px solid #e2ecfa;
}

.stat-label {
  font-size: 12px;
  color: #6b7a90;
  margin-bottom: 8px;
}

.stat-value {
  font-size: 26px;
  font-weight: 700;
  color: #1f3a5f;
  line-height: 1.1;
  font-variant-numeric: tabular-nums;
}

.stat-value.danger {
  color: #d0442c;
}

.unit {
  font-size: 12px;
  font-weight: 400;
  color: #8a94a6;
  margin-left: 4px;
}

.stat-sub {
  margin-top: 8px;
  font-size: 12px;
  color: #8a94a6;
}

.health-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 12px;
}

.health {
  padding: 12px 14px;
  border-radius: 10px;
  border: 1px solid #e6ebf3;
  background: #fbfcfe;
}

.health.ok {
  border-color: #d8ecdf;
  background: #f4fbf6;
}

.health.warn {
  border-color: #fbe3c4;
  background: #fffaf1;
}

.health.bad {
  border-color: #f7d5cf;
  background: #fff5f3;
}

.health-name {
  font-size: 12px;
  color: #6b7a90;
}

.health-value {
  font-size: 20px;
  font-weight: 700;
  color: #1f3a5f;
  margin: 4px 0 6px;
}

.health.ok .health-value {
  color: #2b7a4b;
}

.health.warn .health-value {
  color: #b8791c;
}

.health.bad .health-value {
  color: #c8402a;
}

.health-sub {
  font-size: 12px;
  color: #8a94a6;
  word-break: break-all;
}

.server-line {
  margin-top: 12px;
  display: flex;
  gap: 18px;
  flex-wrap: wrap;
  font-size: 12px;
  color: #8a94a6;
}

.raw {
  margin: 0;
  max-height: 340px;
  overflow: auto;
  font-size: 12px;
  line-height: 1.5;
  color: #33455c;
  background: #f7f9fc;
  border-radius: 8px;
  padding: 12px;
}

@media (max-width: 900px) {
  .stat-grid,
  .health-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
</style>
