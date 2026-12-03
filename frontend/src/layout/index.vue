<template>
  <div class="layout">
    <!-- 手机端：侧栏变成覆盖式抽屉，点遮罩关闭 -->
    <div v-if="mobileOpen" class="sidebar-mask" @click="mobileOpen = false"></div>

    <aside class="sidebar" :class="{ collapsed, 'mobile-open': mobileOpen }">
      <div class="brand">
        <span class="brand-mark">F</span>
        <span v-show="!collapsed || isMobile" class="brand-text">果实分拣监控</span>
      </div>

      <el-menu
        :default-active="activePath"
        :collapse="collapsed && !isMobile"
        :collapse-transition="false"
        router
        class="side-menu"
        @select="onMenuSelect"
      >
        <el-menu-item index="/dashboard">
          <el-icon><Monitor /></el-icon>
          <template #title>实时监控</template>
        </el-menu-item>
        <el-menu-item index="/record">
          <el-icon><Tickets /></el-icon>
          <template #title>分拣记录</template>
        </el-menu-item>
        <el-menu-item index="/setting">
          <el-icon><SetUp /></el-icon>
          <template #title>参数配置</template>
        </el-menu-item>
        <el-menu-item index="/train-guide">
          <el-icon><Reading /></el-icon>
          <template #title>训练指南</template>
        </el-menu-item>
        <el-menu-item index="/device">
          <el-icon><Connection /></el-icon>
          <template #title>设备连接</template>
        </el-menu-item>
        <el-menu-item index="/arm-template">
          <el-icon><Operation /></el-icon>
          <template #title>动作模板</template>
        </el-menu-item>
        <el-menu-item v-if="store.isSuperAdmin" index="/security">
          <el-icon><Lock /></el-icon>
          <template #title>安全中心</template>
        </el-menu-item>
        <el-menu-item v-if="store.isSuperAdmin" index="/metrics">
          <el-icon><DataLine /></el-icon>
          <template #title>运行指标</template>
        </el-menu-item>
        <el-menu-item v-if="store.isAdmin" index="/operations">
          <el-icon><Document /></el-icon>
          <template #title>操作日志</template>
        </el-menu-item>
        <el-menu-item v-if="store.isAdmin" index="/user">
          <el-icon><UserFilled /></el-icon>
          <template #title>用户管理</template>
        </el-menu-item>
        <el-menu-item index="/profile">
          <el-icon><User /></el-icon>
          <template #title>个人中心</template>
        </el-menu-item>
      </el-menu>

      <div v-show="!collapsed || isMobile" class="version">OpenMV · ESP32</div>
    </aside>

    <section class="main">
      <header class="topbar">
        <div class="topbar-left">
          <el-button text class="collapse-btn" @click="toggleSidebar">
            <el-icon>
              <Menu v-if="isMobile" />
              <Expand v-else-if="collapsed" />
              <Fold v-else />
            </el-icon>
          </el-button>
          <span class="page-title">{{ route.meta.title }}</span>
        </div>

        <div class="topbar-right">
          <!-- 总管理员跨全部数据流，但实时画面 / 采集服务物理上只能跟一路走。
               这里给一个明确的“接入哪条流”的选择，选完整个系统都只看这条流，
               避免 A 流画面被 B 流帧覆盖、统计混在一起。 -->
          <el-select
            v-if="store.isSuperAdmin"
            v-model="streamChoice"
            class="stream-select"
            size="small"
            :loading="streamLoading"
            placeholder="选择要接入的数据流"
            @change="onStreamChange"
          >
            <el-option :value="0" label="全部数据流（只看汇总）" />
            <el-option
              v-for="s in streams"
              :key="s.id"
              :value="s.id"
              :label="s.name"
            />
          </el-select>
          <el-tag
            class="role-tag"
            :type="store.isAdmin ? 'primary' : 'info'"
            effect="light"
            size="small"
          >
            {{ store.roleText }}
          </el-tag>
          <el-tag
            v-if="!store.isSuperAdmin && store.streamName"
            class="role-tag"
            type="success"
            effect="light"
            size="small"
          >
            {{ store.streamName }}
          </el-tag>
          <el-dropdown trigger="click" @command="onCommand">
            <span class="user-name">
              <el-avatar :size="24" :src="avatarSrc" class="user-avatar">
                {{ initial }}
              </el-avatar>
              <span class="name-text">{{ store.username }}</span>
              <el-icon class="arrow-icon"><ArrowDown /></el-icon>
            </span>
            <template #dropdown>
              <el-dropdown-menu>
                <el-dropdown-item command="profile">个人中心</el-dropdown-item>
                <el-dropdown-item command="logout" divided>退出登录</el-dropdown-item>
              </el-dropdown-menu>
            </template>
          </el-dropdown>
        </div>
      </header>

      <main class="content">
        <router-view />
      </main>
    </section>
  </div>
</template>

<script setup>
import { ref, computed, onMounted, onBeforeUnmount, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  Monitor,
  Tickets,
  SetUp,
  Reading,
  Connection,
  Operation,
  Lock,
  DataLine,
  Document,
  UserFilled,
  User,
  Fold,
  Expand,
  Menu,
  ArrowDown,
} from '@element-plus/icons-vue'
import { useUserStore } from '../store/user'
import { streamApi } from '../api'
import { uploadUrl } from '../config'

const route = useRoute()
const router = useRouter()
const store = useUserStore()

// ---------- 总管理员：当前接入的数据流 ----------
// 0 是“全部”，因为 el-select 里 null 不好当选项值
const streams = ref([])
const streamLoading = ref(false)
const streamChoice = ref(store.activeStreamId || 0)

async function loadStreams() {
  if (!store.isSuperAdmin) return
  streamLoading.value = true
  try {
    const res = await streamApi.list()
    streams.value = (res.data?.items || []).filter((s) => s.is_active)
    // 本地记住的流如果已经被删 / 停用，直接退回总览，不让界面停在一个不存在的流上
    if (store.activeStreamId && !streams.value.some((s) => s.id === store.activeStreamId)) {
      applyStream(null, '')
    }
  } catch (e) {
    // 拉不到列表就保持当前选择，别把已经能用的页面打断
  } finally {
    streamLoading.value = false
  }
}

function applyStream(id, name) {
  store.setActiveStream(id, name)
  streamChoice.value = store.activeStreamId || 0
  // 通知当前页面重新拉数据、重挂实时画面
  window.dispatchEvent(
    new CustomEvent('app:stream-changed', { detail: { streamId: store.activeStreamId } })
  )
}

function onStreamChange(value) {
  if (value === 0) {
    applyStream(null, '')
    ElMessage.success('已切换到全部数据流（总览）')
    return
  }
  const target = streams.value.find((s) => s.id === value)
  applyStream(value, target?.name || '')
  ElMessage.success(`已接入数据流「${target?.name || value}」`)
}

// 拦截器发现选中的流已停用时会发这个事件，这里同步回总览
function onStreamInvalid(event) {
  if (!event?.detail?.invalid) return
  store.setActiveStream(null)
  streamChoice.value = 0
}

// 顶部也显示头像，没传过就回到账号首字母
const avatarSrc = computed(() => {
  const p = store.userInfo?.avatar
  return p ? uploadUrl(p) : ''
})
const initial = computed(() => (store.username || '?').slice(0, 1).toUpperCase())

const collapsed = ref(false)
const activePath = computed(() => route.path)

// 手机屏幕：侧栏改抽屉，默认收起
const isMobile = ref(false)
const mobileOpen = ref(false)

function syncViewport() {
  isMobile.value = window.matchMedia('(max-width: 768px)').matches
  if (!isMobile.value) mobileOpen.value = false
}

function toggleSidebar() {
  if (isMobile.value) {
    mobileOpen.value = !mobileOpen.value
    return
  }
  collapsed.value = !collapsed.value
}

// 手机上点完菜单就收起抽屉
function onMenuSelect() {
  if (isMobile.value) mobileOpen.value = false
}

watch(
  () => route.path,
  () => {
    if (isMobile.value) mobileOpen.value = false
  }
)

onMounted(() => {
  syncViewport()
  window.addEventListener('resize', syncViewport)
  window.addEventListener('app:stream-changed', onStreamInvalid)
  loadStreams()

  // 有令牌但没有用户信息（例如只清了本地缓存里的 userInfo），补一次查询，
  // 否则整站会显示成「操作员 ?」，管理员菜单也会消失。
  // 令牌真的失效时，这个请求会 401，由拦截器统一踢回登录页。
  if (store.token && !store.userInfo) {
    store.refreshMe().then(() => loadStreams()).catch(() => {})
  }
})

onBeforeUnmount(() => {
  window.removeEventListener('resize', syncViewport)
  window.removeEventListener('app:stream-changed', onStreamInvalid)
})

async function onCommand(command) {
  if (command === 'profile') {
    router.push('/profile')
    return
  }
  if (command !== 'logout') return
  try {
    await ElMessageBox.confirm('确定要退出登录吗？', '提示', {
      type: 'warning',
      confirmButtonText: '退出',
      cancelButtonText: '取消',
    })
  } catch (e) {
    return
  }
  await store.logout()
  ElMessage.success('已退出登录')
  router.replace('/login')
}
</script>

<style scoped>
.layout {
  display: flex;
  height: 100%;
}

.sidebar {
  width: 220px;
  flex: 0 0 220px;
  background: var(--app-sidebar);
  display: flex;
  flex-direction: column;
  transition: width 0.2s ease, flex-basis 0.2s ease, transform 0.25s ease;
  overflow: hidden;
}

.sidebar.collapsed {
  width: 64px;
  flex-basis: 64px;
}

.brand {
  height: 60px;
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 0 16px;
  color: #ffffff;
  flex: 0 0 60px;
}

.brand-mark {
  width: 28px;
  height: 28px;
  flex: 0 0 28px;
  border-radius: 8px;
  background: var(--el-color-primary);
  display: flex;
  align-items: center;
  justify-content: center;
  font-weight: 700;
  font-size: 16px;
}

.brand-text {
  font-size: 15px;
  letter-spacing: 1px;
  white-space: nowrap;
}

.side-menu {
  border-right: none;
  background: transparent;
  flex: 1;
  overflow-y: auto;
}

.side-menu:not(.el-menu--collapse) {
  width: 220px;
}

.version {
  padding: 14px 18px;
  font-size: 12px;
  color: rgba(199, 214, 234, 0.65);
  border-top: 1px solid rgba(255, 255, 255, 0.08);
}

.main {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
}

.topbar {
  height: 60px;
  flex: 0 0 60px;
  background: #ffffff;
  border-bottom: 1px solid var(--app-border);
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 0 20px;
  box-shadow: var(--app-shadow);
  z-index: 10;
}

.topbar-left {
  display: flex;
  align-items: center;
  gap: 8px;
}

.collapse-btn {
  font-size: 18px;
  color: var(--app-text-sub);
}

.page-title {
  font-size: 16px;
  font-weight: 600;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.topbar-right {
  display: flex;
  align-items: center;
  gap: 16px;
}

/* 总管理员的数据流选择器：固定宽度，避免流名长短把顶栏挤变形 */
.stream-select {
  width: 190px;
}

.user-name {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  cursor: pointer;
  color: var(--app-text);
  outline: none;
}

.user-avatar {
  margin-right: 4px;
  font-size: 13px;
  font-weight: 600;
  background: var(--el-color-primary-light-9);
  color: var(--el-color-primary);
}

.content {
  flex: 1;
  overflow-y: auto;
  padding: 20px;
  -webkit-overflow-scrolling: touch;
}

.sidebar-mask {
  display: none;
}

/* ---------- 手机 / 平板（≤768px） ---------- */
@media (max-width: 768px) {
  .sidebar {
    position: fixed;
    top: 0;
    left: 0;
    bottom: 0;
    z-index: 2000;
    width: 220px;
    flex: none;
    transform: translateX(-100%);
    box-shadow: 0 0 28px rgba(6, 20, 42, 0.28);
  }

  /* 抽屉展开时不跟随折叠态 */
  .sidebar.collapsed {
    width: 220px;
    flex-basis: 220px;
  }

  .sidebar.mobile-open {
    transform: translateX(0);
  }

  .sidebar-mask {
    display: block;
    position: fixed;
    inset: 0;
    z-index: 1999;
    background: rgba(6, 20, 42, 0.45);
    backdrop-filter: blur(1px);
  }

  .topbar {
    height: 54px;
    flex: 0 0 54px;
    padding: 0 10px;
  }

  .page-title {
    font-size: 15px;
  }

  .topbar-right {
    gap: 8px;
  }

  /* 手机上顶栏空间紧，选择器收窄，流名超长时省略 */
  .stream-select {
    width: 118px;
  }

  /* 顶栏只留头像，腾出宽度给标题 */
  .name-text {
    display: none;
  }

  .arrow-icon {
    display: none;
  }

  .content {
    padding: 12px;
  }
}

@media (max-width: 480px) {
  .role-tag {
    display: none;
  }
}
</style>
