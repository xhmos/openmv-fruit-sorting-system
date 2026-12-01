# -*- coding: utf-8 -*-
"""
设备在线状态。

为什么单独放一个模块：
    OpenMV 板子是「哑设备」，它只会上报，不会告诉你自己还活着。
    前端要判断「现在这块板子还在不在」，只能靠「最近一次收到数据是什么时候」。

状态存在进程内存里（不做表）：
    1. 每帧都写库会把数据库打满，而这类状态本来就允许丢；
    2. 进程重启后内存清零，但接口会用数据库里最后一条分拣记录兜底，
       所以重启后不会误报「从没连过设备」。

线程安全：
    Flask 多线程 + SocketIO 后台线程都会调用 touch，用锁保护字典写入。
"""

import threading
import time
from datetime import datetime

_lock = threading.Lock()

# last_report_ts：最近一次 /api/device/report（识别结果上报）
# last_frame_ts ：最近一次 /api/device/frame（实时帧上传）
# 两者任一动作都证明「板子还在」，取较新的那个做在线判定
_state = {
    "last_report_ts": 0.0,
    "last_frame_ts": 0.0,
    "last_ip": "",
    "report_total": 0,
    "boot_ts": time.time(),
}


def touch(kind="report", ip=""):
    """设备有动作时调用。kind = report / frame。"""
    with _lock:
        now = time.time()
        if kind == "frame":
            _state["last_frame_ts"] = now
        else:
            _state["last_report_ts"] = now
            _state["report_total"] += 1
        if ip:
            _state["last_ip"] = str(ip)[:50]


def memory_snapshot():
    """只返回内存里的原始时间戳，供接口和数据库兜底值比较。"""
    with _lock:
        return dict(_state)


def _fmt(ts):
    if not ts:
        return ""
    return datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M:%S")


def build_status(offline_seconds, db_last_ts=0.0, db_last_ip=""):
    """
    组装成前端直接能用的状态。

    db_last_ts：数据库里最后一条分拣记录的时间戳（秒），进程重启后用它兜底，
               否则每次重启前端都会显示「从未收到数据」。
    """
    snap = memory_snapshot()

    last_ts = max(snap["last_report_ts"], snap["last_frame_ts"], db_last_ts or 0.0)
    ip = snap["last_ip"] or db_last_ip or ""

    if not last_ts:
        return {
            "online": False,
            "never": True,
            "last_seen": "",
            "seconds_ago": None,
            "ago_text": "从未收到设备数据",
            "last_ip": "",
            "report_total": snap["report_total"],
            "offline_seconds": offline_seconds,
            "source": "none",
        }

    seconds = max(0, int(time.time() - last_ts))
    online = seconds <= offline_seconds

    # 秒 → 人话，前端不用自己算
    if seconds < 60:
        ago_text = "刚刚"
    elif seconds < 3600:
        ago_text = "%d 分钟前" % (seconds // 60)
    elif seconds < 86400:
        ago_text = "%d 小时前" % (seconds // 3600)
    else:
        ago_text = "%d 天前" % (seconds // 86400)

    return {
        "online": online,
        "never": False,
        "last_seen": _fmt(last_ts),
        "seconds_ago": seconds,
        "ago_text": ago_text,
        "last_ip": ip,
        "report_total": snap["report_total"],
        "offline_seconds": offline_seconds,
        "source": "memory" if snap["last_report_ts"] or snap["last_frame_ts"] else "db",
    }
