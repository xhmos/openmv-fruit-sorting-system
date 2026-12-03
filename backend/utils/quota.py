# -*- coding: utf-8 -*-
"""
容量配额：把「能建多少数据流、每个流能建多少个操作员」从硬编码常量
变成可配置的规则，容量由部署方的策略决定，不由代码里的数字决定。

两级配置 + 一级回退：

    流内配置   sys_setting(stream_id, "max_operators")     一级管理员改本流
    全局配置   system_config("max_operators_per_stream")   总管理员改整站默认
    代码回退   Config.MAX_OPERATORS_PER_STREAM             环境变量兜底

约定：0 表示不限制。取值为负或解析失败时忽略该层，继续往下回退。
"""

from extensions import db
from models import OPERATOR, Stream, SysSetting, User
from utils.system_config import KEY_OPERATORS_LIMIT, KEY_REGISTER_LIMIT, get_int

# 流级配置在 sys_setting 里使用的键名（与识别参数共用一张表，靠键名区分）
QUOTA_KEY_OPERATORS = "max_operators"


def _as_limit(value):
    """把配置里的字符串转成合法上限；非法返回 None，让调用方继续回退。"""
    try:
        number = int(str(value).strip())
    except (TypeError, ValueError):
        return None
    return number if number >= 0 else None


def global_operators_limit():
    """整站默认的每流操作员上限。"""
    return get_int(KEY_OPERATORS_LIMIT)


def operators_limit(stream_id=None):
    """某个流的操作员上限：流内配置优先，其次全局配置。"""
    if stream_id:
        row = (
            db.session.query(SysSetting)
            .filter_by(stream_id=stream_id, key_name=QUOTA_KEY_OPERATORS)
            .first()
        )
        if row is not None:
            value = _as_limit(row.value)
            if value is not None:
                return value
    return global_operators_limit()


def operators_used(stream_id):
    """某个流已创建的二级账号数量（含已禁用，按总数卡上限）。"""
    return db.session.query(User).filter_by(stream_id=stream_id, role=OPERATOR).count()


def set_operators_limit(stream_id, value):
    """写入流级操作员上限，由调用方统一 commit。"""
    row = (
        db.session.query(SysSetting)
        .filter_by(stream_id=stream_id, key_name=QUOTA_KEY_OPERATORS)
        .first()
    )
    if row is None:
        row = SysSetting(
            stream_id=stream_id,
            key_name=QUOTA_KEY_OPERATORS,
            value=str(value),
            remark="本流二级操作员上限",
        )
        db.session.add(row)
    else:
        row.value = str(value)
    db.session.flush()


def streams_used():
    """已占用注册名额的数据流数量（系统默认流 owner_id 为空，不计入）。"""
    return db.session.query(Stream).filter(Stream.owner_id.isnot(None)).count()


def check_can_create_stream():
    """
    注册新数据流前的名额检查。返回错误文案，None 表示放行。

    文案里带当前值和上限，前端可以直接展示，不用再查一次。
    """
    limit = get_int(KEY_REGISTER_LIMIT)
    if limit <= 0:
        return None
    used = streams_used()
    if used >= limit:
        return f"系统数据流名额已满（已用 {used} 个 / 上限 {limit} 个），请联系总管理员调整"
    return None


def check_can_create_operator(stream_id):
    """在某个流里新建二级账号前的配额检查。返回错误文案，None 表示放行。"""
    limit = operators_limit(stream_id)
    if limit <= 0:
        return None
    used = operators_used(stream_id)
    if used >= limit:
        return (
            f"本流二级账号已达上限 {limit} 个（当前 {used} 个），"
            "请先清理旧账号或调高上限"
        )
    return None
