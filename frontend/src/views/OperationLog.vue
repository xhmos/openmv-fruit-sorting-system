<template>
  <div class="op-page">
    <el-card shadow="never">
      <template #header>
        <div class="head">
          <div class="head-left">
            <span class="title">操作日志</span>
            <span class="sub">谁在什么时候对什么做了什么，和「安全中心」里外部攻击的记录是两个方向</span>
          </div>
          <div class="head-right">
            <el-select v-model="days" size="small" style="width: 104px" @change="reload">
              <el-option :value="1" label="今天" />
              <el-option :value="7" label="近 7 天" />
              <el-option :value="30" label="近 30 天" />
              <el-option :value="90" label="近 90 天" />
            </el-select>
            <el-input
              v-model="keyword"
              size="small"
              placeholder="搜操作人 / 操作 / 对象 / 详情"
              clearable
              style="width: 230px"
              @keyup.enter="reload"
              @clear="reload"
            />
            <el-button size="small" type="primary" @click="reload">查询</el-button>
          </div>
        </div>
      </template>

      <el-table
        v-loading="loading"
        :data="items"
        border
        size="small"
        empty-text="这段时间没有操作记录"
        class="op-table"
      >
        <el-table-column prop="create_time" label="时间" width="158" />
        <el-table-column prop="username" label="操作人" width="108" />
        <el-table-column prop="action" label="操作" width="128" />
        <el-table-column prop="target" label="对象" width="150" show-overflow-tooltip />
        <el-table-column prop="detail" label="详情" min-width="220" show-overflow-tooltip />
        <el-table-column prop="ip" label="来源 IP" width="128" />
      </el-table>

      <div class="pager">
        <span class="total">共 {{ total }} 条</span>
        <el-pagination
          v-model:current-page="page"
          :page-size="pageSize"
          :total="total"
          layout="prev, pager, next, jumper"
          background
          small
          @current-change="load"
        />
      </div>
    </el-card>
  </div>
</template>

<script setup>
import { ref, onMounted } from 'vue'
import { ElMessage } from 'element-plus'
import { securityApi } from '../api'

const days = ref(7)
const keyword = ref('')
const items = ref([])
const total = ref(0)
const page = ref(1)
const pageSize = ref(20)
const loading = ref(false)

async function load() {
  loading.value = true
  try {
    const res = await securityApi.operations({
      days: days.value,
      page: page.value,
      page_size: pageSize.value,
      keyword: keyword.value.trim(),
    })
    items.value = res?.data?.items || []
    total.value = res?.data?.total || 0
  } catch (e) {
    // 401 / 403 的提示由请求拦截器统一处理
    items.value = []
    total.value = 0
  } finally {
    loading.value = false
  }
}

function reload() {
  page.value = 1
  load()
}

onMounted(load)
</script>

<style scoped>
.op-page {
  padding: 4px;
}

.head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 10px;
}

.head-left .title {
  font-size: 15px;
  font-weight: 600;
  color: #10233d;
  margin-right: 10px;
}

.head-left .sub {
  font-size: 12px;
  color: #7c8ca3;
}

.head-right {
  display: flex;
  align-items: center;
  gap: 8px;
}

.pager {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-top: 14px;
}

.total {
  font-size: 12px;
  color: #7c8ca3;
}

@media (max-width: 768px) {
  .head-right {
    width: 100%;
  }

  .head-right :deep(.el-input) {
    flex: 1;
    width: auto !important;
  }
}
</style>
