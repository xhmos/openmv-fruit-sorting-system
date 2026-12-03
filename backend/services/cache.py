# -*- coding: utf-8 -*-
"""
接口结果缓存（M6）。

只服务于「算一次、大家看同一份」的聚合接口（目前是 /api/record/stats）。
和 utils/kv 的关系：
    kv 负责连接与降级，这里只负责把 dict 存进去、取出来。

两条刻意为之的规则：
    1. 缓存失败只记一条 warning，不调 kv.mark_failed。
       mark_failed 会把整个进程的在线态、采集归属全部降级到进程内，
       为了一个统计缓存把核心运行态一起降级，是明显的过度反应；
    2. TTL 为 0 时整段跳过，等同于「直查数据库」的回滚开关。
"""

import json
import logging

from utils import kv

logger = logging.getLogger(__name__)


def get_json(name):
    """取缓存。未命中、Redis 不可用、内容损坏一律返回 None，调用方直接查库。"""
    client = kv.get_client()
    if client is None:
        return None
    try:
        raw = client.get(kv.key("cache", name))
    except Exception as exc:
        logger.warning("统计缓存读取失败：%s", str(exc)[:60])
        return None
    if not raw:
        return None
    try:
        return json.loads(raw)
    except ValueError:
        return None


def set_json(name, value, ttl):
    """写缓存。ttl <= 0 表示不缓存。"""
    if not ttl or ttl <= 0:
        return
    client = kv.get_client()
    if client is None:
        return
    try:
        client.setex(kv.key("cache", name), int(ttl), json.dumps(value, ensure_ascii=False))
    except Exception as exc:
        logger.warning("统计缓存写入失败：%s", str(exc)[:60])
