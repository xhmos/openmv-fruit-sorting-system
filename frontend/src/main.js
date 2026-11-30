import { createApp } from 'vue'
import { createPinia } from 'pinia'
import ElementPlus from 'element-plus'
import zhCn from 'element-plus/es/locale/lang/zh-cn'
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
app.use(ElementPlus, { locale: zhCn })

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
