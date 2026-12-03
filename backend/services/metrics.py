# -*- coding: utf-8 -*-
"""
运行指标采集（M9）。

为什么不装 Prometheus / Grafana：
    这套系统跑在一台小机器上，再起两个服务先把内存吃掉了；
    但答辩需要"看得见数字"。这里用最省的办法：请求只在内存里加整数，
    每 5 秒把增量推给 Redis 的 10 秒桶，过期自动清，多 worker 自然汇总成一份。

三条约束（改动前先读）：
    1. record() 绝不能碰 Redis。它是每个请求都要走的热路径，
       一旦在这里同步写 Redis，QPS 高的时候"监控"会比业务先成为瓶颈；
    2. 推给 Redis 的是「增量」，不是绝对值。多 worker 各推各的，
       汇总时把桶相加，不需要知道有几个 worker；
    3. Redis 不可用时不装全站：只报本进程自启动以来的累计，source 标成 memory。
"""

import logging
import threading
import time

from utils import kv

logger = logging.getLogger(__name__)

# 进程启动时刻：uptime 和"内存模式"的 QPS 分母都用它
BOOT_TS = time.time()

# 超过这个耗时的请求记一次 slow（只用于展示，不做告警）
SLOW_MS = 300.0

_BUCKET_SECONDS = 10   # 时间桶粒度
_BUCKET_TTL = 180      # 桶保留 3 分钟，够统计 1 分钟窗口
_PUSH_EVERY = 5.0      # 每 5 秒推一次，与桶粒度错开
_WINDOW_SECONDS = 60   # 面板展示的统计窗口

_lock = threading.Lock()
_win = {"req": 0, "err": 0, "slow": 0, "ms": 0.0}
_life = {"req": 0, "err": 0, "slow": 0}
_last_push = time.time()


def record(status_code, elapsed_ms):
    """每个请求结束时调用（在 app.after_request 里）。只加内存计数。"""
    global _last_push

    err = 1 if (status_code or 0) >= 500 else 0
    slow = 1 if (elapsed_ms or 0) >= SLOW_MS else 0

    with _lock:
        _win["req"] += 1
        _win["err"] += err
        _win["slow"] += slow
        _win["ms"] += float(elapsed_ms or 0)
        _life["req"] += 1
        _life["err"] += err
        _life["slow"] += slow
        due = time.time() - _last_push >= _PUSH_EVERY

    if due:
        _push()


def _push():
    """把本进程攒下的增量写进当前 10 秒桶。失败只记日志，不影响请求。"""
    global _last_push
    client = kv.get_client()
    if client is None:
        return

    with _lock:
        if not _win["req"]:
            _last_push = time.time()
            return
        payload = dict(_win)
        _win.update(req=0, err=0, slow=0, ms=0.0)
        _last_push = time.time()

    try:
        bucket = int(time.time() // _BUCKET_SECONDS)
        key = kv.key("metrics", bucket)
        pipe = client.pipeline()
        pipe.hincrby(key, "req", payload["req"])
        pipe.hincrby(key, "err", payload["err"])
        pipe.hincrby(key, "slow", payload["slow"])
        pipe.hincrbyfloat(key, "ms", payload["ms"])
        pipe.expire(key, _BUCKET_TTL)
        pipe.execute()
    except Exception as exc:
        logger.warning("指标上报失败：%s", str(exc)[:60])


def request_snapshot():
    """最近 1 分钟的请求量、错误、慢请求与平均耗时。"""
    client = kv.get_client()

    if client is None:
        # 没有 Redis：只能报本进程自启动以来的累计，别假装是全站
        with _lock:
            life = dict(_life)
        uptime = max(1.0, time.time() - BOOT_TS)
        return {
            "window_seconds": int(uptime),
            "total": life["req"],
            "qps": round(life["req"] / uptime, 2),
            "errors": life["err"],
            "slow": life["slow"],
            "avg_ms": round(_win["ms"] / _win["req"], 1) if _win["req"] else 0.0,
            "source": "memory",
            "note": "未启用 Redis，仅统计本进程自启动以来的累计",
        }

    now_bucket = int(time.time() // _BUCKET_SECONDS)
    span = _WINDOW_SECONDS // _BUCKET_SECONDS
    keys = [kv.key("metrics", b) for b in range(now_bucket - span + 1, now_bucket + 1)]

    try:
        pipe = client.pipeline()
        for k in keys:
            pipe.hgetall(k)
        rows = pipe.execute()
    except Exception as exc:
        logger.warning("指标读取失败：%s", str(exc)[:60])
        return {
            "window_seconds": _WINDOW_SECONDS,
            "total": 0, "qps": 0.0, "errors": 0, "slow": 0, "avg_ms": 0.0,
            "source": "redis",
            "note": "指标读取失败",
        }

    req = err = slow = 0
    total_ms = 0.0
    for row in rows:
        if not row:
            continue
        req += int(float(row.get("req") or 0))
        err += int(float(row.get("err") or 0))
        slow += int(float(row.get("slow") or 0))
        total_ms += float(row.get("ms") or 0.0)

    return {
        "window_seconds": _WINDOW_SECONDS,
        "total": req,
        "qps": round(req / _WINDOW_SECONDS, 2),
        "errors": err,
        "slow": slow,
        "avg_ms": round(total_ms / req, 1) if req else 0.0,
        "source": "redis",
        "note": "",
    }


def db_check():
    """SELECT 1 探活，顺带给一个延迟数字。失败不抛异常，交给调用方决定怎么响应。"""
    from sqlalchemy import text

    from extensions import db

    t0 = time.perf_counter()
    try:
        db.session.execute(text("SELECT 1"))
        return {"ok": True, "latency_ms": round((time.perf_counter() - t0) * 1000, 2)}
    except Exception as exc:
        return {"ok": False, "latency_ms": None, "error": str(exc)[:120]}
    finally:
        # 探活用的连接用完就还回去，避免失败时把坏连接留在会话里
        try:
            db.session.remove()
        except Exception:
            pass


def redis_check():
    """PING 探活。这里失败是真失败，可以降级：后续状态改走进程内。"""
    if not kv.configured():
        # 本地开发常常没配 Redis，不算故障；线上配了连不上才算
        return {
            "ok": True,
            "mode": "memory",
            "latency_ms": None,
            "note": "未配置 Redis，使用进程内状态",
        }

    client = kv.get_client()
    if client is None:
        return {"ok": False, "mode": "redis", "latency_ms": None, "error": "无法建立连接"}

    t0 = time.perf_counter()
    try:
        client.ping()
        return {
            "ok": True,
            "mode": "redis",
            "latency_ms": round((time.perf_counter() - t0) * 1000, 2),
        }
    except Exception as exc:
        kv.mark_failed(exc)
        return {"ok": False, "mode": "redis", "latency_ms": None, "error": str(exc)[:120]}


def _buckets_by_stream():
    """各流的状态桶：有 Redis 时扫 Redis，没有就读进程内字典。返回 (数据, 是否被截断)。"""
    from services import device_state

    client = kv.get_client()
    if client is None:
        data = {}
        for sid in device_state.known_stream_ids():
            snap = device_state.memory_snapshot(sid)
            data[sid] = {
                "last_report_ts": snap.get("last_report_ts", 0.0),
                "last_frame_ts": snap.get("last_frame_ts", 0.0),
                "report_total": snap.get("report_total", 0),
                "last_ip": snap.get("last_ip", ""),
            }
        return data, False

    ids, data, truncated = [], {}, False
    try:
        for k in client.scan_iter(match=kv.key("dev", "*"), count=200):
            suffix = str(k).rsplit(":", 1)[-1]
            if suffix.isdigit():
                ids.append(int(suffix))
            if len(ids) >= 2000:
                truncated = True
                break
        if ids:
            pipe = client.pipeline()
            for sid in ids:
                pipe.hgetall(kv.key("dev", sid))
            for sid, row in zip(ids, pipe.execute()):
                if not row:
                    continue
                data[sid] = {
                    "last_report_ts": float(row.get("last_report_ts") or 0.0),
                    "last_frame_ts": float(row.get("last_frame_ts") or 0.0),
                    "report_total": int(float(row.get("report_total") or 0)),
                    "last_ip": row.get("last_ip") or "",
                }
    except Exception as exc:
        logger.warning("读取各流状态失败：%s", str(exc)[:60])
    return data, truncated


def streams_snapshot(offline_seconds, limit=30):
    """
    各数据流的在线情况。

    只统计「有过上报记录」的流（Redis 里存在 dev 桶），不去遍历 Stream 全表：
    流数上万时逐流查一次会把 metrics 自己变成慢接口。
    """
    from sqlalchemy import func

    from models import Stream
    from extensions import db

    data, truncated = _buckets_by_stream()
    now = time.time()

    items = []
    for sid, bucket in data.items():
        if sid == 0:
            continue
        last_ts = max(bucket["last_report_ts"], bucket["last_frame_ts"])
        online = (now - last_ts) <= offline_seconds if last_ts else False
        items.append(
            {
                "stream_id": sid,
                "online": online,
                "last_seen_seconds": int(now - last_ts) if last_ts else None,
                "report_total": bucket["report_total"],
                "last_ip": bucket["last_ip"],
            }
        )

    online_count = sum(1 for i in items if i["online"])
    # 排序：在线的排前面，同类里最近有上报的排前面，从未上报的沉到最后
    # （True/False 直接比会排反，所以显式换成 0/1）
    items.sort(
        key=lambda i: (
            0 if i["online"] else 1,
            i["last_seen_seconds"] if i["last_seen_seconds"] is not None else 10 ** 9,
        )
    )

    # 补流名：只对有状态的这些流查一次，不扫全表
    if items:
        rows = db.session.execute(
            db.select(Stream.id, Stream.name).where(
                Stream.id.in_([i["stream_id"] for i in items[:limit]])
            )
        ).all()
        name_map = {r[0]: r[1] for r in rows}
        for item in items[:limit]:
            item["name"] = name_map.get(item["stream_id"], "")

    total_streams = db.session.execute(db.select(func.count(Stream.id))).scalar() or 0

    return {
        "total": int(total_streams),
        "active": len(items),
        "online": online_count,
        "truncated": truncated,
        "items": items[:limit],
    }
