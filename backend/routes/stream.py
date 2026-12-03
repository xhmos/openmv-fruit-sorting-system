# -*- coding: utf-8 -*-
"""数据流（租户）接口：总管理员查看全部流，登录用户查看自己所属流。"""

from flask import Blueprint, g, jsonify
from sqlalchemy import and_, func
from sqlalchemy.orm import aliased

from extensions import db
from models import OPERATOR, Stream, SUPER_ADMIN, User
from utils.security import login_required, super_admin_required

stream_bp = Blueprint("stream", __name__)


@stream_bp.get("/list")
@super_admin_required
def list_streams():
    """
    总管理员视角：列出全部数据流及其一级管理员、二级操作员数量。

    这里必须是「一条 SQL」，不能进循环逐条查。
    旧实现是 Stream.query.all() 之后每条流再查 2 次（owner + operator count），
    一万条流等于两万次往返，接口会随流数线性变慢，最后把数据库连接池吃满。
    改成两个 LEFT JOIN 一次算完：owner 按 owner_id 关联，操作员按 stream_id 关联并
    只统计「在用」的 operator 角色，分组后每人只出一行。
    """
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
    return jsonify(code=0, msg="ok", data={"items": items})


@stream_bp.get("/current")
@login_required
def current_stream():
    """返回当前登录用户所属数据流；总管理员跨流，返回空。"""
    user = g.current_user
    if user.role == SUPER_ADMIN:
        return jsonify(code=0, msg="ok", data={"stream": None})
    stream = db.session.get(Stream, user.stream_id) if user.stream_id else None
    return jsonify(code=0, msg="ok", data={"stream": stream.to_dict() if stream else None})
