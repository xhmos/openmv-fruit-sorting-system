# -*- coding: utf-8 -*-
"""
设备在线状态（按数据流隔离）。

为什么单独放一个模块：
    OpenMV 板子是「哑设备」，它只会上报，不会告诉你自己还活着。
    前端要判断「现在这块板子还在不在」，只能靠「最近一次收到数据是什么时候」。

为什么要按流分开：
    原来只有一份全局时间戳，A 流的板子一上报，B 流的看板也跟着标成「在线」，
    总管理员根本分不清是哪条产线在跑。现在按 stream_id 各记一份。

状态为什么不落库：
    1. 每帧都写库会把数据库打满，而这类状态本来就允许丢；
    2. 重启后由接口用数据库里最后一条分拣记录兜底，不会误报「从没连过设备」。

存储位置（M2 之后）：
    有 Redis 时写 Redis（hash + TTL），多个 gunicorn worker 看到同一份在线态，
    任何一个 worker 处理请求都能给出正确答案；
    没有 Redis 或 Redis 挂了，自动退回进程内字典，行为和单 worker 时一致。
"""

import os
import threading
import time
from datetime import datetime

from utils import kv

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

# Redis key 的 TTL：24 小时。过期后统计归零，在线判定仍有数据库兜底；
# 不设更长是为了让长期下线的流自动释放 Redis 内存。
_TTL = 24 * 3600

# 帧心跳的落盘间隔（秒）。30fps 下每帧都写一次 Redis 是这个接口最大的开销，
# 而在线判定窗口是 120 秒——1 秒写一次完全够用，晚 1 秒离线也看不出来。
# 识别结果（report）不节流：频率本来就低，而且它还要累加计数。
_FRAME_HEARTBEAT_INTERVAL = float(os.getenv("FRAME_HEARTBEAT_INTERVAL", "1.0"))
_last_frame_touch = {}


def _sid(stream_id):
    """统一成整数流 id，空值按 0（全局桶）处理。"""
    if stream_id in (None, "", 0, "0"):
        return 0
    try:
        return int(stream_id)
    except (TypeError, ValueError):
        return 0


def _key(sid):
    return kv.key("dev", sid)


def _as_snapshot(raw):
    """把 Redis 里的字符串字段转回与其他代码一致的数值类型。"""
    if not raw:
        return dict(_FIELDS, report_total=0)
    snap = dict(_FIELDS)
    try:
        snap["last_report_ts"] = float(raw.get("last_report_ts") or 0.0)
        snap["last_frame_ts"] = float(raw.get("last_frame_ts") or 0.0)
        snap["report_total"] = int(float(raw.get("report_total") or 0))
    except (TypeError, ValueError):
        return dict(_FIELDS, report_total=0)
    snap["last_ip"] = raw.get("last_ip") or ""
    return snap


def _bucket(stream_id, create=True):
    """取某个流的内存状态桶；stream_id 为空时返回全局桶。调用方需持有锁。"""
    if stream_id in (None, "", 0, "0"):
        return _global

    key = int(stream_id)
    bucket = _streams.get(key)
    if bucket is None and create:
        bucket = dict(_FIELDS)
        _streams[key] = bucket
    return bucket


def touch(kind="report", ip="", stream_id=None):
    """
    设备有动作时调用。kind = report / frame；stream_id = 设备令牌绑定的流。

    一次上报同时更新「本流桶」和「全局桶」，这样总管理员在不选流的总览视图里
    也能看到全站累计，而不是必须切进某条流才看得到数字。
    """
    sid = _sid(stream_id)
    now = time.time()
    field = "last_frame_ts" if kind == "frame" else "last_report_ts"

    if kind == "frame":
        # 帧心跳节流（M7）：一秒一次已经远小于离线判定窗口，省掉每秒几十次 Redis 往返
        with _lock:
            if now - _last_frame_touch.get(sid, 0.0) < _FRAME_HEARTBEAT_INTERVAL:
                return
            _last_frame_touch[sid] = now

    client = kv.get_client()
    if client is not None:
        try:
            pipe = client.pipeline()
            targets = [_key(sid)]
            if sid != 0:
                targets.append(_key(0))
            for idx, target in enumerate(targets):
                pipe.hset(target, field, now)
                if ip:
                    pipe.hset(target, "last_ip", str(ip)[:50])
                # 帧不计数：5 fps 下 report_total 会变成噪音，只有识别结果才算一次
                if kind != "frame":
                    pipe.hincrby(target, "report_total", 1)
                pipe.expire(target, _TTL)
            pipe.execute()
            return
        except Exception as exc:
            kv.mark_failed(exc)

    # ---------- 进程内降级 ----------
    with _lock:
        target = _bucket(stream_id)
        if kind == "frame":
            target["last_frame_ts"] = now
        else:
            target["last_report_ts"] = now
            target["report_total"] += 1
        if ip:
            target["last_ip"] = str(ip)[:50]

        if sid != 0:
            _global["last_report_ts"] = now
            if kind == "frame":
                _global["last_frame_ts"] = now
            else:
                _global["report_total"] += 1
            if ip:
                _global["last_ip"] = str(ip)[:50]


def memory_snapshot(stream_id=None):
    """返回指定流（为空则全局）的状态快照，供接口和数据库兜底值比较。"""
    sid = _sid(stream_id)

    client = kv.get_client()
    if client is not None:
        try:
            raw = client.hgetall(_key(sid))
            return _as_snapshot(raw)
        except Exception as exc:
            kv.mark_failed(exc)

    with _lock:
        bucket = _bucket(stream_id, create=False)
        if bucket is None:
            return dict(_FIELDS, report_total=0)
        return dict(bucket)


def known_stream_ids():
    """
    进程内记录过状态的流 id 列表。

    只在没有 Redis 时才准（那时状态就在本进程字典里）；
    /api/metrics 拿它做降级汇总，有 Redis 时走 kv 扫描，不看这里。
    """
    with _lock:
        return list(_streams.keys())


def backend_name():
    """当前状态存在哪：redis / memory。给 /api/metrics 之类的可观测接口用。"""
    return "redis" if kv.available() else "memory"


def _fmt(ts):
    if not ts:
        return ""
    return datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M:%S")


def build_status(offline_seconds, db_last_ts=0.0, db_last_ip="", stream_id=None):
    """
    组装成前端直接能用的状态。

    db_last_ts：数据库里最后一条分拣记录的时间戳（秒）。Redis 过期或进程重启后用它兜底，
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
        "source": backend_name() if snap["last_report_ts"] or snap["last_frame_ts"] else "db",
        "stream_id": stream_id,
    }
