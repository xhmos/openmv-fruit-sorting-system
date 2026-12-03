# -*- coding: utf-8 -*-
"""
设备在线状态（按数据流隔离）。

为什么单独放一个模块：
    OpenMV 板子是「哑设备」，它只会上报，不会告诉你自己还活着。
    前端要判断「现在这块板子还在不在」，只能靠「最近一次收到数据是什么时候」。

为什么要按流分开：
    原来只有一份全局时间戳，A 流的板子一上报，B 流的看板也跟着标成「在线」，
    总管理员根本分不清是哪条产线在跑。现在按 stream_id 各记一份。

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

# 每个桶的结构：
# last_report_ts：最近一次 /api/device/report（识别结果上报）
# last_frame_ts ：最近一次 /api/device/frame（实时帧上传）
# 两者任一动作都证明「板子还在」，取较新的那个做在线判定
_FIELDS = {
    "last_report_ts": 0.0,
    "last_frame_ts": 0.0,
    "last_ip": "",
    "report_total": 0,
}

# 全局聚合（总管理员不选流时的总览）
_global = dict(_FIELDS, boot_ts=time.time())

# 各数据流各自的计数：{stream_id: {...}}
_streams = {}


def _bucket(stream_id, create=True):
    """取某个流的状态桶；stream_id 为空时返回全局桶。调用方需持有锁。"""
    if stream_id in (None, "", 0):
        return _global

    key = int(stream_id)
    bucket = _streams.get(key)
    if bucket is None and create:
        bucket = dict(_FIELDS)
        _streams[key] = bucket
    return bucket


def touch(kind="report", ip="", stream_id=None):
    """设备有动作时调用。kind = report / frame;stream_id = 设备令牌绑定的流。"""
    with _lock:
        now = time.time()
        target = _bucket(stream_id)
        if kind == "frame":
            target["last_frame_ts"] = now
        else:
            target["last_report_ts"] = now
            target["report_total"] += 1
        if ip:
            target["last_ip"] = str(ip)[:50]

        # 全局桶同时累加，总管理员看全量视图时才有总数
        if stream_id not in (None, "", 0):
            _global["last_report_ts"] = now
            if kind == "frame":
                _global["last_frame_ts"] = now
            else:
                _global["report_total"] += 1
            if ip:
                _global["last_ip"] = str(ip)[:50]


def memory_snapshot(stream_id=None):
    """返回指定流（为空则全局）的内存原始时间戳，供接口和数据库兜底值比较。"""
    with _lock:
        bucket = _bucket(stream_id, create=False)
        if bucket is None:
            return dict(_FIELDS, report_total=0)
        return dict(bucket)


def _fmt(ts):
    if not ts:
        return ""
    return datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M:%S")


def build_status(offline_seconds, db_last_ts=0.0, db_last_ip="", stream_id=None):
    """
    组装成前端直接能用的状态。

    db_last_ts：数据库里最后一条分拣记录的时间戳（秒），进程重启后用它兜底，
               否则每次重启前端都会显示「从未收到数据」。
    stream_id：指定流时只看这条流的数据；为空时看全局汇总。
    """
    snap = memory_snapshot(stream_id)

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
            "stream_id": stream_id,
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
        "stream_id": stream_id,
    }
