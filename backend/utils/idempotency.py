# -*- coding: utf-8 -*-
"""
写接口幂等键（M10）。

为什么需要：
    上报、删除、采集启停这类接口，客户端一次网络超时后重发，服务端会当成两次请求。
    记录本身有 (stream_id, device_seq) 去重，删除第二次会 404，但"采集启动"连点两次
    会变成 409（第二次抢不到锁），用户看到的是莫名其妙的报错。

怎么用：
    请求头带 `Idempotency-Key: <随便一串 UUID>`，同一个键在 5 分钟内只真正执行一次，
    第二次直接回放第一次的响应（body 里多一个 `replayed: true`）。

三条边界：
    1. **不带这个头就完全走原逻辑**，老客户端、老固件、现有前端都不受影响；
    2. 没配 Redis（本地开发）时退化成"无幂等"，不假装做到了；
    3. 只有 2xx 才缓存结果。4xx/5xx 立刻释放占位锁，允许调用方用同一个键重试。
"""

import hashlib
import json
import logging
from functools import wraps

from flask import Response, g, jsonify, make_response, request

from utils import kv

logger = logging.getLogger(__name__)

HEADER = "Idempotency-Key"
MAX_KEY_LEN = 64
# 结果与占位锁用同一个 TTL：锁活多久，缓存就活多久。
# 不能让锁先过期、缓存后过期——那中间的一段时间里同一个键会真的执行第二次。
TTL = 300


def _identity():
    """
    幂等键的归属：同一个键换个账号 / 换块板子用，必须当成不同请求。

    否则攻击者猜到别人的键就能拿到别人的响应内容。
    """
    user = getattr(g, "current_user", None)
    if user is not None:
        return f"u{user.id}"
    token = (request.headers.get("X-Device-Token") or "").strip()
    if token:
        return "d" + hashlib.sha1(token.encode("utf-8")).hexdigest()[:12]
    return "ip" + (request.remote_addr or "-")


def _json_response(status, body):
    return Response(
        json.dumps(body, ensure_ascii=False),
        status=int(status),
        mimetype="application/json",
    )


def idempotent(scope):
    """scope 用来隔离不同接口的键空间，例如 "device-report" / "camera-start"。"""

    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            raw = (request.headers.get(HEADER) or "").strip()
            client = kv.get_client()
            if not raw or client is None or len(raw) > MAX_KEY_LEN:
                return fn(*args, **kwargs)

            base = kv.key("idem", scope, _identity(), raw)
            lock_key = base + ":lock"

            try:
                claimed = bool(client.set(lock_key, "1", nx=True, ex=TTL))
            except Exception as exc:  # Redis 抖动：降级成无幂等，不拦业务
                kv.mark_failed(exc)
                return fn(*args, **kwargs)

            if not claimed:
                # 已有人用这个键执行过 / 正在执行：能回放就回放，没结果就让他等
                try:
                    cached = client.get(base)
                except Exception:
                    cached = None
                if cached:
                    try:
                        status, body = json.loads(cached)
                        if isinstance(body, dict):
                            body = dict(body)
                            body["replayed"] = True
                        return _json_response(status, body)
                    except Exception:
                        logger.warning("幂等缓存解析失败，按重复提交处理 key=%s", raw[:16])
                return jsonify(code=409, msg="同一请求正在处理，请勿重复提交"), 409

            try:
                resp = make_response(fn(*args, **kwargs))
            except Exception:
                # 业务抛异常：把占位锁还回去，否则这个键 5 分钟内都动不了
                try:
                    client.delete(lock_key)
                except Exception:
                    pass
                raise

            try:
                if 200 <= resp.status_code < 300:
                    body = resp.get_json()
                    if isinstance(body, dict):
                        client.set(
                            base,
                            json.dumps([resp.status_code, body], ensure_ascii=False),
                            ex=TTL,
                        )
                else:
                    client.delete(lock_key)
            except Exception:
                pass
            return resp

        return wrapper

    return decorator
