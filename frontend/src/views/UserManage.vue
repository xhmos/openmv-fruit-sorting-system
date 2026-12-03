<template>
  <div class="page">
    <el-card shadow="never" class="card">
      <div class="toolbar">
        <el-input
          v-model="keyword"
          placeholder="按用户名搜索"
          clearable
          style="width: 220px"
          @keyup.enter="search"
          @clear="search"
        >
          <template #prefix>
            <el-icon><Search /></el-icon>
          </template>
        </el-input>
        <el-button type="primary" @click="search">查询</el-button>
        <el-button @click="reset">重置</el-button>

        <div class="toolbar-right">
          <el-tag v-if="store.isGroupAdmin" type="info" effect="light" class="count-tag">
            二级账号 {{ quota.used }} / {{ quota.limit || '不限' }}
          </el-tag>
          <el-button
            v-if="store.isGroupAdmin"
            link
            type="primary"
            @click="openQuota"
          >
            调整上限
          </el-button>
          <el-button type="primary" @click="openCreate">
            <el-icon class="btn-icon"><Plus /></el-icon>
            {{ store.isSuperAdmin ? '新增用户' : '新增二级操作员' }}
          </el-button>
        </div>
      </div>
    </el-card>

    <el-card shadow="never" class="card table-card">
      <el-table v-loading="loading" :data="rows" border stripe row-key="id">
        <el-table-column prop="id" label="ID" width="72" />
        <el-table-column prop="username" label="用户名" min-width="140" />
        <!-- 总管理员可见所属数据流；一级只看本流，无需此列 -->
        <el-table-column v-if="store.isSuperAdmin" prop="stream_name" label="数据流" min-width="140">
          <template #default="{ row }">{{ row.stream_name || '—' }}</template>
        </el-table-column>
        <el-table-column label="角色" width="130">
          <template #default="{ row }">
            <!-- 仅总管理员可调整角色；一级视图固定为操作员 -->
            <el-select
              v-if="store.isSuperAdmin && row.role !== 'super_admin'"
              v-model="row.role"
              size="small"
              :disabled="row.id === myId"
              @change="(value) => changeRole(row, value)"
            >
              <el-option label="一级管理员" value="group_admin" />
              <el-option label="操作员" value="operator" />
            </el-select>
            <el-tag v-else :type="roleTagType(row.role)" size="small" effect="light">
              {{ roleLabel(row.role) }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="状态" width="120">
          <template #default="{ row }">
            <el-switch
              v-model="row.is_active"
              :disabled="row.id === myId || row.role === 'super_admin'"
              active-text="启用"
              inactive-text="禁用"
              inline-prompt
              @change="(value) => toggleStatus(row, value)"
            />
          </template>
        </el-table-column>
        <el-table-column prop="create_time" label="创建时间" min-width="165" />
        <el-table-column label="操作" width="180" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" @click="openReset(row)">重置密码</el-button>
            <el-button
              link
              type="danger"
              :disabled="row.id === myId || row.role === 'super_admin'"
              @click="removeRow(row)"
            >
              删除
            </el-button>
          </template>
        </el-table-column>
      </el-table>

      <div class="pager">
        <el-pagination
          v-model:current-page="page"
          v-model:page-size="pageSize"
          :total="total"
          :page-sizes="[10, 20, 50]"
          layout="total, sizes, prev, pager, next"
          background
          @current-change="load"
          @size-change="onSizeChange"
        />
      </div>
    </el-card>

    <!-- 新增用户 -->
    <el-dialog v-model="createVisible" :title="dialogTitle" width="440px" @closed="resetCreateForm">
      <el-form ref="createRef" :model="createForm" :rules="createRules" label-width="92px">
        <el-form-item label="用户名" prop="username">
          <el-input v-model="createForm.username" placeholder="3~20 位字母、数字或下划线" />
        </el-form-item>
        <el-form-item v-if="store.isSuperAdmin" label="数据流" prop="stream_id">
          <el-select
            v-model="createForm.stream_id"
            style="width: 100%"
            placeholder="选择归属数据流（可搜索）"
            filterable
            remote
            reserve-keyword
            :remote-method="searchStreams"
            :loading="streamLoading"
          >
            <el-option
              v-for="s in streams"
              :key="s.id"
              :label="s.name"
              :value="s.id"
            />
            <el-option
              v-if="streamHasMore"
              :value="-1"
              :label="`还有 ${streamTotal - streams.length} 条，请输入关键字搜索`"
              disabled
            />
          </el-select>
        </el-form-item>
        <el-form-item v-if="store.isSuperAdmin" label="角色" prop="role">
          <el-select v-model="createForm.role" style="width: 100%">
            <el-option label="一级管理员（流内管理员）" value="group_admin" />
            <el-option label="操作员（二级）" value="operator" />
          </el-select>
        </el-form-item>
        <el-form-item label="初始密码" prop="password">
          <el-input v-model="createForm.password" type="password" show-password placeholder="6~64 位" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="createVisible = false">取消</el-button>
        <el-button type="primary" :loading="creating" @click="submitCreate">创建</el-button>
      </template>
    </el-dialog>

    <!-- 重置密码 -->
    <el-dialog v-model="resetVisible" title="重置密码" width="420px" @closed="resetPwdForm">
      <el-form ref="resetRef" :model="resetForm" :rules="resetRules" label-width="88px">
        <el-form-item label="账号">
          <el-input :model-value="resetTarget?.username" disabled />
        </el-form-item>
        <el-form-item label="新密码" prop="password">
          <el-input v-model="resetForm.password" type="password" show-password placeholder="6~64 位" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="resetVisible = false">取消</el-button>
        <el-button type="primary" :loading="resetting" @click="submitReset">重置</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { ref, reactive, computed, onMounted } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Search, Plus } from '@element-plus/icons-vue'
import { userApi, streamApi } from '../api'
import { useUserStore } from '../store/user'

const store = useUserStore()
const myId = computed(() => store.userInfo?.id)

// 本流操作员配额：由后端 /api/user/quota 提供，不再写死数字。
// used 是真实已建账号数，limit 为本流上限（0 表示不限，但受全局上限约束）。
const quota = reactive({ used: 0, limit: 0, global_limit: 0 })

const rows = ref([])
const total = ref(0)
const page = ref(1)
const pageSize = ref(10)
const keyword = ref('')
const loading = ref(false)
const streams = ref([])
const streamLoading = ref(false)
const streamTotal = ref(0)
const streamHasMore = ref(false)
let streamSearchTimer = null

const createVisible = ref(false)
const creating = ref(false)
const createRef = ref(null)
// 一级视图下 role / stream_id 固定，不提交给后端
const createForm = reactive({ username: '', password: '', role: 'operator', stream_id: null })
const createRules = {
  username: [
    { required: true, message: '请输入用户名', trigger: 'blur' },
    {
      pattern: /^[A-Za-z0-9_]{3,20}$/,
      message: '只能是 3~20 位字母、数字或下划线',
      trigger: 'blur',
    },
  ],
  stream_id: [{ required: true, message: '请选择数据流', trigger: 'change' }],
  password: [
    { required: true, message: '请输入初始密码', trigger: 'blur' },
    { min: 6, max: 64, message: '长度需在 6~64 位之间', trigger: 'blur' },
  ],
}

const resetVisible = ref(false)
const resetting = ref(false)
const resetRef = ref(null)
const resetTarget = ref(null)
const resetForm = reactive({ password: '' })
const resetRules = {
  password: [
    { required: true, message: '请输入新密码', trigger: 'blur' },
    { min: 6, max: 64, message: '长度需在 6~64 位之间', trigger: 'blur' },
  ],
}

const dialogTitle = computed(() => (store.isSuperAdmin ? '新增用户' : '新增二级操作员'))

function roleLabel(role) {
  return { super_admin: '总管理员', group_admin: '一级管理员', operator: '操作员' }[role] || role
}

function roleTagType(role) {
  return { super_admin: 'danger', group_admin: 'primary', operator: 'info' }[role] || 'info'
}

async function load() {
  loading.value = true
  try {
    const res = await userApi.list({
      page: page.value,
      page_size: pageSize.value,
      keyword: keyword.value || undefined,
    })
    rows.value = (res.data.items || []).map((item) => ({
      ...item,
      is_active: Boolean(item.is_active),
    }))
    total.value = res.data.total || 0
  } catch (e) {
    rows.value = []
    total.value = 0
  } finally {
    loading.value = false
  }
}

async function loadStreams(text = '') {
  // 仅总管理员需要数据流下拉
  if (!store.isSuperAdmin) return
  streamLoading.value = true
  try {
    // 默认只取前 50 条：一万条流全塞进下拉框，光渲染就卡住了（M8）
    const res = await streamApi.list({ keyword: text, limit: 50, active_only: 1 })
    const data = res.data || {}
    streams.value = data.items || []
    streamTotal.value = data.total || 0
    streamHasMore.value = !!data.has_more
  } catch (e) {
    streams.value = []
    streamHasMore.value = false
  } finally {
    streamLoading.value = false
  }
}

// 输入防抖：每敲一个字都请求会把后端打满
function searchStreams(keyword) {
  clearTimeout(streamSearchTimer)
  streamSearchTimer = setTimeout(() => loadStreams((keyword || '').trim()), 300)
}

function search() {
  page.value = 1
  load()
}

function reset() {
  keyword.value = ''
  page.value = 1
  load()
}

function onSizeChange() {
  page.value = 1
  load()
}

function openCreate() {
  createVisible.value = true
}

function resetCreateForm() {
  createForm.username = ''
  createForm.password = ''
  createForm.role = 'operator'
  createForm.stream_id = null
  createRef.value?.clearValidate()
}

async function submitCreate() {
  if (!createRef.value) return
  try {
    await createRef.value.validate()
  } catch (e) {
    return
  }

  creating.value = true
  try {
    const payload = { username: createForm.username, password: createForm.password }
    if (store.isSuperAdmin) {
      payload.role = createForm.role
      payload.stream_id = createForm.stream_id
    }
    const res = await userApi.create(payload)
    ElMessage.success(res.msg || '已创建')
    createVisible.value = false
    page.value = 1
    await Promise.all([load(), loadStreams()])
  } catch (e) {
    // 拦截器已提示（重名 409、数量超限 400、用户名格式 400 等）
  } finally {
    creating.value = false
  }
}

function openReset(row) {
  resetTarget.value = row
  resetForm.password = ''
  resetVisible.value = true
}

function resetPwdForm() {
  resetForm.password = ''
  resetRef.value?.clearValidate()
}

async function submitReset() {
  if (!resetRef.value) return
  try {
    await resetRef.value.validate()
  } catch (e) {
    return
  }

  resetting.value = true
  try {
    const res = await userApi.resetPassword(resetTarget.value.id, resetForm.password)
    ElMessage.success(res.msg || '密码已重置')
    resetVisible.value = false
  } catch (e) {
    // 拦截器已提示
  } finally {
    resetting.value = false
  }
}

async function toggleStatus(row, value) {
  try {
    await ElMessageBox.confirm(
      `确定${value ? '启用' : '禁用'}账号「${row.username}」？${value ? '' : '禁用后该账号无法登录。'}`,
      `${value ? '启用' : '禁用'}确认`,
      { type: 'warning', confirmButtonText: '确定', cancelButtonText: '取消' }
    )
  } catch (e) {
    row.is_active = !value
    return
  }

  try {
    await userApi.setStatus(row.id, value)
    ElMessage.success(value ? '已启用' : '已禁用')
  } catch (e) {
    row.is_active = !value // 后端拦截（如最后一个管理员）时回滚开关
  }
}

async function changeRole(row, value) {
  const previous = value === 'group_admin' ? 'operator' : 'group_admin'
  try {
    await ElMessageBox.confirm(
      `把「${row.username}」的角色改为${value === 'group_admin' ? '一级管理员' : '操作员'}？`,
      '角色变更',
      { type: 'warning', confirmButtonText: '确定', cancelButtonText: '取消' }
    )
  } catch (e) {
    row.role = previous
    return
  }

  try {
    await userApi.setRole(row.id, value)
    ElMessage.success('角色已更新')
    await load()
  } catch (e) {
    row.role = previous
  }
}

async function removeRow(row) {
  try {
    await ElMessageBox.confirm(
      `确定删除账号「${row.username}」？该账号的分拣权限将立即失效。`,
      '删除确认',
      { type: 'warning', confirmButtonText: '删除', cancelButtonText: '取消' }
    )
  } catch (e) {
    return
  }

  try {
    const res = await userApi.remove(row.id)
    ElMessage.success(res.msg || '已删除')
    if (rows.value.length === 1 && page.value > 1) page.value -= 1
    await load()
  } catch (e) {
    // 拦截器已提示
  }
}

async function loadQuota() {
  // 二级操作员没有管理权限，但仍能看到本流用量（只读展示）
  try {
    const res = await userApi.quota()
    const data = res.data || {}
    quota.used = data.used ?? 0
    quota.limit = data.limit ?? 0
    quota.global_limit = data.global_limit ?? 0
  } catch (e) {
    // 接口失败时保持默认 0，不阻塞页面
  }
}

async function openQuota() {
  const ceiling = quota.global_limit
  try {
    const { value } = await ElMessageBox.prompt(
      `当前已用 ${quota.used} 个，系统上限 ${ceiling || '不限'} 个；填 0 表示本流不限`,
      '调整本流操作员上限',
      {
        inputValue: String(quota.limit),
        inputPattern: /^(0|[1-9][0-9]{0,2})$/,
        inputErrorMessage: '请输入 0~999 的整数',
        confirmButtonText: '保存',
        cancelButtonText: '取消',
      }
    )
    const res = await userApi.setQuota(Number(value))
    quota.used = res.data?.used ?? quota.used
    quota.limit = res.data?.limit ?? quota.limit
    ElMessage.success(res.msg || '已保存')
    // 上限变化后列表页的用量统计也要跟着刷新
    load()
  } catch (e) {
    // 取消或接口报错：拦截器已提示，这里不重复弹
  }
}

onMounted(() => {
  load()
  loadStreams()
  loadQuota()
})
</script>

<style scoped>
.page {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.card {
  border-radius: 10px;
  border: 1px solid var(--app-border);
}

.toolbar {
  display: flex;
  align-items: center;
  gap: 10px;
}

.toolbar-right {
  margin-left: auto;
  display: flex;
  align-items: center;
  gap: 10px;
}

.btn-icon {
  margin-right: 4px;
}

.count-tag {
  margin-right: 4px;
}

/* ---------- 手机适配（≤768px） ---------- */
@media (max-width: 768px) {
  .toolbar {
    flex-wrap: wrap;
    gap: 8px;
  }

  /* 搜索框独占一行，按钮平分下面一行 */
  .toolbar :deep(.el-input) {
    width: 100% !important;
  }

  .toolbar-right {
    margin-left: 0;
    width: 100%;
  }

  .toolbar-right .el-button {
    width: 100%;
    margin-left: 0 !important;
  }

  .table-card :deep(.el-card__body) {
    padding: 6px 8px 10px;
  }
}

.table-card :deep(.el-card__body) {
  padding: 8px 12px 14px;
}

.pager {
  display: flex;
  justify-content: flex-end;
  padding-top: 12px;
}
</style>
