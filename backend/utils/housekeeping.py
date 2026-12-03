# -*- coding: utf-8 -*-
"""
上传图片的定期清理。

为什么需要：OpenMV 每识别一颗果就传一张图，`uploads/records/` 会一直涨，
硬盘迟早被占满。这里用两个维度控制：

  1. 保留天数：超过 N 天的记录图删除（默认 90 天）
  2. 目录容量：文件数超过 M 张时，从最旧的开始删（默认 2000 张）

删除文件后，会把数据库里指向它的 `sort_record.img_path` 置空 ——
记录本身保留（统计、报表、审计都还在），只是图片腾了空间。
"""

import logging
import os
import threading
import time
from datetime import datetime, timedelta

from config import Config
from extensions import db
from models import SecurityEvent, SortRecord
from utils.system_config import KEY_EVENT_LIMIT, get_int

logger = logging.getLogger(__name__)

# 两个阈值都可用 .env 覆盖
RETENTION_DAYS = int(os.getenv("IMAGE_RETENTION_DAYS", "90"))
MAX_FILES = int(os.getenv("IMAGE_MAX_FILES", "2000"))
SUBDIR = "records"


def _iter_record_images():
    """返回 [(mtime, 相对路径)]，相对路径与数据库 img_path 的格式保持一致。"""
    folder = os.path.join(Config.UPLOAD_FOLDER, SUBDIR)
    if not os.path.isdir(folder):
        return []
    items = []
    for name in os.listdir(folder):
        path = os.path.join(folder, name)
        if not os.path.isfile(path):
            continue
        try:
            items.append((os.path.getmtime(path), f"{SUBDIR}/{name}"))
        except OSError as err:
            logger.warning("读取文件信息失败 %s：%s", path, err)
    return items


def cleanup_old_images(retention_days=None, max_files=None):
    """
    执行一次清理，返回统计字典。幂等：重复跑不会出错。
    """
    days = RETENTION_DAYS if retention_days is None else retention_days
    limit = MAX_FILES if max_files is None else max_files

    items = _iter_record_images()
    if not items:
        return {"scanned": 0, "deleted": 0, "cleared_rows": 0}

    deadline = time.time() - max(0, days) * 86400
    to_delete = [rel for (mtime, rel) in items if mtime < deadline]
    deleted_set = set(to_delete)

    # 数量超限：把剩下的按时间从旧到新排，删掉超出上限的最旧部分
    if limit > 0:
        remain = sorted([(mtime, rel) for (mtime, rel) in items if rel not in deleted_set])
        overflow = len(remain) - limit
        if overflow > 0:
            to_delete.extend([rel for (_m, rel) in remain[:overflow]])

    if not to_delete:
        return {"scanned": len(items), "deleted": 0, "cleared_rows": 0}

    folder = os.path.join(Config.UPLOAD_FOLDER, SUBDIR)
    removed = []
    for rel in to_delete:
        full = os.path.join(folder, os.path.basename(rel))
        try:
            os.remove(full)
            removed.append(rel)
        except OSError as err:
            logger.warning("删除图片失败 %s：%s", full, err)

    cleared = 0
    if removed:
        try:
            cleared = (
                db.session.query(SortRecord)
                .filter(SortRecord.img_path.in_(removed))
                .update({SortRecord.img_path: ""}, synchronize_session=False)
            )
            db.session.commit()
        except Exception:
            db.session.rollback()
            logger.exception("清空失效图片路径时出错")

    logger.info(
        "图片清理完成：扫描 %d，删除 %d，清空记录图片字段 %d（保留 %d 天 / 上限 %d 张）",
        len(items), len(removed), cleared, days, limit,
    )
    return {"scanned": len(items), "deleted": len(removed), "cleared_rows": cleared}


VIDEO_SUBDIR = "videos"
VIDEO_EXTS = (".mp4", ".avi", ".mov", ".mkv")


def cleanup_old_videos(retention_days=None, max_files=None):
    """
    清理摄像头直连模式产生的录像。

    图片有 90 天/2000 张双阈值，但录像之前完全没人管：
    开一次录像就是几十 MB，运行几个月能把磁盘吃满。
    录像不写数据库，所以这里只删文件，不需要回写任何字段。
    """
    days = Config.VIDEO_RETENTION_DAYS if retention_days is None else retention_days
    limit = Config.VIDEO_MAX_FILES if max_files is None else max_files

    folder = os.path.join(Config.UPLOAD_FOLDER, VIDEO_SUBDIR)
    if not os.path.isdir(folder):
        return {"scanned": 0, "deleted": 0}

    items = []
    for name in os.listdir(folder):
        path = os.path.join(folder, name)
        if not os.path.isfile(path) or not name.lower().endswith(VIDEO_EXTS):
            continue
        try:
            items.append((os.path.getmtime(path), path))
        except OSError:
            continue

    removed = 0
    # 1) 超过保留天数
    if days > 0:
        deadline = time.time() - days * 86400
        for mtime, path in items:
            if mtime < deadline:
                try:
                    os.remove(path)
                    removed += 1
                except OSError as err:
                    logger.warning("删除过期录像失败 %s：%s", path, err)

    # 2) 数量超限，从最旧的开始删
    left = sorted([it for it in items if os.path.isfile(it[1])], key=lambda it: it[0])
    if limit > 0:
        for _, path in left[: max(0, len(left) - limit)]:
            try:
                os.remove(path)
                removed += 1
            except OSError as err:
                logger.warning("删除超量录像失败 %s：%s", path, err)

    if removed:
        logger.info("录像清理完成：删除 %d 个（保留 %d 天 / 最多 %d 个）", removed, days, limit)
    return {"scanned": len(items), "deleted": removed}


def cleanup_security_events(retention_days=None, max_rows=None):
    """
    删除过期的安全事件。攻击记录属于「侦察情报」，留太久反而占空间、
    也没必要一直保留别人的扫描指纹，默认 90 天。

    两个维度控制总量（和图片清理一致）：
      1. 保留天数：超过 N 天的事件删除；
      2. 条数上限：即使都在保留期内，超出上限也从最旧的开始淘汰。
    """
    days = Config.SECURITY_EVENT_KEEP_DAYS if retention_days is None else retention_days
    # 条数上限：优先取总管理员在后台配置的值，未配置回退 Config 默认值
    configured_limit = get_int(KEY_EVENT_LIMIT)
    limit = configured_limit if max_rows is None else max_rows
    try:
        deleted = 0
        # 1) 按保留天数清理
        if days > 0:
            deadline = datetime.now() - timedelta(days=days)
            deleted += (
                db.session.query(SecurityEvent)
                .filter(SecurityEvent.last_time < deadline)
                .delete(synchronize_session=False)
            )
        # 2) 条数超限：按最后命中时间从旧到新，删掉超出上限的最旧部分
        if limit > 0:
            total = db.session.query(SecurityEvent).count()
            if total > limit:
                overflow = total - limit
                old_ids = [
                    row[0]
                    for row in db.session.query(SecurityEvent.id)
                    .order_by(SecurityEvent.last_time.asc())
                    .limit(overflow)
                    .all()
                ]
                if old_ids:
                    deleted += (
                        db.session.query(SecurityEvent)
                        .filter(SecurityEvent.id.in_(old_ids))
                        .delete(synchronize_session=False)
                    )
        db.session.commit()
    except Exception:
        db.session.rollback()
        logger.exception("清理安全事件失败")
        return 0

    if deleted:
        logger.info(
            "安全事件清理完成：删除 %d 条（保留 %d 天 / 上限 %d 条）", deleted, days, limit
        )
    return deleted


def start_cleanup_thread(app, interval_hours=24):
    """后台守护线程：启动时先跑一次，之后每 interval_hours 小时跑一次。"""
    def _loop():
        with app.app_context():
            while True:
                try:
                    cleanup_old_images()
                except Exception:
                    logger.exception("图片清理任务异常")
                try:
                    cleanup_old_videos()
                except Exception:
                    logger.exception("录像清理任务异常")
                try:
                    cleanup_security_events()
                except Exception:
                    logger.exception("安全事件清理任务异常")
                time.sleep(max(1, interval_hours) * 3600)

    thread = threading.Thread(target=_loop, name="image-cleanup", daemon=True)
    thread.start()
    logger.info("图片/安全事件清理线程已启动（每 %s 小时一次）", interval_hours)
