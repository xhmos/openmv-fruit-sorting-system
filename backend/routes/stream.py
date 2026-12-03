# -*- coding: utf-8 -*-
"""数据流（租户）接口：总管理员查看全部流，登录用户查看自己所属流。"""

from flask import Blueprint, g, jsonify, request
from sqlalchemy import and_, func, or_
from sqlalchemy.orm import aliased

from extensions import db
from models import OPERATOR, Stream, SUPER_ADMIN, User
from utils.security import login_required, super_admin_required

stream_bp = Blueprint("stream", __name__)


def _match_expr(keyword):
    """名字模糊匹配；输入纯数字时再按流 id 精确匹配一下（找自己的流更快）。"""
    pattern = keyword.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    expr = Stream.name.like(f"%{pattern}%", escape="\\")
    if keyword.isdigit():
        return or_(expr, Stream.id == int(keyword))
    return expr


def _apply_filters(stmt, keyword, actives_only):
    if keyword:
        stmt = stmt.where(_match_expr(keyword))
    if actives_only:
        stmt = stmt.where(Stream.is_active.is_(True))
    return stmt


@stream_bp.get("/list")
@super_admin_required
def list_streams():
    """
    总管理员视角：列出数据流及其一级管理员、二级操作员数量。

    这里必须是「一条聚合 SQL」，不能进循环逐条查。
    旧实现是 Stream.query.all() 之后每条流再查 2 次（owner + operator count），
    一万条流等于两万次往返，接口会随流数线性变慢，最后把数据库连接池吃满。
    改成两个 LEFT JOIN 一次算完：owner 按 owner_id 关联，操作员按 stream_id 关联并
    只统计「在用」的 operator 角色，分组后每人只出一行。

    M8 追加 keyword / limit / active_only：
        前端下拉不能一次装一万条（渲染就卡住了），默认只返回前 50 条，
        输入关键字时按名字模糊查。带 limit 时先截断 id 再做聚合——
        否则即使只返回 50 条，MySQL 也要先把全部流 group by 一遍，白白慢 200ms。
        limit=0 表示全量，留给导出/后台类场景。
    """
    keyword = (request.args.get("keyword") or "").strip()[:50]
    actives_only = (request.args.get("active_only") or "0").lower() in ("1", "true", "yes")
    limit = request.args.get("limit", type=int)
    limit = 50 if limit is None else max(0, min(limit, 200))

    total = int(
        db.session.execute(
            _apply_filters(db.select(func.count(Stream.id)), keyword, actives_only)
        ).scalar()
        or 0
    )

    if limit:
        ids = [
            row[0]
            for row in db.session.execute(
                _apply_filters(db.select(Stream.id), keyword, actives_only)
                .order_by(Stream.id.asc())
                .limit(limit)
            )
        ]
        if not ids:
            return jsonify(
                code=0,
                msg="ok",
                data={"items": [], "total": total, "has_more": False, "limit": limit},
            )
    else:
        ids = None  # 全量：不额外过滤，让下面的聚合一次查完

    owner = aliased(User)
    member = aliased(User)

    stmt = (
        db.select(
            Stream.id,
            Stream.name,
            Stream.owner_id,
            Stream.note,
            Stream.is_active,
            Stream.create_time,
            owner.username,
            func.count(member.id),
        )
        .select_from(Stream)
        .outerjoin(owner, owner.id == Stream.owner_id)
        .outerjoin(
            member,
            and_(
                member.stream_id == Stream.id,
                member.role == OPERATOR,
                member.is_active.is_(True),
            ),
        )
        .group_by(
            Stream.id,
            Stream.name,
            Stream.owner_id,
            Stream.note,
            Stream.is_active,
            Stream.create_time,
            owner.username,
        )
        .order_by(Stream.id.asc())
    )
    if ids is not None:
        stmt = stmt.where(Stream.id.in_(ids))
    stmt = _apply_filters(stmt, keyword, actives_only)

    items = [
        {
            "id": row[0],
            "name": row[1] or "",
            "owner_id": row[2],
            "note": row[3] or "",
            "is_active": bool(row[4]),
            "create_time": row[5].strftime("%Y-%m-%d %H:%M:%S") if row[5] else None,
            "owner_username": row[6] or "",
            "operator_count": int(row[7] or 0),
        }
        for row in db.session.execute(stmt)
    ]
    return jsonify(
        code=0,
        msg="ok",
        data={
            "items": items,
            "total": total,
            "has_more": total > len(items),
            "limit": limit,
        },
    )


@stream_bp.get("/current")
@login_required
def current_stream():
    """返回当前登录用户所属数据流；总管理员跨流，返回空。"""
    user = g.current_user
    if user.role == SUPER_ADMIN:
        return jsonify(code=0, msg="ok", data={"stream": None})
    stream = db.session.get(Stream, user.stream_id) if user.stream_id else None
    return jsonify(code=0, msg="ok", data={"stream": stream.to_dict() if stream else None})
