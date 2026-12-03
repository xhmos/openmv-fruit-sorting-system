# -*- coding: utf-8 -*-
"""Flask 扩展实例集中定义，避免循环导入。

M2/M3 之后这里多了两个「共享存储」分支：

    SocketIO.message_queue
        多 worker 时事件必须经 Redis 转发，否则连在 A worker 的客户端
        收不到 B worker 发出的 new_record / live_frame，表现就是实时页面时好时坏。

    Limiter.storage_uri
        限流计数放 Redis，否则每个 worker 各算一份 200 次/分钟，
        实际放行量是 worker 数的倍数，等于没有限流。

两者都由 REDIS_URL 是否存在决定，没有时退回原来的单进程行为，
所以本地开发不需要装 Redis。
"""

import os

from flask_bcrypt import Bcrypt
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from flask_socketio import SocketIO
from flask_sqlalchemy import SQLAlchemy

db = SQLAlchemy()
bcrypt = Bcrypt()

_REDIS_URL = (os.getenv("REDIS_URL") or "").strip()
_REDIS_ON = _REDIS_URL and os.getenv("ENABLE_REDIS_STATE", "1").strip().lower() not in (
    "0",
    "false",
    "no",
    "off",
)

if _REDIS_ON:
    socketio = SocketIO(message_queue=_REDIS_URL)
    # in_memory_fallback：Redis 挂了也别让整站 500，先按单进程限流扛住
    limiter = Limiter(
        key_func=get_remote_address,
        default_limits=["200 per minute"],
        storage_uri=_REDIS_URL,
        storage_options={"socket_connect_timeout": 2, "socket_timeout": 2},
        in_memory_fallback_enabled=True,
        in_memory_fallback=["200 per minute"],
    )
else:
    socketio = SocketIO()
    limiter = Limiter(
        key_func=get_remote_address,
        default_limits=["200 per minute"],
        storage_uri="memory://",
    )
