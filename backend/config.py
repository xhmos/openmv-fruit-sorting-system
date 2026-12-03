# -*- coding: utf-8 -*-
"""全局配置：数据库、密钥、上传限制、跨域白名单。"""

import os
import socket
from urllib.parse import quote_plus

from dotenv import load_dotenv

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
load_dotenv(os.path.join(BASE_DIR, ".env"))


def _local_frontend_origins(port="5173"):
    """
    把本机各网卡的 IPv4 对应的前端地址加入跨域白名单。

    原因：用局域网 IP（如 http://10.153.180.220:5173）在手机或另一台电脑上打开时，
    浏览器发出的 Origin 就是那个地址，只靠 localhost / 127.0.0.1 会被 CORS 拦住。

    注意安全边界：只加「本机自己的地址 + 固定前端端口」，不是放 *，
    evil.com 之类的第三方来源仍然会被拒绝。
    """
    ips = set()
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ips.add(info[4][0])
    except OSError:
        pass
    try:
        # 不实际发包，只让系统选出默认出口网卡，拿到它的地址
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        probe.connect(("8.8.8.8", 80))
        ips.add(probe.getsockname()[0])
        probe.close()
    except OSError:
        pass
    ips.add("127.0.0.1")
    # 169.254.x.x 是链路本地地址，没有实际用途
    return [f"http://{ip}:{port}" for ip in sorted(ips) if not ip.startswith("169.254.")]


def _build_cors_origins():
    origins = [
        o.strip()
        for o in os.getenv(
            "CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173"
        ).split(",")
        if o.strip()
    ]
    for extra in _local_frontend_origins():
        if extra not in origins:
            origins.append(extra)
    return origins


class Config:
    # ---------- 基础 ----------
    SECRET_KEY = os.getenv("SECRET_KEY", "dev-secret-key")
    JWT_SECRET = os.getenv("JWT_SECRET", SECRET_KEY)
    JWT_EXPIRE_HOURS = int(os.getenv("JWT_EXPIRE_HOURS", "8"))

    # ---------- MySQL ----------
    DB_USER = os.getenv("DB_USER", "root")
    DB_PASSWORD = os.getenv("DB_PASSWORD", "")
    DB_HOST = os.getenv("DB_HOST", "127.0.0.1")
    DB_PORT = os.getenv("DB_PORT", "3306")
    DB_NAME = os.getenv("DB_NAME", "openmv_ai")

    SQLALCHEMY_DATABASE_URI = (
        f"mysql+pymysql://{DB_USER}:{quote_plus(DB_PASSWORD)}"
        f"@{DB_HOST}:{DB_PORT}/{DB_NAME}?charset=utf8mb4"
    )
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    # 多 worker 后连接数是乘法：4 worker × (5 常驻 + 5 峰值) ≈ 40 条，
    # 不设上限的话默认 5+10 会变成 60 条，加上 MySQL 自己的开销容易顶到 max_connections。
    SQLALCHEMY_ENGINE_OPTIONS = {
        "pool_pre_ping": True,
        "pool_recycle": 280,
        "pool_size": int(os.getenv("DB_POOL_SIZE", "5")),
        "max_overflow": int(os.getenv("DB_MAX_OVERFLOW", "5")),
    }

    # ---------- 设备接入令牌（OpenMV 上报用） ----------
    DEVICE_TOKEN = os.getenv("DEVICE_TOKEN", "openmv-device-2026")

    # ---------- 机械臂（YH-24 / Yeahbot）串口 ----------
    # ARM_PORT 留空时不打开串口，只在日志打印本该下发的动作指令（演练用）。
    ARM_PORT = os.getenv("ARM_PORT", "")
    ARM_BAUD = int(os.getenv("ARM_BAUD", "115200"))
    ARM_COOLDOWN_MS = int(os.getenv("ARM_COOLDOWN_MS", "4000"))
    # True 时即使连上串口也只打印不发送，防止调试时机械臂乱动
    ARM_DRY_RUN = os.getenv("ARM_DRY_RUN", "1").lower() in ("1", "true", "yes", "on")


    # ---------- 上传 ----------
    UPLOAD_FOLDER = os.path.join(BASE_DIR, "uploads")
    ALLOWED_EXTENSIONS = {"jpg", "jpeg", "png"}
    MAX_IMAGE_BYTES = 2 * 1024 * 1024
    MAX_CONTENT_LENGTH = 3 * 1024 * 1024

    # ---------- 实时帧（M7） ----------
    # 帧上传最多留这么多字节，raw body 超过直接 413，连解码都不做
    MAX_FRAME_BYTES = int(os.getenv("MAX_FRAME_BYTES", str(2 * 1024 * 1024)))
    # 最新帧在 Redis 里留多少秒：MJPEG 优先读内存，TTL 就是"多久没新帧就回读磁盘"
    FRAME_TTL_SECONDS = int(os.getenv("FRAME_TTL_SECONDS", "5"))

    # ---------- 跨域白名单 ----------
    # .env 里配置的来源 + 本机各网卡地址对应的前端(5173)，仍然不使用 *
    CORS_ORIGINS = _build_cors_origins()

    # ---------- 安全审计 ----------
    # 同一来源 + 同一类型 + 同一路径在多少秒内合并成一条记录（只把次数 +1）
    # 扫描器一秒能发几十个请求，窗口太小会把 security_event 表写爆
    SECURITY_MERGE_WINDOW = int(os.getenv("SECURITY_MERGE_WINDOW", "60"))
    # 安全事件保留天数，超出的由每日清理线程删除
    SECURITY_EVENT_KEEP_DAYS = int(os.getenv("SECURITY_EVENT_KEEP_DAYS", "90"))
    # 安全事件表条数硬上限：超过后从最旧的记录开始淘汰，防止被高频扫描写爆库；0 表示不限制
    SECURITY_EVENT_MAX_ROWS = int(os.getenv("SECURITY_EVENT_MAX_ROWS", "5000"))

    # ---------- 设备在线判定 ----------
    # 超过这么多秒没有任何上报（分拣结果或实时帧），就在看板上标成离线。
    # 板端默认 5 秒一帧，120 秒足够容忍几次网络抖动。
    DEVICE_OFFLINE_SECONDS = int(os.getenv("DEVICE_OFFLINE_SECONDS", "120"))

    # ---------- 录像保留 ----------
    # 摄像头直连模式的录像文件没人主动删，靠清理线程按天数和数量兜底
    VIDEO_RETENTION_DAYS = int(os.getenv("VIDEO_RETENTION_DAYS", "30"))
    VIDEO_MAX_FILES = int(os.getenv("VIDEO_MAX_FILES", "300"))

    # ---------- 首次启动自动创建的管理员 ----------
    DEFAULT_ADMIN_USER = os.getenv("DEFAULT_ADMIN_USER", "admin")
    DEFAULT_ADMIN_PASSWORD = os.getenv("DEFAULT_ADMIN_PASSWORD", "admin123")

    # ---------- 开放注册名额 ----------
    # 允许通过注册接口创建的数据流（一级管理员）总数上限，不含系统默认流；
    # 达到上限后新注册被拒绝，防止被刷出大量账号 / 数据流把数据库撑爆；0 表示不限制
    MAX_REGISTER_STREAMS = int(os.getenv("MAX_REGISTER_STREAMS", "20"))

    # ---------- 每流二级操作员上限 ----------
    # 这里是全局默认值：总管理员可在安全中心改 system_config 里的同名键，
    # 一级管理员可在本流范围内部把本流上限调低（但不得超过这里的全局值）。
    # 优先级：流内配置 > 全局配置 > 本默认值。0 表示不限制。
    MAX_OPERATORS_PER_STREAM = int(os.getenv("MAX_OPERATORS_PER_STREAM", "4"))

    # ---------- 分拣记录批量写（M5） ----------
    # 攒够这么多条，或距上次落库超过这么多毫秒，就一次性提交。
    # 一条一 commit 时，吞吐上限基本被 fsync 卡住；攒批后事务次数降两个数量级。
    # 回滚方式：WRITE_BATCH_SIZE=1、WRITE_BATCH_MS=0，等价于逐条写。
    WRITE_BATCH_SIZE = int(os.getenv("WRITE_BATCH_SIZE", "100"))
    WRITE_BATCH_MS = int(os.getenv("WRITE_BATCH_MS", "200"))

    # ---------- 统计结果缓存（M6） ----------
    # /api/record/stats 每次请求要做 4 组聚合（今日总数、今日良品、趋势分桶、品种分布），
    # 看板每收到一条推送就刷新一次，不缓存的话数据库会被自己刷死。
    # 5 分钟太长（演示时「刚分拣的果子没算进去」会被追问），默认 60 秒：
    # 配合前端「快照 + 增量合并」，数字不会倒退，最多晚 1 分钟计入。
    # 回滚方式：STATS_CACHE_TTL=0，直接查库。
    STATS_CACHE_TTL = int(os.getenv("STATS_CACHE_TTL", "60"))
