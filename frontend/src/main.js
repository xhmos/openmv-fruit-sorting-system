import { createApp } from 'vue'
import { createPinia } from 'pinia'
// Element Plus 不再全量注册：组件由 vite 插件按需引入（见 vite.config.js），
// 样式仍在下面统一引一次，避免样式重复/顺序错乱。
import 'element-plus/dist/index.css'

import App from './App.vue'
import router from './router'
import { useUserStore } from './store/user'
import './style.css'

const app = createApp(App)

// 单独留出 Pinia 实例的引用：下面要在组件之外把登录态清掉
const pinia = createPinia()

app.use(pinia)
app.use(router)

// 令牌失效的统一收口：axios 拦截器发出事件，这里负责把 Pinia 内存里的
// token / userInfo 一起清掉。只清 localStorage 的话，路由守卫读到的还是
// 内存里的旧 token，会把本该去登录页的用户又送回主界面。
window.addEventListener('app:unauthorized', () => {
  try {
    useUserStore(pinia).clear()
  } catch (e) {
    localStorage.removeItem('token')
    localStorage.removeItem('userInfo')
  }
})

app.mount('#app')
