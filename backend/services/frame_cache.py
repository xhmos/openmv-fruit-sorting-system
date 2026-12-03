# -*- coding: utf-8 -*-
"""
最新帧的短期缓存（M7）。

为什么要有这一层：
    `/api/device/frame` 每来一帧就覆盖写一次磁盘，`/api/device/stream` 的每个
    浏览器连接每秒要读十几二十次同一个文件。10 个看板同时开着就是每秒几百次
    磁盘读——数据在 page cache 里，但这些 syscall 和 GIL 切换全落在 eventlet 的
    协程里，帧率上不去。

    改成：上传时顺手把这一帧塞进 Redis（TTL 5 秒），MJPEG 优先从内存取；
    Redis 没配 / 过期了 / 抖了，一律回退读磁盘文件，画面不会因为这一层挂掉。

键：`openmv:frame:<stream_id>`，值是 base64 后的 JPEG。
为什么 base64：kv 的连接是 decode_responses=True，二进制存进去读出来会被当字符串
解码，JPEG 必然解不开。base64 多出的那一点 CPU 远小于一次磁盘 IO 和一次 multipart 解析。
"""

import base64
import logging

from config import Config
from utils import kv

logger = logging.getLogger(__name__)


def _key(stream_id):
    return kv.key("frame", int(stream_id) if stream_id else 0)


def put(stream_id, data: bytes) -> bool:
    """缓存一帧；没 Redis 时返回 False（调用方照常落盘，不影响功能）。"""
    client = kv.get_client()
    if client is None or not data:
        return False
    try:
        client.set(_key(stream_id), base64.b64encode(data), ex=Config.FRAME_TTL_SECONDS)
        return True
    except Exception as exc:
        kv.mark_failed(exc)
        return False


def get(stream_id):
    """取最近一帧的原始字节；没有就返回 None。"""
    client = kv.get_client()
    if client is None:
        return None
    try:
        raw = client.get(_key(stream_id))
    except Exception as exc:
        kv.mark_failed(exc)
        return None
    if not raw:
        return None
    try:
        return base64.b64decode(raw)
    except Exception:
        logger.warning("帧缓存内容损坏，回退读磁盘 stream_id=%s", stream_id)
        return None


def drop(stream_id) -> None:
    """清掉某条流的缓存帧（停采集 / 切流时用；失败无关紧要，它自己会过期）。"""
    client = kv.get_client()
    if client is None:
        return
    try:
        client.delete(_key(stream_id))
    except Exception:
        pass
