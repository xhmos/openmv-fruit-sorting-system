# -*- coding: utf-8 -*-
"""
系统级配置读写（key-value，存 system_config 表）。

和按数据流归属的 SysSetting 不同，这里存整站唯一的容量上限类参数。
读操作带内存缓存：安全事件淘汰是高频路径，每次都查库会拖慢请求；
超管在后台改完后调用 set_int 刷新缓存，单 worker 部署下即时生效。
"""

import logging

from extensions import db
from models import SystemConfig

logger = logging.getLogger(__name__)

# 配置键常量，避免各处拼写不一致
KEY_REGISTER_LIMIT = "max_register_streams"        # 开放注册数据流名额上限
KEY_EVENT_LIMIT = "security_event_max_rows"       # 安全事件表条数硬上限
KEY_OPERATORS_LIMIT = "max_operators_per_stream"  # 每流二级操作员上限（全局默认）

# 内存缓存：key -> int 值
_cache = {}


def _default(key):
    """库里没配时，回退到 Config 里写的默认值。"""
    from config import Config

    if key == KEY_REGISTER_LIMIT:
        return Config.MAX_REGISTER_STREAMS
    if key == KEY_EVENT_LIMIT:
        return Config.SECURITY_EVENT_MAX_ROWS
    if key == KEY_OPERATORS_LIMIT:
        return Config.MAX_OPERATORS_PER_STREAM
    return 0


def get_int(key):
    """读取整数配置；未配置或解析失败时回退默认值。"""
    if key in _cache:
        return _cache[key]
    try:
        row = db.session.query(SystemConfig).filter_by(key=key).first()
        if row is None:
            return _default(key)
        value = int(str(row.value).strip())
    except (TypeError, ValueError):
        logger.warning("系统配置 %s 取值非法，回退默认值", key)
        return _default(key)
    _cache[key] = value
    return value


def set_int(key, value):
    """写入（不存在则插入）整数配置，并同步刷新内存缓存。"""
    row = db.session.query(SystemConfig).filter_by(key=key).first()
    if row is None:
        row = SystemConfig(key=key, value=str(value))
        db.session.add(row)
    else:
        row.value = str(value)
    db.session.flush()
    _cache[key] = int(value)


def clear_cache():
    """清空缓存（一般不需要主动调；set_int 已即时刷新）。"""
    _cache.clear()
