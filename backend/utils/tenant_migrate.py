# -*- coding: utf-8 -*-
"""
多数据流（租户）结构迁移。

启动时幂等执行：
    1. 给旧业务表补上 stream_id 归属列（db.create_all 不会给已存在的表加列）；
    2. 创建「默认数据流」，把历史业务数据和存量账号归入其中；
    3. 旧角色 admin 映射为总管理员 super_admin；
    4. 把设备 / 参数的旧唯一索引替换成「按数据流 + 业务键」的复合唯一索引。

脚本只做补列、回填和索引调整，不删任何历史数据。SQLite（测试）下跳过索引重建。
"""

import logging

from sqlalchemy import inspect, text

from config import Config
from extensions import db
from models import OPERATOR, SUPER_ADMIN, DeviceToken, Stream, User

logger = logging.getLogger(__name__)

# 历史数据归属的默认数据流名称
DEFAULT_STREAM_NAME = "默认数据流"

# 需要补 stream_id 列的业务表
_TABLES_NEED_STREAM = [
    "user",
    "sort_record",
    "sys_setting",
    "saved_device",
    "arm_template",
    "operation_log",
]


def _columns(engine, table):
    """取某张表已有的列名集合；表不存在返回空集合。"""
    insp = inspect(engine)
    if table not in insp.get_table_names():
        return set()
    return {c["name"] for c in insp.get_columns(table)}


def _index_names(engine, table):
    """取某张表已有的索引名集合。"""
    insp = inspect(engine)
    if table not in insp.get_table_names():
        return set()
    return {i["name"] for i in insp.get_indexes(table)}


def _add_stream_column(engine, table):
    """表缺 stream_id 列就补上；MySQL/SQLite 都是可空整型。"""
    if "stream_id" in _columns(engine, table):
        return
    db.session.execute(text(f"ALTER TABLE {table} ADD COLUMN stream_id INT NULL"))
    logger.info("迁移：已为 %s 补充 stream_id 列", table)


def _add_stream_index(engine, table):
    """为 stream_id 补普通二级索引（旧表补列后 create_all 不会自动建）。"""
    if engine.dialect.name != "mysql":
        return
    idx_name = f"ix_{table}_stream_id"
    if idx_name not in _index_names(engine, table):
        db.session.execute(
            text(f"CREATE INDEX {idx_name} ON {table} (stream_id)")
        )
        logger.info("迁移：已为 %s 建立 stream_id 索引", table)


def _ensure_default_stream(engine):
    """获取（或创建）默认数据流，返回其 id。"""
    default = Stream.query.filter_by(name=DEFAULT_STREAM_NAME).first()
    if default is None:
        default = Stream(name=DEFAULT_STREAM_NAME, note="系统迁移生成的默认数据流", is_active=True)
        db.session.add(default)
        db.session.flush()
        logger.info("迁移：已创建默认数据流 id=%s", default.id)
    return default.id


def get_default_stream_id():
    """
    返回默认数据流 id。

    本轮板端上报 / 后台摄像头采集暂不按流隔离，这些匿名产生的记录统一归入默认流；
    找不到默认流时返回 None（由数据库列可空兜底）。
    """
    default = Stream.query.filter_by(name=DEFAULT_STREAM_NAME).first()
    return default.id if default else None


def _migrate_role_and_owner(default_stream_id):
    """旧 admin -> super_admin；其余存量账号归入默认流。"""
    # 旧角色映射：线上老库的 admin 升级为总管理员
    db.session.execute(
        text("UPDATE user SET role = :super WHERE role = :old_admin"),
        {"super": SUPER_ADMIN, "old_admin": "admin"},
    )
    # 非总管理员且没有归属流的账号，归入默认流
    db.session.execute(
        text(
            "UPDATE user SET stream_id = :sid "
            "WHERE role <> :super AND (stream_id IS NULL OR stream_id = 0)"
        ),
        {"sid": default_stream_id, "super": SUPER_ADMIN},
    )


def _backfill_business_tables(default_stream_id):
    """历史业务记录没有归属流的，统一归入默认数据流。"""
    for table in ("sort_record", "saved_device", "arm_template", "sys_setting"):
        db.session.execute(
            text(f"UPDATE {table} SET stream_id = :sid WHERE stream_id IS NULL OR stream_id = 0"),
            {"sid": default_stream_id},
        )


def _rebuild_unique_indexes(engine):
    """把旧的「全局唯一」索引换成「按数据流」的复合唯一索引。"""
    if engine.dialect.name != "mysql":
        return

    # 已保存设备：旧唯一键 (dev_type, target) -> (stream_id, dev_type, target)
    if "saved_device" in inspect(engine).get_table_names():
        old_idx = "uq_saved_device_type_target"
        new_idx = "uq_device_stream_type_target"
        if old_idx in _index_names(engine, "saved_device"):
            db.session.execute(text(f"DROP INDEX {old_idx} ON saved_device"))
        if new_idx not in _index_names(engine, "saved_device"):
            db.session.execute(
                text(
                    "CREATE UNIQUE INDEX "
                    f"{new_idx} ON saved_device (stream_id, dev_type, target)"
                )
            )

    # 参数：旧普通索引 key_name -> 复合唯一 (stream_id, key_name)
    if "sys_setting" in inspect(engine).get_table_names():
        old_idx = "key_name"
        new_idx = "uq_setting_stream_key"
        if old_idx in _index_names(engine, "sys_setting"):
            db.session.execute(text(f"DROP INDEX {old_idx} ON sys_setting"))
        if new_idx not in _index_names(engine, "sys_setting"):
            db.session.execute(
                text(
                    "CREATE UNIQUE INDEX "
                    f"{new_idx} ON sys_setting (stream_id, key_name)"
                )
            )


def _ensure_record_schema(engine):
    """
    分拣记录表补「设备序号列 + 复合索引」（M4/M5）。

    db.create_all 只会给新建的空表带上索引，已有的表必须在这里补。
    MySQL 8 的 CREATE INDEX 默认走 online DDL（INPLACE / LOCK=NONE），加索引期间不锁表。
    """
    if "sort_record" not in inspect(engine).get_table_names():
        return

    if "device_seq" not in _columns(engine, "sort_record"):
        try:
            db.session.execute(text("ALTER TABLE sort_record ADD COLUMN device_seq BIGINT NULL"))
            logger.info("迁移：已为 sort_record 补充 device_seq 列")
        except Exception as exc:  # 并发启动时另一个 worker 已经加过
            logger.info("迁移：device_seq 列已存在或已被其它进程添加（%s）", str(exc)[:60])

    if engine.dialect.name != "mysql":
        return

    indexes = _index_names(engine, "sort_record")
    wanted = {
        "idx_stream_time": "CREATE INDEX idx_stream_time ON sort_record (stream_id, create_time)",
        "idx_time_result": "CREATE INDEX idx_time_result ON sort_record (create_time, result)",
        "uq_record_stream_seq": (
            "CREATE UNIQUE INDEX uq_record_stream_seq ON sort_record (stream_id, device_seq)"
        ),
    }
    for name, sql in wanted.items():
        if name in indexes:
            continue
        try:
            db.session.execute(text(sql))
            logger.info("迁移：已建立索引 %s", name)
        except Exception as exc:
            logger.info("迁移：索引 %s 已存在或已被其它进程建立（%s）", name, str(exc)[:60])


def _ensure_user_token_version(engine):
    """
    user 表补 token_version 列（M10）。

    给存量账号补一个默认 0 的版本号：迁移前签发的令牌里根本没有 tv 字段，
    校验时按 0 处理，等于「还没改过密码」，不会因为这次上线把所有人踢下线。
    """
    if "user" not in inspect(engine).get_table_names():
        return
    if "token_version" in _columns(engine, "user"):
        return
    try:
        db.session.execute(
            text("ALTER TABLE `user` ADD COLUMN token_version INT NOT NULL DEFAULT 0")
        )
        logger.info("迁移：已为 user 补充 token_version 列")
    except Exception as exc:  # 并发启动时另一个 worker 已经加过
        logger.info("迁移：token_version 列已存在或已被其它进程添加（%s）", str(exc)[:60])


def _seed_device_token(default_stream_id):
    """
    把存量全局设备令牌绑定到默认数据流。

    改造前所有板端共用一个环境变量令牌、匿名落默认流；改造后令牌必须绑定明确数据流。
    这里把现有 DEVICE_TOKEN 播种成一条绑定默认流的记录，保证旧板子仍能接入，
    且归属是明确的「默认数据流」，而不是无主匿名数据。
    """
    token = (Config.DEVICE_TOKEN or "").strip()
    if not token or token == "openmv-device-2026":
        return
    existing = DeviceToken.query.filter_by(token=token).first()
    if existing is None:
        db.session.add(
            DeviceToken(
                token=token,
                stream_id=default_stream_id,
                name="默认板端令牌（迁移生成）",
                is_active=True,
            )
        )
        logger.info("迁移：已把存量设备令牌绑定到默认数据流 id=%s", default_stream_id)
    elif not existing.stream_id:
        # 历史遗留的空归属令牌补挂默认流
        existing.stream_id = default_stream_id


def _do_migration(engine):
    """真正的迁移步骤；调用方负责先拿到迁移锁。"""
    for table in _TABLES_NEED_STREAM:
        _add_stream_column(engine, table)
        _add_stream_index(engine, table)

    default_stream_id = _ensure_default_stream(engine)
    _migrate_role_and_owner(default_stream_id)
    _backfill_business_tables(default_stream_id)
    _rebuild_unique_indexes(engine)
    _ensure_record_schema(engine)
    _ensure_user_token_version(engine)
    _seed_device_token(default_stream_id)

    db.session.commit()
    logger.info("多数据流结构迁移完成，默认数据流 id=%s", default_stream_id)


def run_tenant_migration():
    """
    在 Flask 应用上下文内调用：补列 -> 建默认流 -> 回填 -> 调索引。

    多 worker 同时启动时，所有进程会同时跑这套 DDL。不加锁的话，
    两个进程一起 ALTER 同一张表，必然有一个报 "duplicate column" 退出。
    这里用 MySQL 的命名锁串行化：拿到锁的做迁移，没拿到的直接跳过（结构最终一致）。
    """
    engine = db.engine

    if engine.dialect.name != "mysql":
        _do_migration(engine)
        return

    got = db.session.execute(text("SELECT GET_LOCK('openmv_migrate', 60)")).scalar()
    if not got:
        logger.warning("迁移锁被其它进程占用，本次跳过结构迁移")
        return
    try:
        _do_migration(engine)
    finally:
        db.session.execute(text("SELECT RELEASE_LOCK('openmv_migrate')"))
        db.session.commit()
