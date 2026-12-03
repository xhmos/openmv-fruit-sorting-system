# -*- coding: utf-8 -*-
"""
Redis 连接与降级开关。

为什么要有这一层：
    M2 把「进程内状态」搬到 Redis 之后，多个 worker 才能看到同一份在线态、
    同一个采集归属。但本地开发、以及 Redis 临时挂掉时，必须还能退回进程内实现，
    否则整个服务直接起不来——这比「状态不一致」严重得多。

三条规则：
    1. 只有配置了 REDIS_URL 且 ENABLE_REDIS_STATE 不为 0 才尝试连接；
    2. 首次连接失败就永久降级到进程内实现，不每个请求都去重试（避免拖慢接口）；
    3. 运行中一次操作失败也降级，并打一条警告，之后不再走 Redis 分支。
"""

import logging
import os
import threading

logger = logging.getLogger(__name__)

_URL = (os.getenv("REDIS_URL") or "").strip()
_SWITCH = os.getenv("ENABLE_REDIS_STATE", "1").strip().lower() not in ("0", "false", "no", "off")

_lock = threading.Lock()
_client = None
_checked = False
_failed = False


def _mask(url):
    """日志里不打印密码。"""
    if "@" in url:
        head, tail = url.rsplit("@", 1)
        return head.split("://")[0] + "://***@" + tail
    return url


def get_client():
    """
    返回可用的 redis 客户端；不可用时返回 None。

    调用方约定：拿到 None 就走进程内分支，不要抛异常。
    """
    global _client, _checked, _failed

    if _failed or not _URL or not _SWITCH:
        return None
    if _client is not None:
        return _client

    with _lock:
        if _client is not None:
            return _client
        if _checked:
            return None
        _checked = True
        try:
            import redis

            client = redis.Redis.from_url(
                _URL,
                socket_connect_timeout=2,
                socket_timeout=2,
                decode_responses=True,
                health_check_interval=30,
            )
            client.ping()
            _client = client
            logger.info("Redis 已连接（%s），运行态使用共享存储", _mask(_URL))
        except Exception as exc:  # 连不上、密码错、依赖没装都会走到这里
            _failed = True
            _client = None
            logger.warning("Redis 不可用（%s），退回进程内状态", str(exc)[:80])
    return _client


def mark_failed(exc=None):
    """
    运行中操作失败时调用：永久切回进程内实现。

    只降级不重试，是为了避免 Redis 抖动时每个请求都卡 2 秒超时。
    """
    global _failed, _client
    with _lock:
        if not _failed:
            logger.warning("Redis 操作失败（%s），本次进程内永久降级", str(exc)[:80])
        _failed = True
        _client = None


def available():
    return get_client() is not None


def configured():
    """
    是否「配置了」Redis（不是「连得上」）。

    给 /api/health/ready 用：本地开发根本没配 Redis，这时不该判成就绪失败，
    而线上配了却连不上，才是真的该报警。
    """
    return bool(_URL) and _SWITCH


def key(*parts):
    """统一前缀，避免和别的系统共用同一个 Redis 库时撞键。"""
    return "openmv:" + ":".join(str(p) for p in parts)
