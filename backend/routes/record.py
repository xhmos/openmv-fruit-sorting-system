# -*- coding: utf-8 -*-
"""分拣记录：分页查询、统计、删除、Excel 导出。"""

import os
import time
from datetime import datetime, timedelta
from io import BytesIO

from flask import Blueprint, current_app, g, jsonify, request, send_file
from sqlalchemy import case, func

from config import Config
from extensions import db
from models import SortRecord, SUPER_ADMIN
from services import cache
from utils.export_excel import build_records_workbook_stream
from utils.idempotency import idempotent
from utils.security import (
    admin_required,
    apply_stream_scope,
    current_stream_id,
    ensure_same_stream,
    login_required,
    write_operation_log,
)

record_bp = Blueprint("record", __name__)

MAX_EXPORT_ROWS = 50000
# 导出的游标批量：每批 1000 行从数据库取一次，内存只留一批
EXPORT_FETCH_SIZE = 1000


def _parse_dt(value, is_end=False):
    if not value:
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            dt = datetime.strptime(value, fmt)
            if is_end and fmt == "%Y-%m-%d":
                dt = dt.replace(hour=23, minute=59, second=59)
            return dt
        except ValueError:
            continue
    return None


def _apply_filters(stmt, args):
    """把查询参数应用到 select，列表和导出共用同一套筛选逻辑。"""
    fruit_type = (args.get("fruit_type") or "").strip()
    result = (args.get("result") or "").strip().lower()
    start = _parse_dt(args.get("start"))
    end = _parse_dt(args.get("end"), is_end=True)

    if fruit_type:
        stmt = stmt.where(SortRecord.fruit_type == fruit_type)
    if result in ("good", "bad"):
        stmt = stmt.where(SortRecord.result == result)
    if start:
        stmt = stmt.where(SortRecord.create_time >= start)
    if end:
        stmt = stmt.where(SortRecord.create_time <= end)
    return stmt


def _with_img_url(record):
    data = record.to_dict()
    data["img_url"] = f"/uploads/{record.img_path}" if record.img_path else ""
    return data


def _remove_image(rel_path):
    """删除记录时顺手清掉图片，避免 uploads 越积越大。"""
    if not rel_path:
        return
    abs_path = os.path.normpath(os.path.join(Config.UPLOAD_FOLDER, rel_path))
    upload_root = os.path.normpath(Config.UPLOAD_FOLDER)
    if abs_path.startswith(upload_root + os.sep) and os.path.isfile(abs_path):
        try:
            os.remove(abs_path)
        except OSError:
            pass


def _scope_by(stmt, sid):
    """按数据流过滤；sid 为 None 表示总管理员的全量视图，不加条件。"""
    if sid is not None:
        stmt = stmt.where(SortRecord.stream_id == sid)
    return stmt


@record_bp.get("/list")
@login_required
def list_records():
    try:
        page = max(1, int(request.args.get("page", 1)))
        page_size = min(100, max(1, int(request.args.get("page_size", 10))))
    except (TypeError, ValueError):
        return jsonify(code=400, msg="分页参数不合法"), 400

    stmt = _apply_filters(db.select(SortRecord), request.args)
    stmt = apply_stream_scope(stmt, SortRecord)
    stmt = stmt.order_by(SortRecord.create_time.desc(), SortRecord.id.desc())

    page_obj = db.paginate(stmt, page=page, per_page=page_size, error_out=False)

    return jsonify(
        code=0,
        msg="ok",
        data={
            "items": [_with_img_url(r) for r in page_obj.items],
            "total": page_obj.total,
            "page": page,
            "page_size": page_size,
            "pages": page_obj.pages,
        },
    )


def _build_stats(sid, days):
    """
    真正做聚合的地方。

    抽成独立函数是为了让「命中缓存」和「直查数据库」两条路径共用同一段逻辑，
    缓存里存的也是它的返回值，字段结构永远一致。
    """
    now = datetime.now()
    today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)

    today_total = (
        db.session.execute(
            _scope_by(db.select(func.count(SortRecord.id)), sid).where(
                SortRecord.create_time >= today_start
            )
        ).scalar()
        or 0
    )
    today_good = (
        db.session.execute(
            _scope_by(db.select(func.count(SortRecord.id)), sid).where(
                SortRecord.create_time >= today_start,
                SortRecord.result == "good",
            )
        ).scalar()
        or 0
    )
    today_bad = today_total - today_good
    good_rate = round(today_good / today_total * 100, 1) if today_total else 0.0

    # ---------- 趋势桶 ----------
    if days == 1:
        start = (now - timedelta(hours=23)).replace(minute=0, second=0, microsecond=0)
        points = [start + timedelta(hours=i) for i in range(24)]
        sql_fmt, label_fmt = "%Y-%m-%d %H", "%H:00"
    else:
        start = (now - timedelta(days=days - 1)).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
        points = [start + timedelta(days=i) for i in range(days)]
        sql_fmt, label_fmt = "%Y-%m-%d", "%m-%d"

    bucket_expr = func.date_format(SortRecord.create_time, sql_fmt)
    rows = db.session.execute(
        _scope_by(
            db.select(
                bucket_expr.label("bucket"),
                func.count(SortRecord.id),
                func.sum(case((SortRecord.result == "good", 1), else_=0)),
            ),
            sid,
        )
        .where(SortRecord.create_time >= start)
        .group_by(bucket_expr)
    ).all()
    bucket_map = {row[0]: (int(row[1]), int(row[2] or 0)) for row in rows}

    labels, totals, goods, rates = [], [], [], []
    for point in points:
        key = point.strftime(sql_fmt)
        total, good = bucket_map.get(key, (0, 0))
        labels.append(point.strftime(label_fmt))
        totals.append(total)
        goods.append(good)
        rates.append(round(good / total * 100, 1) if total else 0.0)

    # ---------- 品种分布 ----------
    by_type = db.session.execute(
        _scope_by(
            db.select(SortRecord.fruit_type, func.count(SortRecord.id)),
            sid,
        )
        .where(SortRecord.create_time >= today_start)
        .group_by(SortRecord.fruit_type)
        .order_by(func.count(SortRecord.id).desc())
        .limit(8)
    ).all()

    return {
        "summary": {
            "today_total": today_total,
            "today_good": today_good,
            "today_bad": today_bad,
            "good_rate": good_rate,
        },
        "trend": {
            "labels": labels,
            "total": totals,
            "good": goods,
            "rate": rates,
        },
        "by_type": [{"name": row[0], "count": int(row[1])} for row in by_type],
    }


@record_bp.get("/stats")
@login_required
def stats():
    """今日汇总 + 趋势曲线。days=1 按小时，days=7/30 按天。结果走 Redis 缓存。"""
    try:
        days = int(request.args.get("days", 1))
    except (TypeError, ValueError):
        days = 1
    if days not in (1, 7, 30):
        days = 1

    sid = current_stream_id()
    ttl = int(current_app.config.get("STATS_CACHE_TTL", 60) or 0)

    # 「全部流」和「1 号流」必须用不同的 key：
    # 总管理员全量视图和某个一级管理员的本流视图同时在看，否则会互相覆盖。
    cache_name = f"stats:{'all' if sid is None else sid}:{days}"

    cached = cache.get_json(cache_name) if ttl > 0 else None
    if cached is not None:
        cached["cached"] = True
        return jsonify(code=0, msg="ok", data=cached)

    payload = _build_stats(sid, days)
    payload["cached"] = False
    # 快照时刻：前端拿它跟「本地已累加的推送」比较，
    # 避免缓存把刚 +1 的数字又刷回去（详见 Dashboard 的合并逻辑）
    payload["snapshot_ts"] = int(time.time())
    cache.set_json(cache_name, payload, ttl)
    return jsonify(code=0, msg="ok", data=payload)


@record_bp.delete("/<int:record_id>")
@admin_required
@idempotent("record-delete")
def delete_record(record_id):
    record = db.session.get(SortRecord, record_id)
    if record is None:
        return jsonify(code=404, msg="记录不存在"), 404
    record, error = ensure_same_stream(record)
    if error:
        return error

    img_path = record.img_path
    db.session.delete(record)
    write_operation_log("删除分拣记录", f"record#{record_id}", f"品种={record.fruit_type}")
    db.session.commit()
    _remove_image(img_path)

    return jsonify(code=0, msg="已删除")


@record_bp.post("/batch-delete")
@admin_required
@idempotent("record-batch-delete")
def batch_delete():
    ids = (request.get_json(silent=True) or {}).get("ids") or []
    if not isinstance(ids, list) or not ids:
        return jsonify(code=400, msg="ids 不能为空"), 400
    if len(ids) > 100:
        return jsonify(code=400, msg="单次最多删除 100 条"), 400

    try:
        ids = [int(i) for i in ids]
    except (TypeError, ValueError):
        return jsonify(code=400, msg="ids 必须是整数"), 400

    records = db.session.query(SortRecord).filter(SortRecord.id.in_(ids)).all()
    # 非总管理员只能删除本流记录，跨流记录直接剔除
    if g.current_user.role != SUPER_ADMIN:
        records = [r for r in records if r.stream_id == g.current_user.stream_id]
    if not records:
        return jsonify(code=404, msg="没有可删除的记录"), 404
    img_paths = [r.img_path for r in records]
    for record in records:
        db.session.delete(record)

    write_operation_log("批量删除分拣记录", f"count={len(records)}", f"ids={ids[:20]}")
    db.session.commit()
    for path in img_paths:
        _remove_image(path)

    return jsonify(code=0, msg=f"已删除 {len(records)} 条", data={"deleted": len(records)})


@record_bp.get("/export")
@admin_required
def export_records():
    """管理员导出全部报表，筛选条件和列表页一致。"""
    stmt = _apply_filters(db.select(SortRecord), request.args)
    stmt = apply_stream_scope(stmt, SortRecord)
    # 排序补上 id：同一秒内多条记录时，只按 create_time 排序结果不稳定，
    # 游标分批取就可能出现「这条读了两次、那条漏了」。
    stmt = stmt.order_by(SortRecord.create_time.desc(), SortRecord.id.desc()).limit(
        MAX_EXPORT_ROWS
    )
    # 分批从游标取，不一次性 all()：5 万行整表读进内存，再叠上 35 万个 cell 的
    # openpyxl 对象，导出时进程内存会被顶穿（旧实现就是这么写的）。
    stmt = stmt.execution_options(yield_per=EXPORT_FETCH_SIZE)

    wb, count = build_records_workbook_stream(db.session.execute(stmt).scalars())
    buf = BytesIO()
    wb.save(buf)
    buf.seek(0)

    write_operation_log("导出分拣报表", f"count={count}", "xlsx")
    db.session.commit()

    filename = f"sort_record_{datetime.now():%Y%m%d%H%M%S}.xlsx"
    return send_file(
        buf,
        as_attachment=True,
        download_name=filename,
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
