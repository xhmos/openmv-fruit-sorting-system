# -*- coding: utf-8 -*-
"""
分拣记录批量写（M5）。

为什么改：
    原来每条分拣记录都走一次 `db.session.commit()`，一次 commit 就是一次磁盘
    fsync，MySQL 的写入吞吐基本被这个动作卡死（几百条/秒就到顶）。
    现在先攒批：攒够 WRITE_BATCH_SIZE 条，或距上次落库超过 WRITE_BATCH_MS 毫秒，
    就一次性 add_all + commit，把事务次数压下来两个数量级。

三条硬约束：
    1. 先落库再推送：广播放在 commit 成功之后，否则前端会看到库里根本没有的记录；
    2. 失败不能静默丢：整批写进 logs/write_failed/*.jsonl，重启后用 replay_failed() 重放；
    3. 进程退出要 flush：atexit 注册，避免 gunicorn 重启把队列里的记录带走。

回滚：WRITE_BATCH_SIZE=1、WRITE_BATCH_MS=0，等价于退回逐条写。
"""

import atexit
import json
import logging
import os
import threading
import time
from datetime import datetime

from config import Config
from extensions import db
from models import SortRecord
from utils import kv

logger = logging.getLogger(__name__)

_queue = []
_lock = threading.Lock()
_wake = threading.Event()
_thread = None
_app = None


def _failed_dir():
    """失败批次的落盘目录，放在上传目录的兄弟位置（都在容器里可写）。"""
    return os.path.join(os.path.dirname(Config.UPLOAD_FOLDER), "logs", "write_failed")


def init_app(app):
    """保存应用引用并注册退出前的兜底 flush。"""
    global _app
    _app = app
    atexit.register(_atexit_flush)
    logger.info(
        "批量写已启用：每批 %d 条 / 最长 %d ms（设 1 条即退回逐条写）",
        Config.WRITE_BATCH_SIZE,
        Config.WRITE_BATCH_MS,
    )
    # 启动即起线程并报一次队列长度：
    # metrics 要能看到 4 个 worker 各自的积压，不能等第一条记录进来才开始报
    _ensure_thread()
    _publish_pending(force=True)


def _atexit_flush():
    try:
        flush()
    except Exception as exc:  # 进程退出阶段不能再抛异常
        logger.error("退出前 flush 失败：%s", exc)


def pending():
    """队列里还有多少条没落库（给运维和测试看）。"""
    with _lock:
        return len(_queue)


_last_publish = 0.0


def _publish_pending(force=False):
    """
    把本进程的队列长度写进 Redis（key 带 pid，TTL 15 秒）。

    为什么要写 Redis：4 个 worker 各有各的队列，/api/metrics 请求落在哪个 worker
    就只能看到那一份。每个进程各报一份，汇总相加才是全站积压。
    没有 Redis 时什么也不做，metrics 那边会退回只报本进程的数字。
    """
    global _last_publish
    client = kv.get_client()
    if client is None:
        return
    now = time.time()
    if not force and now - _last_publish < 5:
        return
    _last_publish = now
    try:
        client.set(kv.key("wq", os.getpid()), pending(), ex=15)
    except Exception as exc:
        logger.warning("队列长度上报失败：%s", str(exc)[:60])


def aggregate_pending():
    """全站写队列积压：有 Redis 时汇总各进程的上报，没有就只报本进程。"""
    client = kv.get_client()
    if client is None:
        return {"total": pending(), "processes": 1, "source": "memory"}

    total, processes = 0, 0
    try:
        for k in client.scan_iter(match=kv.key("wq", "*"), count=100):
            value = client.get(k)
            if value is None:
                continue
            total += int(float(value))
            processes += 1
    except Exception as exc:
        logger.warning("队列汇总失败：%s", str(exc)[:60])
        return {"total": pending(), "processes": 1, "source": "memory"}

    if not processes:
        return {"total": pending(), "processes": 1, "source": "redis"}
    return {"total": total, "processes": processes, "source": "redis"}


def failed_batches():
    """待重放的失败批次数（一个 jsonl 文件就是一批）。"""
    path = _failed_dir()
    if not os.path.isdir(path):
        return 0
    try:
        return sum(1 for name in os.listdir(path) if name.endswith(".jsonl"))
    except OSError:
        return 0


def contains_seq(stream_id, device_seq):
    """同一个设备序号是否已经在待写队列里（配合库内查询做幂等）。"""
    with _lock:
        return any(
            r.stream_id == stream_id and r.device_seq == device_seq for r in _queue
        )


def add(record):
    """
    放进待写队列。返回当前排队长度。

    调用方不需要关心返回值，它的存在只是为了测试时能断言。
    """
    with _lock:
        _queue.append(record)
        size = len(_queue)

    _ensure_thread()
    if size >= max(1, int(Config.WRITE_BATCH_SIZE or 1)):
        # 满批了，叫醒后台线程立刻落库，不等下一个 tick
        _wake.set()
    return size


def _ensure_thread():
    """后台 flush 线程按需启动；eventlet 下 monkey patch 会把它变成 greenlet。"""
    global _thread
    if _thread is not None and _thread.is_alive():
        return
    with _lock:
        if _thread is not None and _thread.is_alive():
            return
        _thread = threading.Thread(target=_loop, name="write-buffer", daemon=True)
        _thread.start()


def _loop():
    interval = max(0.05, float(Config.WRITE_BATCH_MS or 0) / 1000.0)
    while True:
        _wake.wait(timeout=interval)
        _wake.clear()
        try:
            flush()
        except Exception as exc:
            # 单次失败已经在 flush 内部落盘兜底，这里只防止线程死掉
            logger.error("批量写线程异常：%s", exc)
        # 每轮顺带报一次队列长度（内部 5 秒节流），给 /api/metrics 汇总用
        _publish_pending()


def flush():
    """
    把当前队列一次性落库。返回本次写入条数（0 表示没货或失败）。

    失败时整批转存 jsonl，不重试——重试会把请求线程和后台线程一起拖住，
    交给 replay_failed() 在下次启动或人工触发时重放更可控。
    """
    if _app is None:
        logger.warning("批量写未初始化应用，跳过 flush")
        return 0

    with _lock:
        if not _queue:
            return 0
        batch = list(_queue)
        del _queue[:]

    try:
        with _app.app_context():
            db.session.add_all(batch)
            db.session.commit()
            _broadcast(batch)
        return len(batch)
    except Exception as exc:
        logger.error("批量写失败（%d 条）：%s，整批转存待重放", len(batch), exc)
        try:
            with _app.app_context():
                db.session.rollback()
        except Exception:
            pass
        _dump_failed(batch)
        return 0


def _broadcast(records):
    """落库成功后推送：先入库再通知，前端就不会收到查不到的记录。"""
    from utils.realtime import broadcast_record

    for r in records:
        payload = r.to_dict()
        payload["img_url"] = "/uploads/%s" % r.img_path if r.img_path else ""
        broadcast_record(payload, r.stream_id)


def _dump_failed(records):
    """整批写失败时落盘，保证一条都不丢。"""
    try:
        folder = _failed_dir()
        os.makedirs(folder, exist_ok=True)
        name = time.strftime("%Y%m%d-%H%M%S") + "-%03d.jsonl" % (int(time.time() * 1000) % 1000)
        path = os.path.join(folder, name)
        with open(path, "w", encoding="utf-8") as fh:
            for r in records:
                fh.write(
                    json.dumps(
                        {
                            "stream_id": r.stream_id,
                            "fruit_type": r.fruit_type,
                            "result": r.result,
                            "confidence": float(r.confidence or 0),
                            "area": int(r.area or 0),
                            "img_path": r.img_path or "",
                            "device_seq": r.device_seq,
                            "create_time": r.create_time.strftime("%Y-%m-%d %H:%M:%S")
                            if r.create_time
                            else None,
                        },
                        ensure_ascii=False,
                    )
                    + "\n"
                )
        logger.warning("批量写失败，%d 条已转存 %s", len(records), path)
    except Exception as exc:
        logger.critical("转存失败日志也失败了：%s（本批 %d 条丢失）", exc, len(records))


def replay_failed():
    """
    重放 logs/write_failed 下的批次。

    返回 (成功条数, 失败批数)。成功的文件会被删除，失败的保留等下次再试。
    调用方需自行处于 app 上下文（命令行入口已处理好）。
    """
    folder = _failed_dir()
    if not os.path.isdir(folder):
        return 0, 0

    total, failed = 0, 0
    for name in sorted(os.listdir(folder)):
        if not name.endswith(".jsonl"):
            continue
        path = os.path.join(folder, name)
        rows = []
        try:
            with open(path, "r", encoding="utf-8") as fh:
                for line in fh:
                    line = line.strip()
                    if line:
                        rows.append(json.loads(line))
        except Exception as exc:
            logger.error("读取待重放文件 %s 失败：%s", path, exc)
            failed += 1
            continue

        if not rows:
            os.remove(path)
            continue

        try:
            objs = []
            for row in rows:
                ct = row.get("create_time")
                objs.append(
                    SortRecord(
                        stream_id=row.get("stream_id"),
                        fruit_type=row.get("fruit_type") or "unknown",
                        result=row.get("result") or "good",
                        confidence=float(row.get("confidence") or 0),
                        area=int(row.get("area") or 0),
                        img_path=row.get("img_path") or "",
                        device_seq=row.get("device_seq"),
                        create_time=datetime.strptime(ct, "%Y-%m-%d %H:%M:%S") if ct else datetime.now(),
                    )
                )
            db.session.add_all(objs)
            db.session.commit()
            total += len(objs)
            os.remove(path)
            logger.info("已重放 %d 条（%s）", len(objs), name)
        except Exception as exc:
            db.session.rollback()
            logger.error("重放 %s 失败：%s", path, exc)
            failed += 1

    return total, failed


if __name__ == "__main__":
    # 用法：在 backend 目录下执行 python -m services.write_buffer
    from app import app

    with app.app_context():
        ok, bad = replay_failed()
        print("重放完成：写回 %d 条，失败 %d 批" % (ok, bad))
