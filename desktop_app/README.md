# 果实分拣系统 · Flutter 桌面客户端（`desktop_app/`）

> 这是一套 **Windows 桌面端程序**，内置两种模式：
>
> - **实时看板（登录模式）**：用网页端同一套账号密码登录后端，查看今日统计、实时画面、品种分布与最近分拣记录；
> - **设备采集（本地直连 + 令牌上报）**：摄像头、机械臂串口都由本地 App 直连，识别在本地完成，只把分拣结果与当前画面通过网络模块上传到服务器做统计；**服务器不再负责直连本地设备**。
>
> 注意区分两个 Flutter 工程：
> - `mobile_app/`：手机端**看板消费方**（登录后端、看记录与统计）；
> - `desktop_app/`（本工程）：电脑端，**既能看登录看板，也能做本地设备接入与上报**。

## 一、两种模式与工作原理

### 1. 实时看板（登录后可见）

1. 启动后进入登录页，填写服务器地址、用户名、密码；
2. `POST /api/auth/login` 换取 JWT，之后业务接口带 `Authorization: Bearer <token>`；
3. 看板定时轮询：
   - `GET /api/record/stats`：今日总数 / 合格 / 剔除 / 良品率 / 品种分布；
   - `GET /api/record/list`：最近 10 条分拣记录；
   - `GET /uploads/live/latest.jpg`：后端最新一帧静态图。
4. 令牌、用户信息、服务器地址保存在本机，下次打开自动回填；401 失效自动回到登录页。

### 2. 设备采集（本地直连，设备令牌上报）

采用「瘦客户端」架构，设备连接全部收回到本地 App：

1. **摄像头在本地打开**：`flutter_lite_camera` 插件取 640×480 RGB888 单帧；
2. **本地识别**：纯 Dart 实现 RGB→HSV 阈值找色块，取面积最大的命中目标，按填充率近似置信度，判定 `good / bad`；
3. **机械臂在本地串口下行**：`serial_port_win32`（纯 Win32 FFI）把组好的二进制帧 / `CLASS0x` 文本下发给控制板；
4. **结果与画面上报云端**：识别记录 `POST /api/device/report`、实时画面 `POST /api/device/frame`，请求头带 `X-Device-Token`；服务器只做汇总存储与看板展示，不再去够本地摄像头 / 串口。

> 后端原有的「服务器直连摄像头 / 串口」代码（`camera_service.py`、`arm_controller.py` 及 `/live` 等接口）**保留不删**，作为服务器能接触到设备时的可选通路；本 App 是解决「云服务器够不到本地设备」的替代方案。

## 二、前置环境

| 项 | 要求 |
|---|---|
| Flutter | 3.14 及以上（Dart 3.14），`flutter doctor` 能识别 Windows 桌面支持 |
| Windows 编译 | 装有 Visual Studio 的「使用 C++ 的桌面开发」工作负载 |
| 开发者模式 | Windows 设置 → 开发者选项 → 打开（插件符号链接需要；否则 `pub get` 提示 symlink support） |
| 摄像头 | 本机或外接 UVC 摄像头（插件走系统摄像头框架） |
| 机械臂（可选） | 控制板串口可用，波特率 115200；不接臂时留空串口即可 |
| 后端服务 | Flask 后端已启动；看板模式用账号，设备采集模式用设备令牌 |

## 三、运行与打包

```bash
cd desktop_app
flutter pub get
flutter run -d windows      # 调试运行
flutter build windows       # 打包 release（产物在 build/windows/x64/runner/Release）
```

打包后的程序在别的电脑上运行：看板模式只要能访问后端地址即可；设备采集模式需要该机有可用摄像头，接臂时需要对应串口设备。安装包后续可挂到服务器介绍网页供他人下载。

## 四、界面配置项

### 看板登录（登录页）

| 配置项 | 说明 |
|---|---|
| 服务器地址 | 默认云端 `http://1.15.240.71`（80 端口 Nginx 反代，**不要填 5000**）；本地联改写 `http://127.0.0.1:5000` |
| 用户名 / 密码 | 与网页端同一套账号；3~20 位用户名，密码 6~64 位 |

### 设备采集（设备页）

| 配置项 | 说明 |
|---|---|
| 后端地址 | 默认云端 `http://1.15.240.71`；本地联写 `http://127.0.0.1:5000` |
| 设备令牌 | 请求头 `X-Device-Token`，须与后端 `.env` 的 `DEVICE_TOKEN` 一致 |
| 摄像头序号 | `0` 内置、`1` 外接；点摄像头图标可扫描本机设备列表 |
| 机械臂串口 | 如 `COM7`；留空不接机械臂；点串口图标可扫描本机串口列表 |
| 帧间隔（秒） | 默认 `0.5`，不要低于 `0.3` |
| 最小色块面积 | 默认 `300`，低于它当作噪声 |
| 演练模式 | 勾选后只本地识别与记录日志，不联网上报、不真下发串口 |

配置通过 `shared_preferences` 保存在本机，下次打开自动回填。

## 五、目录结构

```
desktop_app/
├─ lib/
│  ├─ main.dart                     应用入口：按登录态分流到登录页 / 主框架
│  ├─ core/
│  │  ├─ session.dart               登录态：地址 / JWT / 用户持久化与失效处理
│  │  ├─ auth_client.dart           鉴权客户端：登录、me、统计、记录、最新帧
│  │  ├─ models.dart                用户 / 记录 / 统计等数据结构
│  │  ├─ theme.dart                 蓝白主题、卡片、小节标题、空状态组件
│  │  ├─ app_config.dart             设备采集配置模型与本地持久化
│  │  ├─ server_client.dart          设备令牌客户端：健康检查、上报记录 / 推帧、取最新帧
│  │  ├─ detector.dart               本地识别：RGB→HSV 阈值、色块统计、good/bad 判定
│  │  ├─ arm_link.dart               机械臂串口协议：CRC8、定长帧组帧、CLASS 映射与节流
│  │  ├─ capture_engine.dart         采集引擎：取帧→识别→控臂→上报/推帧循环编排
│  │  └─ device_runner.dart           【已弃用】旧版外部 Python 子进程管理器，保留备查
│  ├─ adapters/
│  │  ├─ lite_camera_source.dart    摄像头插件适配：实现 FrameSource，RGB888→PNG
│  │  └─ win_serial_writer.dart     串口插件适配：实现 SerialWriter，Win32 写字节
│  └─ pages/
│     ├─ login_page.dart             登录页：服务器地址 / 账号 / 密码，可跳过进设备模式
│     ├─ main_shell.dart             主框架：左侧导航切换看板 / 设备采集，用户栏与退出
│     ├─ dashboard_page.dart         看板页：统计卡片、实时帧、品种分布、最近记录
│     └─ device_page.dart            设备页：配置 / 控制 / 本地画面 / 识别结果 / 日志
├─ test/
│  ├─ widget_test.dart               配置模型单元测试
│  └─ core_logic_test.dart           CRC8 / 组帧 / CLASS 映射 / 识别判定单元测试
└─ windows/                          Flutter Windows 桌面脚手架（CMake / runner）
```

## 六、与后端接口对齐

**看板（Bearer 令牌）**

- `POST /api/auth/login`：登录，返回 `{token, user}`；
- `GET  /api/auth/me`：当前登录用户；
- `GET  /api/record/stats?days=1`：今日汇总 + 趋势 + 品种分布；
- `GET  /api/record/list?page=1&page_size=10`：分页记录；
- `POST /api/auth/logout`：退出登录。

**设备采集（X-Device-Token）**

- `GET  /api/health`：健康检查，判断后端是否在线（无需登录）；
- `POST /api/device/frame`：实时帧，请求头 `X-Device-Token`，multipart 字段 `image`（PNG）；
- `POST /api/device/report`：分拣记录，表单 `fruit_type` / `result` / `confidence` / `area`，文件 `image`（PNG）；
- `GET  /uploads/live/latest.jpg`：看板最新一帧静态图，用于界面回显。

字段与口径以后端 `backend/routes/auth.py`、`record.py`、`device.py` 为准。

## 七、常见问题

- **`pub get` 提示 symlink / Developer Mode**：打开 Windows 开发者模式后重试。
- **看板提示「登录已过期」**：令牌失效，重新登录即可。
- **上报被拒 401**：核对设备页内设备令牌与后端 `.env` 的 `DEVICE_TOKEN` 是否完全一致。
- **本地画面出不来**：确认摄像头未被其它程序占用、摄像头序号正确；可点摄像头图标扫描设备列表后重试。
- **串口打不开 / 机械臂不动**：确认串口号、波特率（115200）、控制板已上电；留空串口即不接臂，不影响识别与上报。
- **识别不准**：HSV 阈值在 `core/detector.dart` 的 `defaultFruits` 中按光照微调；最小色块面积可在设备页调整。
- **画面颜色与实物有偏差**：本地预览由 RGB888 帧编码为 PNG，光照 / 白平衡以摄像头实际输出为准。
