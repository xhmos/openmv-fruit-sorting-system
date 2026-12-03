# OpenMV 果实智能分拣监控管理系统
# OpenMV Fruit Sorting Monitoring & Management System

> 基于 OpenMV / USB 摄像头的果实智能分拣监控管理系统：Flask 后端 + Vue 3 前端 + MySQL 8，实现图像识别、分拣记录、实时看板、设备接入与机械臂动作下发。
>
> A fruit sorting monitoring system: Flask backend + Vue 3 frontend + MySQL 8, covering image recognition, sort records, live dashboard, device access and arm command dispatch.

课程项目 / 教学演示用途。后端 Flask，前端 Vue 3 + Vite，数据落 MySQL 8，实时推送基于 Flask-SocketIO。
Course project / teaching demo. Flask backend, Vue 3 + Vite frontend, MySQL 8 persistence, real-time push via Flask-SocketIO.

---

## 一、功能模块 / Features

| 模块 Module | 中文说明 | English Description |
|---|---|---|
| 登录与权限 Auth & Permissions | JWT 鉴权，管理员 / 操作员两级角色，登录接口限流 | JWT authentication, two roles (admin / operator), login rate limiting |
| 用户管理 User Management | 新增、编辑、禁用、删除用户，仅管理员可用 | Create / edit / disable / delete users, admin only |
| 设备连接 Device Connection | 摄像头、串口、网络流三类设备扫描、保存、连接、探测 | Scan, save, connect and probe cameras / serial ports / network streams |
| 实时看板 Live Dashboard | 画面实时预览、启停采集、分拣统计、趋势图、录像列表，SocketIO 实时推送 | Live preview, start/stop capture, stats, trend, video list, real-time SocketIO push |
| 分拣记录 Sort Records | 记录列表、筛选、图片查看、导出 Excel、批量删除 | Record list, filters, image preview, Excel export, batch delete |
| 参数设置 Parameters | 最小面积、置信度门槛、冷却时间等在线调整 | Online tuning of min area, confidence threshold, cooldown |
| 个人中心 Profile | 头像上传 / 更换 / 移除、账号信息查看 | Avatar upload / change / remove, account info view |
| 机械臂动作模板 Arm Templates | 网页上传文本动作指令、预览、下发、删除；识别命中按条件触发模板 | Upload / preview / dispatch / delete text action templates; trigger on match |
| 操作日志 Operation Log | 记录谁在什么时候改了什么（自身操作审计） | Audit log of who changed what and when |
| 安全事件 Security Events | 记录外部扫描、撞库、越权等尝试行为 | Log external scanning, brute force, privilege abuse attempts |
| 板端分拣 On-device Sorting | OpenMV 板端脚本：LAB 阈值版 `main.py`、神经网络版 `nn_classify.py` | Board scripts: LAB threshold `main.py`, neural-net `nn_classify.py` |
| 电脑端采集 PC Capture | `pc_camera_device.py` 用 USB 摄像头替代 OpenMV 采集上报 | USB camera capture/report instead of an OpenMV board |
| 桌面设备客户端 Desktop App | Flutter Windows 桌面 App：配置本地设备、拉起采集并上报后端 | Flutter Windows client: configure local device, start capture and report |
| 手机端 Mobile App | Flutter 应用复用同一套后端接口查看看板 | Flutter app reusing the same backend API for the dashboard |

---

## 二、技术栈 / Tech Stack

**后端 Backend**：Flask、Flask-SQLAlchemy、Flask-Bcrypt、Flask-Limiter、Flask-SocketIO、PyMySQL、OpenCV（headless）、openpyxl；生产服务器由 **gunicorn + eventlet** 承载。
Flask, Flask-SQLAlchemy, Flask-Bcrypt, Flask-Limiter, Flask-SocketIO, PyMySQL, headless OpenCV, openpyxl; served in production by **gunicorn + eventlet**.

**前端 Frontend**：Vue 3、Vite、Vue Router（hash 路由）、Pinia、Element Plus、ECharts、Axios、socket.io-client。
Vue 3, Vite, Vue Router (hash history), Pinia, Element Plus, ECharts, Axios, socket.io-client.

**数据库 Database**：MySQL 8，业务库 `openmv_ai`，共七张表：`user` / `sort_record` / `sys_setting` / `operation_log` / `security_event` / `saved_device` / `arm_template`。
MySQL 8, database `openmv_ai`, seven tables: `user` / `sort_record` / `sys_setting` / `operation_log` / `security_event` / `saved_device` / `arm_template`.

**部署 Deploy**：Docker Compose 编排（前端 Nginx + 后端容器），另含 `deploy/` 下的服务器部署与自启动脚本。
Docker Compose (frontend Nginx + backend container), plus `deploy/` server provisioning and autostart scripts.

**客户端 Clients**：`mobile_app/`（Flutter 手机端看板）、`desktop_app/`（Flutter Windows 桌面设备客户端）。
`mobile_app/` (Flutter mobile dashboard), `desktop_app/` (Flutter Windows desktop device client).

---

## 三、目录结构 / Directory Layout

```
openMV/
├─ backend/                  Flask 后端 / Flask backend
│  ├─ app.py                 应用工厂、蓝图注册、SocketIO 握手鉴权
│  ├─ config.py              数据库 / 令牌 / 机械臂 / 上传 / 跨域配置
│  ├─ extensions.py          db / bcrypt / socketio / limiter 集中初始化
│  ├─ models.py              ORM 模型（7 张表）/ ORM models (7 tables)
│  ├─ routes/                auth/device/record/security/setting/system/train/arm/user
│  ├─ services/              camera_service 采集分拣、arm_controller 臂控、device_state 在线判定
│  ├─ utils/                 日志、鉴权、安全守卫、Excel 导出、文件清理
│  └─ requirements.txt
├─ frontend/                 Vue 3 前端 / Vue 3 frontend
│  ├─ src/views/             Login/Intro/Dashboard/Device/Record/Setting/UserManage/Profile/
│  │                         ArmTemplate/OperationLog/Security
│  ├─ src/api/                axios 实例与接口封装 / axios instance & API wrappers
│  ├─ src/router/            hash 路由与守卫 / hash router & guards
│  ├─ src/store/             Pinia 登录态 / Pinia auth state
│  └─ src/utils/socket.js     SocketIO 单例客户端 / singleton SocketIO client
├─ desktop_app/              Flutter Windows 桌面设备客户端（采集接入 + 上报）/ desktop client
├─ mobile_app/              Flutter 手机端看板工程 / Flutter mobile dashboard project
├─ deploy/                   Dockerfile、Nginx 反例、部署与自启动脚本 / deploy scripts
├─ train/                    实验五训练链：采集/划分/训练/量化/验证 / training chain
├─ openmv_script/           OpenMV 板端：main.py / nn_classify.py / arm_link.py
├─ scripts/                 内网穿透地址获取等辅助脚本 / helper scripts
├─ docs/                     对接说明、样例截图、部署与答辩文档 / docs & samples
├─ assets/                   说明页离线图表库 echarts.min.js / offline chart library
├─ dataset/                  数据集原始与划分目录（本地数据，不入库）/ dataset (gitignored)
├─ models/                   训练产出的模型与指标（.tflite / class_names.json 等）/ trained artifacts
├─ pc_camera_device.py        PC 摄像头采集上报脚本（联调 / 无板子时）/ PC camera simulator
├─ simulate_device.py         模拟上报设备（无图演示联调）/ simulated reporting device
├─ 搭建指南.html              环境准备到上线的搭建步骤 / step-by-step setup guide
├─ 代码框架鱼骨图.html         代码架构鱼骨图 / code framework fishbone
├─ docker-compose.yml        容器编排 / container orchestration
└─ .env.docker               服务器容器环境变量样例 / env sample for containers
```

---

## 四、快速开始 / Quick Start

### 1. 准备数据库 / Prepare the database

```sql
CREATE DATABASE openmv_ai DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
```

### 2. 配置环境变量 / Configure environment variables

```bash
cd backend
copy .env.example .env      # Windows / Windows
# cp .env.example .env      # Linux / macOS
```

按实际情况填写 `DB_USER` / `DB_PASSWORD` / `DB_HOST` / `DB_PORT` / `DB_NAME`，以及 `SECRET_KEY`、`JWT_SECRET`、`DEVICE_TOKEN`。
Fill in `DB_USER` / `DB_PASSWORD` / `DB_HOST` / `DB_PORT` / `DB_NAME`, plus `SECRET_KEY`, `JWT_SECRET`, `DEVICE_TOKEN`.

`.env` 已被 `.gitignore` 排除，不会进入版本库。`.env` is ignored by `.gitignore` and is never committed.

### 3. 启动后端 / Start the backend

```bash
cd backend
python -m venv venv
venv\Scripts\pip install -r requirements.txt   # Windows
venv\Scripts\python app.py                      # 开发模式 / dev mode
```

默认监听 `0.0.0.0:5000`，健康检查 `GET /api/health`。生产环境由 gunicorn + eventlet 经 `wsgi:app` 启动。
Listens on `0.0.0.0:5000` by default; health check `GET /api/health`. In production it runs under gunicorn + eventlet via `wsgi:app`.

### 4. 启动前端 / Start the frontend

```bash
cd frontend
npm install
npm run dev
```

访问 `http://localhost:5173`。Open at `http://localhost:5173`.

### 5. Docker 部署 / Docker deployment

在服务器项目根目录复制环境变量并填写数据库信息：

```bash
cp .env.docker .env
# 编辑 .env：DB_USER / DB_PASSWORD / DB_NAME  / edit .env
docker compose up -d --build
```

- 前端容器：Nginx 托管打包产物，宿主机 `4173` → 容器 `80`，并反代 `/api`、`/uploads`、`/socket.io` 到后端。
- 后端容器：gunicorn + eventlet 运行 Flask，内部端口 `5000` 仅在容器内网暴露。

完整步骤见 [`deploy/DOCKER_DEPLOY.md`](deploy/DOCKER_DEPLOY.md)。

---

## 五、默认账号与设备令牌 / Default Account & Device Token

首次启动由配置 `DEFAULT_ADMIN_USER` / `DEFAULT_ADMIN_PASSWORD` 自动创建管理员；代码默认 `admin / admin123`，生产环境在 `.env` 中覆盖。
On first start an admin is created from `DEFAULT_ADMIN_USER` / `DEFAULT_ADMIN_PASSWORD`. The code default is `admin / admin123`; override it in `.env` in production.

设备上报请求头 / Device reporting header：`X-Device-Token: <DEVICE_TOKEN>`，必须与 `backend/.env` 里的 `DEVICE_TOKEN` 一致；板端、PC 脚本、桌面 App 都要填同一个令牌。
The `X-Device-Token: <DEVICE_TOKEN>` header must match `DEVICE_TOKEN` in `backend/.env`; the board, PC script and desktop app all use the same token.

| 账号 Account | 密码 Password | 角色 Role |
|---|---|---|
| admin | 见 `DEFAULT_ADMIN_PASSWORD`，或首次启动自动创建 / set in config | 管理员 Admin |
| operator1 | 需自行创建 / create manually | 操作员 Operator |

---

## 六、设备接入方式 / Device Access

设备端把「识别结果 + 标记图」`POST /api/device/report`，把「实时画面」`POST /api/device/frame`，请求头都带 `X-Device-Token`。
Devices post a recognized record + annotated image to `/api/device/report`, and the live frame to `/api/device/frame`, both with the `X-Device-Token` header.

| 接入方式 | 入口 / 文件 | 说明 |
|---|---|---|
| OpenMV 板端（WiFi） | `openmv_script/main.py` | 板上跑 MicroPython，按 `NET_MODE` 联网上报；阈值在 `FRUITS`（LAB）里用 IDE 阈值编辑器取 |
| OpenMV 板端（神经网络） | `openmv_script/nn_classify.py` | 加载 TFLite 模型分类，仅 H7 Plus / RT1062（32MB SDRAM）可跑 |
| PC USB 摄像头 | `pc_camera_device.py` | 无板子时用电脑摄像头 HSV 识别并上报，可选接机械臂串口 |
| 模拟设备 | `simulate_device.py` | 用图片冒充设备，演示看板实时画面与统计 |
| Flutter 桌面客户端 | `desktop_app/` | 配置服务器 / 令牌 / 摄像头 / 串口，拉起本地采集脚本并展示状态 |
| 网页设备管理 | 前端「设备」页 | 保存摄像头 / 串口 / 网络流设备，扫描、探测、回看 |

- **摄像头 Camera**：填编号（`0` 为默认摄像头）或网络流地址；填 Windows 设备名时会自动在 0~4 号索引间匹配。
- **串口 Serial**：枚举与探测在后端 `/api/system/ports`、`/api/system/probe`；机械臂指令由臂控器或板端 `arm_link.py` 下发。
- **板端 On-board**：`openmv_script/main.py` 烧录到 OpenMV 后按 WiFi 配置上报；没有 WiFi 扩展板时 `NET_MODE="none"` 只能在 IDE 里调阈值。

---

## 七、机械臂对接 / Arm Integration

- 链路：识别结果 → 后端 `_trigger_arm` 或板端 `arm_link.py` → 串口 → 六自由度舵机臂。
- 动作来源：**网页动作模板**（`/api/arm`，上传文本指令、按品种 / good-bad 触发）优先；无匹配模板时走默认动作组（good→右槽、bad→左槽、兜底→取放组）。
- 详细帧格式、CLASS 映射、接线与调试步骤见 [`docs/机械臂分拣对接说明.md`](docs/机械臂分拣对接说明.md)。
- 接真臂前：`.env` 里把 `ARM_DRY_RUN` 改为 0、填好 `ARM_PORT`，并先架空机械臂测试。

---

## 八、神经网络训练链（实验五）/ Neural Network Training Chain (Lab 5)

`train/` 目录是完整的 采集 → 划分 → 训练 → 量化 → 验证 工具链，对应《实验五 OpenMV 神经网络训练》报告要求。
The `train/` directory is a complete collect → split → train → quantize → validate toolchain.

| 脚本 Script | 作用 Purpose | 关键参数 Key Params |
|---|---|---|
| `collect_dataset.py` | 采集数据集，输出 320×240 / collect dataset, 320×240 | `--per-class 60` |
| `split_dataset.py` | 7:2:1 划分，产出 manifest / split 7:2:1, emit manifest | `--seed 42` |
| `train_cnn.py` | 轻量 CNN 训练，96×96×3 / lightweight CNN, 96×96×3 | `--epochs 30 --batch 32 --lr 1e-3` |
| `convert_tflite.py` | 转 TFLite + INT8 全整数量化 / TFLite + INT8 quantization | `--calib 100` |
| `pc_infer.py` | PC 端 `tf.lite.Interpreter` 验证 / verify on PC interpreter | `--image` 或直接开摄像头 / or live camera |

**硬件前提 / Hardware requirement**：只有 **H7 Plus / RT1062（32MB SDRAM）** 能跑模型；标准 H7 仅 1MB SRAM 会 `MemoryError`。
Only **H7 Plus / RT1062 (32MB SDRAM)** can run the model; a standard H7 with 1MB SRAM raises `MemoryError`.

---

## 九、配套说明页 / Companion Pages

- [`搭建指南.html`](搭建指南.html)：从环境准备、软件安装、本地试运行到部署上线的分步指南。
- [`代码框架鱼骨图.html`](代码框架鱼骨图.html)：代码架构鱼骨图，节点展示模块骨架代码与注释，连接关系展示两端调用实现。
- [`docs/本地部署与设备适配指南.md`](docs/本地部署与设备适配指南.md)：下载代码后，按现场设备需要改哪些文件、哪些参数。
- [`docs/答辩论文.md`](docs/答辩论文.md)：系统设计与实现说明，并标注现场需按情况修改的文件清单。

---

## 十、已知限制 / Known Limitations

1. **果实识别为颜色阈值分割（板端 LAB / PC 端 HSV），不是神经网络分类**。预设阈值是演示值，对真实果实与光照需要重新标定，否则会把人脸、桌面误判为水果。
   Recognition is color thresholding (LAB on board / HSV on PC), not neural classification. Presets are demo values and must be recalibrated under real lighting.
2. **板端联网硬件前提**：仅插 Micro-USB、没有官方 WiFi 扩展板或外接 ESP32 时，`NET_MODE` 只能设为 `none`，在 IDE 里看识别效果，无法直连后端看板。
   Without a WiFi shield or external ESP32, the board can only run in `NET_MODE="none"` for threshold tuning in the IDE.
3. **机械臂为单向下发协议，不回 ACK**：是否动作需目视舵机；上线前要确认主控电源开关、DC 独立供电、USB 命令口与舵机接线。
   The arm protocol is one-way with no ACK; movement must be checked visually. Confirm MCU power, separate DC supply, USB command port and servo wiring first.
4. **后端容器不含 TensorFlow**，网页训练 / 转 TFLite 功能在容器内不可用；训练需在带训练环境的机器上完成。
   The backend container does not ship TensorFlow; training must run on a machine with the training environment.
5. 前端各页面经接口联调与编译校验，未做完整浏览器端视觉回归。
   Frontend pages passed API integration and build checks, but not a full visual regression in the browser.
