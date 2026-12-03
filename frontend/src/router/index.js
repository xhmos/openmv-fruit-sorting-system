import { createRouter, createWebHashHistory } from 'vue-router'
import { useUserStore } from '../store/user'

const routes = [
  {
    // 产品介绍页：对外公开，不登录也能看，作为网站的默认落地页
    path: '/intro',
    name: 'Intro',
    component: () => import('../views/Intro.vue'),
    meta: { title: '产品介绍', public: true },
  },
  {
    path: '/login',
    name: 'Login',
    component: () => import('../views/Login.vue'),
    meta: { title: '登录', public: true },
  },
  {
    path: '/register',
    name: 'Register',
    component: () => import('../views/Register.vue'),
    meta: { title: '注册', public: true },
  },
  {
    path: '/',
    component: () => import('../layout/index.vue'),
    // 不管有没有登录，从根地址进来都先看产品介绍页；
    // 登录态不做任何清理，介绍页顶部按钮会自动变成「返回控制台」
    redirect: '/intro',
    children: [
      {
        path: 'dashboard',
        name: 'Dashboard',
        component: () => import('../views/Dashboard.vue'),
        meta: { title: '实时监控' },
      },
      {
        path: 'record',
        name: 'Record',
        component: () => import('../views/Record.vue'),
        meta: { title: '分拣记录' },
      },
      {
        path: 'setting',
        name: 'Setting',
        component: () => import('../views/Setting.vue'),
        meta: { title: '参数配置' },
      },
      {
        // 模型训练指南：纯静态操作手册，登录后可见，训练仍在本机 train_env 完成
        path: 'train-guide',
        name: 'TrainGuide',
        component: () => import('../views/TrainGuide.vue'),
        meta: { title: '训练指南' },
      },
      {
        path: 'device',
        name: 'DeviceConnect',
        component: () => import('../views/Device.vue'),
        meta: { title: '设备连接' },
      },
      {
        path: 'arm-template',
        name: 'ArmTemplate',
        component: () => import('../views/ArmTemplate.vue'),
        meta: { title: '动作模板' },
      },
      {
        path: 'user',
        name: 'UserManage',
        component: () => import('../views/UserManage.vue'),
        // 总管理员 + 一级管理员可见（一级只管本流二级）
        meta: { title: '用户管理', staff: true },
      },
      {
        path: 'security',
        name: 'SecurityCenter',
        component: () => import('../views/Security.vue'),
        // 安全中心仅总管理员可见，一级 / 二级均不显示
        meta: { title: '安全中心', super: true },
      },
      {
        // 运行指标（M9）：运维视角，只对总管理员开放
        path: 'metrics',
        name: 'Metrics',
        component: () => import('../views/Metrics.vue'),
        meta: { title: '运行指标', super: true },
      },
      {
        // 操作日志：总管理员看全部，一级看本流
        path: 'operations',
        name: 'Operations',
        component: () => import('../views/OperationLog.vue'),
        meta: { title: '操作日志', staff: true },
      },
      {
        path: 'profile',
        name: 'Profile',
        component: () => import('../views/Profile.vue'),
        meta: { title: '个人中心' },
      },
    ],
  },
  { path: '/:pathMatch(.*)*', redirect: '/intro' },
]

const router = createRouter({
  history: createWebHashHistory(),
  routes,
})

// 前端守卫只是挡“误点”，真正的权限判定在后端 admin_required
router.beforeEach((to) => {
  const store = useUserStore()

  if (to.meta.public) {
    if (store.isLogin && to.path === '/login') {
      return { path: '/dashboard' }
    }
    return true
  }

  if (!store.isLogin) {
    return { path: '/login', query: { redirect: to.fullPath } }
  }

  // 安全中心仅总管理员
  if (to.meta.super && !store.isSuperAdmin) {
    return { path: '/dashboard' }
  }
  // 用户管理 / 操作日志：总管理员 + 一级管理员
  if (to.meta.staff && !store.isAdmin) {
    return { path: '/dashboard' }
  }

  return true
})

export default router
