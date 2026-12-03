<template>
  <div class="page">
    <el-alert
      type="info"
      show-icon
      :closable="false"
      class="top-tip"
      title="动作模板：把上位机录好的一组动作指令存成文本文件上传，识别命中触发条件后按步骤下发给机械臂"
      description="一行一条指令，# 开头且后面接数字的是舵机指令（如 #1PULK!）；# 后不接数字、; 或 // 开头算注释。行尾可加逗号+延迟毫秒，例如 K3(10-19,1000),800。"
    />

    <el-card shadow="never" class="card" v-loading="loading">
      <template #header>
        <div class="head">
          <div class="head-left">
            <span class="head-title">动作模板</span>
            <span class="head-sub">{{ items.length ? `共 ${items.length} 个模板` : '还没有模板' }}</span>
          </div>
          <div class="head-right">
            <el-tag size="small" :type="isAdmin ? 'success' : 'info'" effect="plain">
              {{ isAdmin ? '管理员：可上传/删除/下发' : '操作员：仅查看' }}
            </el-tag>
            <el-button type="primary" :disabled="!isAdmin" @click="openUpload">上传模板</el-button>
          </div>
        </div>
      </template>

      <el-table :data="items" border stripe empty-text="点右上角「上传模板」把动作指令文件存进来">
        <el-table-column prop="name" label="模板名称" min-width="150" show-overflow-tooltip />
        <el-table-column label="触发条件" width="120" align="center">
          <template #default="{ row }">
            <el-tag size="small" :type="triggerType(row.trigger)" effect="plain">
              {{ row.trigger || '通用' }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="step_count" label="步骤数" width="90" align="center" />
        <el-table-column prop="source_file" label="源文件" min-width="160" show-overflow-tooltip />
        <el-table-column prop="note" label="备注" min-width="140" show-overflow-tooltip />
        <el-table-column prop="create_time" label="上传时间" width="160" align="center" />
        <el-table-column label="操作" width="200" align="center" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" size="small" @click="preview(row)">查看步骤</el-button>
            <el-button link type="success" size="small" :disabled="!isAdmin" @click="run(row)">下发</el-button>
            <el-button link type="danger" size="small" :disabled="!isAdmin" @click="remove(row)">删除</el-button>
          </template>
        </el-table-column>
      </el-table>

      <div v-if="!isAdmin" class="role-tip">当前账号是操作员，只能查看模板步骤；上传、删除和下发动作需要管理员权限。</div>
    </el-card>

    <!-- 上传弹窗 -->
    <el-dialog v-model="dialogVisible" title="上传动作模板" width="520px" @closed="resetForm">
      <el-form label-width="90px">
        <el-form-item label="模板名称">
          <el-input v-model="form.name" maxlength="64" placeholder="留空则用文件名" />
        </el-form-item>
        <el-form-item label="触发条件">
          <el-select v-model="form.trigger" clearable placeholder="不选则为通用模板" style="width: 100%">
            <el-option label="合格 good" value="good" />
            <el-option label="次品 bad" value="bad" />
            <el-option label="苹果 apple" value="apple" />
            <el-option label="香蕉 banana" value="banana" />
            <el-option label="橙子 orange" value="orange" />
          </el-select>
          <div class="field-hint">识别结果命中该条件时自动套用此模板；留空只手动下发。</div>
        </el-form-item>
        <el-form-item label="备注">
          <el-input v-model="form.note" maxlength="200" type="textarea" :rows="2" />
        </el-form-item>
        <el-form-item label="指令文件">
          <el-upload
            ref="uploadRef"
            :auto-upload="false"
            :limit="1"
            accept=".txt,.ini,.csv,.cfg"
            :on-change="onFileChange"
            :on-remove="onFileRemove"
          >
            <el-button size="small">选择文本文件</el-button>
            <template #tip>
              <div class="field-hint">支持 txt / ini / csv，UTF-8 或 GBK；一行一条指令。</div>
            </template>
          </el-upload>
        </el-form-item>
      </el-form>

      <el-alert
        v-if="warnings.length"
        type="warning"
        :closable="false"
        show-icon
        class="probe-result"
        title="解析有以下跳过项"
        :description="warnings.join('；')"
      />

      <template #footer>
        <el-button @click="dialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="saving" :disabled="!file" @click="submitUpload">保存模板</el-button>
      </template>
    </el-dialog>

    <!-- 步骤预览弹窗 -->
    <el-dialog v-model="previewVisible" :title="`步骤预览：${current.name}`" width="560px">
      <el-table :data="current.steps" border stripe size="small" max-height="360">
        <el-table-column prop="order" label="序号" width="70" align="center" />
        <el-table-column prop="cmd" label="指令" min-width="220" show-overflow-tooltip>
          <template #default="{ row }">
            <span class="mono">{{ row.cmd }}</span>
          </template>
        </el-table-column>
        <el-table-column label="延迟" width="100" align="center">
          <template #default="{ row }">{{ row.delay ? row.delay + ' ms' : '-' }}</template>
        </el-table-column>
      </el-table>
    </el-dialog>
  </div>
</template>

<script setup>
import { ref, computed, onMounted } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { armTemplateApi } from '../api'
import { useUserStore } from '../store/user'

defineOptions({ name: 'ArmTemplate' })

const store = useUserStore()
const isAdmin = computed(() => !!store.isAdmin)

const items = ref([])
const loading = ref(false)

const dialogVisible = ref(false)
const saving = ref(false)
const uploadRef = ref(null)
const file = ref(null)
const warnings = ref([])
const form = ref({ name: '', trigger: '', note: '' })

const previewVisible = ref(false)
const current = ref({ steps: [], name: '' })

function triggerType(t) {
  if (!t) return 'info'
  if (t === 'good') return 'success'
  if (t === 'bad') return 'danger'
  return 'warning'
}

async function loadList() {
  loading.value = true
  try {
    const res = await armTemplateApi.list()
    items.value = res.data?.items || []
  } catch (e) {
    // 失败原因由拦截器统一提示
  } finally {
    loading.value = false
  }
}

function onFileChange(fileObj) {
  file.value = fileObj.raw
}

function onFileRemove() {
  file.value = null
}

function resetForm() {
  form.value = { name: '', trigger: '', note: '' }
  file.value = null
  warnings.value = []
  uploadRef.value?.clearFiles()
}

function openUpload() {
  resetForm()
  dialogVisible.value = true
}

async function submitUpload() {
  if (!file.value) {
    ElMessage.warning('先选择指令文件')
    return
  }
  saving.value = true
  try {
    const fd = new FormData()
    fd.append('file', file.value)
    if (form.value.name) fd.append('name', form.value.name)
    if (form.value.trigger) fd.append('trigger', form.value.trigger)
    if (form.value.note) fd.append('note', form.value.note)
    const res = await armTemplateApi.upload(fd)
    warnings.value = res.data?.warnings || []
    ElMessage.success(res.msg || '已保存模板')
    dialogVisible.value = false
    await loadList()
  } catch (e) {
    // 拦截器已提示
  } finally {
    saving.value = false
  }
}

function preview(row) {
  current.value = row
  previewVisible.value = true
}

async function run(row) {
  try {
    await ElMessageBox.confirm(
      `确定下发模板「${row.name}」吗？机械臂会按 ${row.step_count} 条步骤动作，请先架空机械臂。`,
      '手动下发',
      { type: 'warning', confirmButtonText: '下发', cancelButtonText: '取消' }
    )
  } catch (e) {
    return
  }
  try {
    const res = await armTemplateApi.run(row.id)
    ElMessage.success(res.msg || '已下发')
  } catch (e) {
    // 拦截器已提示
  }
}

async function remove(row) {
  try {
    await ElMessageBox.confirm(
      `确定删除模板「${row.name}」吗？只删服务器里的模板记录，不动机械臂里存的动作。`,
      '删除模板',
      { type: 'warning', confirmButtonText: '删除', cancelButtonText: '取消' }
    )
  } catch (e) {
    return
  }
  try {
    await armTemplateApi.remove(row.id)
    ElMessage.success('已删除')
    await loadList()
  } catch (e) {
    // 拦截器已提示
  }
}

onMounted(loadList)
</script>

<style scoped>
.page {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.card {
  border-radius: 10px;
}

.top-tip {
  border-radius: 10px;
}

.head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}

.head-left {
  display: flex;
  align-items: baseline;
  gap: 10px;
  min-width: 0;
}

.head-title {
  font-weight: 600;
  font-size: 15px;
}

.head-sub {
  color: var(--el-text-color-secondary);
  font-size: 12px;
}

.head-right {
  display: flex;
  align-items: center;
  gap: 10px;
}

.field-hint {
  font-size: 12px;
  color: var(--el-text-color-secondary);
  line-height: 1.6;
  margin-top: 2px;
}

.probe-result {
  border-radius: 8px;
  margin-top: 10px;
}

.role-tip {
  margin-top: 12px;
  font-size: 12.5px;
  color: var(--el-text-color-secondary);
}

.mono {
  font-family: Consolas, Monaco, monospace;
  font-size: 13px;
}

@media (max-width: 768px) {
  .head {
    flex-wrap: wrap;
    align-items: flex-start;
    gap: 8px;
  }

  .head-right {
    width: 100%;
    gap: 8px;
  }
}
</style>
