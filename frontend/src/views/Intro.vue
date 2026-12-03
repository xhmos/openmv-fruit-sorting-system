<template>
  <div class="intro-page">
    <!-- 顶部导航：不登录也能看，右侧按钮点了才去登录 -->
    <header class="nav">
      <div class="nav-inner">
        <div class="brand">
          <span class="brand-mark">F</span>
          <span class="brand-name">果实智能分拣</span>
        </div>
        <nav class="nav-links">
          <button class="link" @click="scrollTo('features')">核心功能</button>
          <button class="link" @click="scrollTo('flow')">工作流程</button>
          <button class="link" @click="scrollTo('stack')">技术栈</button>
          <button class="link" @click="scrollTo('download')">下载客户端</button>
          <button class="link" @click="scrollTo('repo')">开源地址</button>
        </nav>
        <div class="nav-actions">
          <a class="ghost" :href="REPO_URL" target="_blank" rel="noreferrer">GitHub</a>
          <button class="enter" @click="goConsole">{{ store.isLogin ? '返回控制台' : '登录控制台' }}</button>
        </div>
      </div>
    </header>

    <!-- 首屏 -->
    <section class="hero">
      <div class="hero-bg" aria-hidden="true">
        <span class="glow glow-a"></span>
        <span class="glow glow-b"></span>
        <span class="grid"></span>
      </div>

      <div class="hero-inner">
        <div class="hero-text">
          <p class="eyebrow">OpenMV · ESP32 · 云端看板</p>
          <h1>
            让每一颗果实<br />
            被<span class="hl">看见并分开</span>
          </h1>
          <p class="lede">
            基于 OpenMV 视觉识别的果实智能分拣系统：板端取图与判定，ESP32 负责执行，
            后端记录每次分拣，网页端实时看到画面、良品率与历史记录。
          </p>
          <div class="hero-actions">
            <button class="btn-primary" @click="goConsole">
              {{ store.isLogin ? '进入控制台' : '进入系统' }}
              <span class="arrow">→</span>
            </button>
            <button class="btn-ghost" @click="scrollTo('features')">先看看能做什么</button>
          </div>
          <p class="hint">
            {{ store.isLogin ? '你已保持登录状态，直接返回控制台就能继续用' : '介绍页无需登录即可浏览，进入控制台才需要账号' }}
          </p>

          <div class="facts">
            <div class="fact">
              <strong>3</strong>
              <span>类果实可配置</span>
            </div>
            <div class="fact">
              <strong>2</strong>
              <span>条识别路线</span>
            </div>
            <div class="fact">
              <strong>11</strong>
              <span>类攻击事件监测</span>
            </div>
          </div>
        </div>

        <div class="hero-visual">
          <img src="/hero-sorting.jpg" alt="视觉识别分拣示意图" />
          <div class="float-card">
            <span class="dot"></span>
            <span>实时识别 · 合格</span>
            <strong>0.92</strong>
          </div>
        </div>
      </div>
    </section>

    <!-- 核心功能 -->
    <section id="features" class="section">
      <div class="section-head">
        <h2>从取图到统计，一条链路做完整</h2>
        <p>不是一张图、一个阈值就完事：识别、上报、记录、统计、配置、审计都在同一个系统里。</p>
      </div>

      <div class="cards">
        <article v-for="item in features" :key="item.title" class="card">
          <div class="card-icon">
            <component :is="item.icon" class="card-svg" />
          </div>
          <h3>{{ item.title }}</h3>
          <p>{{ item.desc }}</p>
        </article>
      </div>
    </section>

    <!-- 工作流程 -->
    <section id="flow" class="section section-alt">
      <div class="section-head">
        <h2>它是怎么跑起来的</h2>
        <p>四步闭环，每步都有对应页面可以看、可以调。</p>
      </div>

      <div class="steps">
        <div v-for="(step, i) in steps" :key="step.title" class="step">
          <div class="step-no">{{ String(i + 1).padStart(2, '0') }}</div>
          <h3>{{ step.title }}</h3>
          <p>{{ step.desc }}</p>
        </div>
      </div>
    </section>

    <!-- 技术栈 -->
    <section id="stack" class="section">
      <div class="section-head">
        <h2>技术栈</h2>
        <p>嵌入式、后端、前端、部署都是开源可查的方案，方便二次开发。</p>
      </div>
      <div class="tags">
        <span v-for="t in stack" :key="t">{{ t }}</span>
      </div>
    </section>

    <!-- 下载客户端 -->
    <section id="download" class="section">
      <div class="section-head">
        <h2>下载客户端</h2>
        <p>桌面端作为采集设备接入，手机端作为看板查看；安装后在设置里填好服务器地址与设备令牌即可。</p>
      </div>

      <div class="dl-grid">
        <article v-for="d in downloads" :key="d.title" class="dl-card">
          <div class="dl-icon">
            <component :is="d.icon" class="card-svg" />
          </div>
          <h3>{{ d.title }}</h3>
          <p>{{ d.desc }}</p>
          <div class="dl-meta">{{ d.meta }}</div>
          <a class="btn-primary dl-btn" :href="d.href" :download="d.file" target="_blank" rel="noreferrer">
            <Download />
            下载
          </a>
        </article>
      </div>
    </section>

    <!-- 开源仓库 -->
    <section id="repo" class="section section-alt">
      <div class="section-head">
        <h2>源码在 GitHub 上</h2>
        <p>后端、前端、OpenMV 采集脚本和部署文件都在同一个仓库里，可以照着搭一套。</p>
      </div>

      <div class="repo-card">
        <div class="repo-left">
          <div class="repo-avatar">
            <svg viewBox="0 0 16 16" class="repo-avatar-svg" aria-hidden="true">
              <path
                d="M8 0C3.58 0 0 3.58 0 8c0 3.54 2.29 6.53 5.47 7.59.4.07.55-.17.55-.38 0-.19-.01-.82-.01-1.49-2.01.37-2.53-.49-2.69-.94-.09-.23-.48-.94-.82-1.13-.28-.15-.68-.52-.01-.53.63-.01 1.08.58 1.23.82.72 1.21 1.87.6 2.33.66.07-.52.28-.87.51-1.07-1.78-.2-3.64-.89-3.64-3.95 0-.87.31-1.59.82-2.15-.08-.2-.36-1.02.08-2.12 0 0 .67-.21 2.2.82.64-.18 1.32-.27 2-.27.68 0 1.36.09 2 .27 1.53-1.04 2.2-.82 2.2-.82.44 1.1.16 1.92.08 2.12.51.56.82 1.27.82 2.15 0 3.07-1.87 3.75-3.65 3.95.29.25.54.73.54 1.48 0 1.07-.01 1.93-.01 2.2 0 .21.15.46.55.38A8.013 8.013 0 0016 8c0-4.42-3.58-8-8-8z"
              ></path>
            </svg>
          </div>
          <div class="repo-info">
            <h3>xhmos / openmv-fruit-sorting-system</h3>
            <p>Flask 后端 · Vue3 前端 · OpenMV MicroPython 脚本 · Docker 部署配置</p>
            <a class="repo-url" :href="REPO_URL" target="_blank" rel="noreferrer">{{ REPO_URL }}</a>
          </div>
        </div>
        <a class="btn-primary repo-btn" :href="REPO_URL" target="_blank" rel="noreferrer">
          打开仓库
          <span class="arrow">↗</span>
        </a>
      </div>
    </section>

    <!-- 结尾调用 -->
    <section class="cta">
      <div class="cta-inner">
        <h2>现在就可以进去看看</h2>
        <p>用管理员或操作员账号登录，实时画面、分拣记录、参数配置都在里面。</p>
        <div class="cta-actions">
          <button class="btn-primary" @click="goConsole">
            {{ store.isLogin ? '进入控制台' : '登录进入系统' }}
            <span class="arrow">→</span>
          </button>
          <a class="btn-ghost light" :href="REPO_URL" target="_blank" rel="noreferrer">查看源码</a>
        </div>
      </div>
    </section>

    <footer class="footer">
      <div class="footer-inner">
        <span>OpenMV 果实智能分拣系统</span>
        <span class="sep">·</span>
        <a :href="REPO_URL" target="_blank" rel="noreferrer">github.com/xhmos/openmv-fruit-sorting-system</a>
      </div>
    </footer>
  </div>
</template>

<script setup>
import { useRouter } from 'vue-router'
import {
  Monitor,
  Aim,
  Document,
  DataLine,
  Setting,
  Lock,
  Cellphone,
  Download,
} from '@element-plus/icons-vue'
import { useUserStore } from '../store/user'
import { API_BASE } from '../config'

const router = useRouter()
const store = useUserStore()

const REPO_URL = 'https://github.com/xhmos/openmv-fruit-sorting-system'

// 客户端下载包：统一放在后端 uploads/app 目录，经 /uploads/ 静态托管出去
const downloads = [
  {
    icon: Monitor,
    title: 'Windows 桌面客户端',
    desc: '在电脑上拉起本地摄像头与串口，作为设备采集端上报到看板。',
    meta: 'ZIP · 约 12.3 MB · 解压后运行',
    href: `${API_BASE}/uploads/app/fruit_desktop_client_windows.zip`,
    file: 'fruit_desktop_client_windows.zip',
  },
  {
    icon: Cellphone,
    title: '安卓手机端',
    desc: '手机安装后作为看板查看实时画面、分拣记录与良品率。',
    meta: 'APK · 约 54.4 MB · Android 安装包',
    href: `${API_BASE}/uploads/app/fruit_sorting_mobile.apk`,
    file: 'fruit_sorting_mobile.apk',
  },
]

const features = [
  {
    icon: Monitor,
    title: '实时画面',
    desc: 'MJPEG 直连接口流，板端或后台摄像头都能推，画面只在内存里流转、不落盘。',
  },
  {
    icon: Aim,
    title: '双路线识别',
    desc: 'LAB 颜色阈值适合快速上手，TFLite 神经网络适合多品种；阈值和置信度都能在线调。',
  },
  {
    icon: Document,
    title: '分拣记录',
    desc: '每次识别都留类型、结果、时间与标记图，支持按日期和结果筛选，可导出 Excel。',
  },
  {
    icon: DataLine,
    title: '良品率统计',
    desc: '今日总数、合格/不合格、良品率与近 7 天趋势，看板实时刷新，不用手工记账。',
  },
  {
    icon: Setting,
    title: '参数远程下发',
    desc: '阈值、置信度、上报间隔改完即生效，设备按固定周期拉取，不用反复插拔 SD 卡。',
  },
  {
    icon: Lock,
    title: '账号与安全',
    desc: 'JWT 登录、管理员与操作员分级、操作留痕，安全中心还会记录外部扫描与撞密码。',
  },
]

const steps = [
  {
    title: '采集',
    desc: 'OpenMV 取图识别，或由后台直接打开摄像头；实时帧持续推送到看板。',
  },
  {
    title: '识别',
    desc: '按颜色阈值或模型给出类别与置信度，达到阈值才判定为命中。',
  },
  {
    title: '上报',
    desc: '带设备令牌提交结果与标记图，后端校验后落库，同时推送 WebSocket 更新页面。',
  },
  {
    title: '统计',
    desc: '看板立刻刷新计数与良品率，历史记录随时可查、可筛选、可导出。',
  },
]

const stack = [
  'OpenMV H7', 'ESP32', 'MicroPython', 'Flask', 'SQLAlchemy',
  'MySQL 8', 'Vue 3', 'Element Plus', 'ECharts', 'Docker', 'Nginx',
]

function goConsole() {
  router.push(store.isLogin ? '/dashboard' : '/login')
}

function scrollTo(id) {
  const el = document.getElementById(id)
  if (el) el.scrollIntoView({ behavior: 'smooth', block: 'start' })
}
</script>

<style scoped>
.intro-page {
  min-height: 100%;
  background: #ffffff;
}

/* ---------------- 顶部导航 ---------------- */
.nav {
  position: sticky;
  top: 0;
  z-index: 20;
  /* 用实色而不是半透明 + 模糊：不同浏览器对 backdrop-filter 的合成差异大，
     有的环境会把导航渲染成灰块，和深蓝首屏对不上 */
  background: #0b1a33;
  border-bottom: 1px solid rgba(255, 255, 255, 0.08);
}

.nav-inner {
  max-width: 1180px;
  margin: 0 auto;
  height: 64px;
  padding: 0 24px;
  display: flex;
  align-items: center;
  gap: 28px;
}

.brand {
  display: flex;
  align-items: center;
  gap: 10px;
  color: #ffffff;
}

.brand-mark {
  width: 30px;
  height: 30px;
  border-radius: 9px;
  background: var(--el-color-primary);
  display: flex;
  align-items: center;
  justify-content: center;
  font-weight: 700;
  font-size: 17px;
  box-shadow: 0 6px 18px rgba(22, 119, 255, 0.45);
}

.brand-name {
  font-size: 16px;
  font-weight: 600;
  letter-spacing: 0.5px;
}

.nav-links {
  display: flex;
  gap: 6px;
  margin-left: 8px;
}

.link {
  border: 0;
  background: transparent;
  color: rgba(214, 228, 248, 0.75);
  font-size: 14px;
  padding: 8px 12px;
  border-radius: 8px;
  cursor: pointer;
  transition: color 0.2s, background 0.2s;
}

.link:hover {
  color: #ffffff;
  background: rgba(255, 255, 255, 0.08);
}

.nav-actions {
  margin-left: auto;
  display: flex;
  align-items: center;
  gap: 12px;
}

.ghost {
  color: rgba(214, 228, 248, 0.8);
  font-size: 13px;
  text-decoration: none;
  padding: 8px 10px;
}

.ghost:hover {
  color: #ffffff;
}

.enter {
  border: 0;
  cursor: pointer;
  padding: 9px 18px;
  border-radius: 9px;
  font-size: 14px;
  color: #ffffff;
  background: linear-gradient(135deg, #1677ff, #4d94ff);
  box-shadow: 0 8px 20px rgba(22, 119, 255, 0.35);
  transition: transform 0.18s, box-shadow 0.18s;
}

.enter:hover {
  transform: translateY(-1px);
  box-shadow: 0 10px 24px rgba(22, 119, 255, 0.45);
}

/* ---------------- 首屏 ---------------- */
.hero {
  position: relative;
  overflow: hidden;
  background: radial-gradient(1200px 620px at 12% 0%, #16395f 0%, #0b1a33 55%, #08152a 100%);
  color: #ffffff;
}

.hero-bg {
  position: absolute;
  inset: 0;
  pointer-events: none;
}

.glow {
  position: absolute;
  border-radius: 50%;
  filter: blur(70px);
  opacity: 0.55;
}

.glow-a {
  width: 420px;
  height: 420px;
  top: -120px;
  right: 8%;
  background: rgba(22, 119, 255, 0.55);
}

.glow-b {
  width: 380px;
  height: 380px;
  bottom: -160px;
  left: -60px;
  background: rgba(86, 60, 255, 0.32);
}

.grid {
  position: absolute;
  inset: 0;
  background-image: linear-gradient(rgba(255, 255, 255, 0.045) 1px, transparent 1px),
    linear-gradient(90deg, rgba(255, 255, 255, 0.045) 1px, transparent 1px);
  background-size: 56px 56px;
  mask-image: radial-gradient(circle at 50% 30%, rgba(0, 0, 0, 0.9), transparent 78%);
}

.hero-inner {
  position: relative;
  max-width: 1180px;
  margin: 0 auto;
  padding: 76px 24px 88px;
  display: grid;
  grid-template-columns: 1.05fr 0.95fr;
  gap: 48px;
  align-items: center;
}

.eyebrow {
  display: inline-block;
  font-size: 12px;
  letter-spacing: 2px;
  text-transform: uppercase;
  color: #8fc2ff;
  background: rgba(22, 119, 255, 0.16);
  border: 1px solid rgba(122, 180, 255, 0.28);
  padding: 6px 12px;
  border-radius: 999px;
}

h1 {
  margin: 22px 0 18px;
  font-size: clamp(34px, 4.4vw, 54px);
  line-height: 1.16;
  letter-spacing: -0.5px;
  font-weight: 800;
}

.hl {
  background: linear-gradient(100deg, #6fb0ff, #a9c8ff 55%, #ffffff);
  -webkit-background-clip: text;
  background-clip: text;
  color: transparent;
}

.lede {
  max-width: 520px;
  font-size: 15px;
  line-height: 1.85;
  color: rgba(214, 228, 248, 0.82);
}

.hero-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
  margin-top: 30px;
}

.btn-primary {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  border: 0;
  cursor: pointer;
  padding: 13px 24px;
  border-radius: 11px;
  font-size: 15px;
  font-weight: 600;
  color: #ffffff;
  background: linear-gradient(135deg, #1677ff, #3d8bff);
  box-shadow: 0 14px 30px rgba(22, 119, 255, 0.38);
  transition: transform 0.18s, box-shadow 0.18s;
}

.btn-primary:hover {
  transform: translateY(-2px);
  box-shadow: 0 18px 36px rgba(22, 119, 255, 0.46);
}

.arrow {
  transition: transform 0.18s;
}

.btn-primary:hover .arrow {
  transform: translateX(3px);
}

.btn-ghost {
  cursor: pointer;
  padding: 13px 22px;
  border-radius: 11px;
  font-size: 15px;
  color: #dce9ff;
  background: rgba(255, 255, 255, 0.06);
  border: 1px solid rgba(255, 255, 255, 0.16);
  transition: background 0.18s, border-color 0.18s;
}

.btn-ghost:hover {
  background: rgba(255, 255, 255, 0.12);
  border-color: rgba(255, 255, 255, 0.28);
}

.btn-ghost.light {
  color: #0f2744;
  background: #ffffff;
  border-color: transparent;
  text-decoration: none;
  display: inline-flex;
  align-items: center;
}

.btn-ghost.light:hover {
  background: #f2f7ff;
}

.hint {
  margin-top: 16px;
  font-size: 12.5px;
  color: rgba(176, 200, 232, 0.62);
}

.facts {
  display: flex;
  gap: 34px;
  margin-top: 44px;
  padding-top: 26px;
  border-top: 1px solid rgba(255, 255, 255, 0.1);
}

.fact strong {
  display: block;
  font-size: 26px;
  font-weight: 700;
  color: #ffffff;
  line-height: 1.2;
}

.fact span {
  font-size: 12.5px;
  color: rgba(186, 208, 236, 0.7);
}

.hero-visual {
  position: relative;
}

.hero-visual img {
  width: 100%;
  display: block;
  border-radius: 18px;
  border: 1px solid rgba(140, 190, 255, 0.22);
  box-shadow: 0 30px 70px rgba(0, 12, 32, 0.65), 0 0 0 6px rgba(22, 119, 255, 0.08);
}

.float-card {
  position: absolute;
  left: -18px;
  bottom: 22px;
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 10px 14px;
  border-radius: 12px;
  font-size: 12.5px;
  color: #dce9ff;
  background: rgba(10, 26, 48, 0.86);
  border: 1px solid rgba(122, 180, 255, 0.26);
  backdrop-filter: blur(10px);
  box-shadow: 0 16px 34px rgba(0, 12, 32, 0.5);
}

.float-card .dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: #38d39f;
  box-shadow: 0 0 0 4px rgba(56, 211, 159, 0.18);
}

.float-card strong {
  color: #8fc2ff;
  font-size: 13px;
}

/* ---------------- 通用区块 ---------------- */
.section {
  max-width: 1180px;
  margin: 0 auto;
  padding: 84px 24px;
  /* 顶部导航是 sticky 的，点「核心功能」这类跳转时要把标题让开 */
  scroll-margin-top: 76px;
}

.section-alt {
  max-width: none;
  background: #f6f9ff;
  border-top: 1px solid #eaf0fa;
  border-bottom: 1px solid #eaf0fa;
}

.section-alt > * {
  max-width: 1180px;
  margin-left: auto;
  margin-right: auto;
}

.section-head {
  max-width: 720px;
  margin-bottom: 42px;
}

h2 {
  margin: 0 0 12px;
  font-size: clamp(24px, 2.6vw, 32px);
  font-weight: 750;
  color: #0f2744;
  letter-spacing: -0.3px;
}

.section-head p {
  margin: 0;
  font-size: 14.5px;
  line-height: 1.8;
  color: #5b6b80;
}

.cards {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 18px;
}

.card {
  background: #ffffff;
  border: 1px solid #e6edf8;
  border-radius: 16px;
  padding: 24px 22px;
  box-shadow: 0 6px 22px rgba(15, 39, 68, 0.05);
  transition: transform 0.2s, box-shadow 0.2s, border-color 0.2s;
}

.card:hover {
  transform: translateY(-4px);
  border-color: #cfe0f8;
  box-shadow: 0 16px 38px rgba(15, 39, 68, 0.1);
}

.card-icon {
  width: 44px;
  height: 44px;
  border-radius: 12px;
  display: flex;
  align-items: center;
  justify-content: center;
  color: var(--el-color-primary);
  background: #eaf2ff;
  margin-bottom: 16px;
}

/* Element Plus 的图标是 svg，尺寸得显式给，不然会被父级字号带偏 */
.card-svg {
  width: 21px;
  height: 21px;
  fill: currentColor;
}

.card h3 {
  margin: 0 0 8px;
  font-size: 16px;
  font-weight: 650;
  color: #12294d;
}

.card p {
  margin: 0;
  font-size: 13.5px;
  line-height: 1.78;
  color: #64748b;
}

/* ---------------- 流程 ---------------- */
.steps {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  gap: 16px;
}

.step {
  position: relative;
  background: #ffffff;
  border-radius: 16px;
  padding: 22px;
  border: 1px solid #e6edf8;
}

.step-no {
  font-size: 13px;
  font-weight: 700;
  letter-spacing: 1px;
  color: var(--el-color-primary);
  background: #eaf2ff;
  display: inline-block;
  padding: 3px 9px;
  border-radius: 999px;
  margin-bottom: 14px;
}

.step h3 {
  margin: 0 0 8px;
  font-size: 16px;
  color: #12294d;
}

.step p {
  margin: 0;
  font-size: 13.5px;
  line-height: 1.78;
  color: #64748b;
}

/* ---------------- 技术栈 ---------------- */
.tags {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
}

.tags span {
  padding: 8px 16px;
  border-radius: 999px;
  font-size: 13px;
  color: #24405f;
  background: #f1f6ff;
  border: 1px solid #dde9fb;
  transition: color 0.18s, border-color 0.18s, background 0.18s;
}

.tags span:hover {
  color: var(--el-color-primary);
  border-color: #b7d4f8;
  background: #e9f2ff;
}

/* ---------------- 下载客户端 ---------------- */
.dl-grid {
  display: grid;
  grid-template-columns: repeat(2, 1fr);
  gap: 18px;
}

.dl-card {
  background: #ffffff;
  border: 1px solid #e6edf8;
  border-radius: 16px;
  padding: 26px 24px;
  box-shadow: 0 6px 22px rgba(15, 39, 68, 0.05);
  display: flex;
  flex-direction: column;
}

.dl-icon {
  width: 44px;
  height: 44px;
  border-radius: 12px;
  display: flex;
  align-items: center;
  justify-content: center;
  color: var(--el-color-primary);
  background: #eaf2ff;
  margin-bottom: 16px;
}

.dl-card h3 {
  margin: 0 0 8px;
  font-size: 16px;
  font-weight: 650;
  color: #12294d;
}

.dl-card p {
  margin: 0 0 14px;
  font-size: 13.5px;
  line-height: 1.78;
  color: #64748b;
}

.dl-meta {
  font-size: 12.5px;
  color: #6b7f99;
  margin-bottom: 18px;
}

.dl-btn {
  margin-top: auto;
  align-self: flex-start;
  text-decoration: none;
}

/* ---------------- 开源仓库 ---------------- */
.repo-card {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 24px;
  padding: 26px 28px;
  background: #ffffff;
  border: 1px solid #e3ebf7;
  border-radius: 16px;
  box-shadow: 0 10px 30px rgba(16, 44, 82, 0.06);
}

.repo-left {
  display: flex;
  align-items: center;
  gap: 18px;
  min-width: 0;
}

.repo-avatar {
  flex: 0 0 auto;
  width: 46px;
  height: 46px;
  border-radius: 12px;
  display: flex;
  align-items: center;
  justify-content: center;
  background: #0b1a33;
}

.repo-avatar-svg {
  width: 24px;
  height: 24px;
  fill: #ffffff;
}

.repo-info {
  min-width: 0;
}

.repo-info h3 {
  margin: 0 0 6px;
  font-size: 15.5px;
  font-weight: 600;
  color: #10233d;
}

.repo-info p {
  margin: 0 0 8px;
  font-size: 13px;
  color: #6b7f99;
}

.repo-url {
  display: inline-block;
  max-width: 100%;
  font-size: 13px;
  color: var(--el-color-primary);
  text-decoration: none;
  word-break: break-all;
  border-bottom: 1px dashed rgba(64, 128, 255, 0.4);
}

.repo-url:hover {
  color: #1f5fd6;
  border-bottom-color: rgba(31, 95, 214, 0.7);
}

.repo-btn {
  flex: 0 0 auto;
  text-decoration: none;
}

/* ---------------- 结尾 ---------------- */
.cta {
  background: linear-gradient(135deg, #0f2744, #16395f 60%, #1b4a7a);
  color: #ffffff;
}

.cta-inner {
  max-width: 1180px;
  margin: 0 auto;
  padding: 68px 24px;
  text-align: center;
}

.cta h2 {
  color: #ffffff;
  font-size: clamp(24px, 2.8vw, 34px);
  margin-bottom: 12px;
}

.cta p {
  margin: 0 auto 26px;
  max-width: 560px;
  font-size: 14.5px;
  line-height: 1.8;
  color: rgba(214, 228, 248, 0.78);
}

.cta-actions {
  display: flex;
  justify-content: center;
  flex-wrap: wrap;
  gap: 12px;
}

.footer {
  background: #08152a;
  color: rgba(176, 200, 232, 0.55);
  font-size: 12.5px;
}

.footer-inner {
  max-width: 1180px;
  margin: 0 auto;
  padding: 22px 24px;
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}

.footer-inner a {
  color: rgba(176, 200, 232, 0.7);
  text-decoration: none;
}

.footer-inner a:hover {
  color: #ffffff;
}

.sep {
  opacity: 0.5;
}

/* ---------------- 响应式 ---------------- */
@media (max-width: 1024px) {
  .hero-inner {
    grid-template-columns: 1fr;
    padding: 56px 24px 64px;
    gap: 36px;
  }

  .hero-visual img {
    max-width: 640px;
  }

  .cards {
    grid-template-columns: repeat(2, 1fr);
  }

  .steps {
    grid-template-columns: repeat(2, 1fr);
  }
}

@media (max-width: 768px) {
  .nav-links {
    display: none;
  }

  .nav-inner {
    padding: 0 14px;
    height: 58px;
  }

  .repo-card {
    flex-direction: column;
    align-items: flex-start;
    gap: 18px;
  }

  .repo-btn {
    width: 100%;
    justify-content: center;
  }

  .brand-name {
    font-size: 15px;
  }

  .section {
    padding: 56px 16px;
  }

  .cards,
  .steps,
  .dl-grid {
    grid-template-columns: 1fr;
  }

  .facts {
    gap: 24px;
  }

  .float-card {
    left: 10px;
    bottom: 12px;
  }

  .cta-inner {
    padding: 52px 16px;
  }
}

@media (max-width: 480px) {
  .hero-actions .btn-ghost {
    display: none;
  }

  .ghost {
    display: none;
  }

  .facts {
    margin-top: 32px;
    gap: 18px;
  }

  .fact strong {
    font-size: 22px;
  }
}
</style>
