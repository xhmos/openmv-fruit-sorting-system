# -*- coding: utf-8 -*-
"""数据流（租户）接口：总管理员查看全部流，登录用户查看自己所属流。"""

from flask import Blueprint, g, jsonify

from extensions import db
from models import OPERATOR, Stream, SUPER_ADMIN, User
from utils.security import login_required, super_admin_required

stream_bp = Blueprint("stream", __name__)


@stream_bp.get("/list")
@super_admin_required
def list_streams():
    """总管理员视角：列出全部数据流及其一级管理员、二级操作员数量。"""
    streams = Stream.query.order_by(Stream.id.asc()).all()
    items = []
    for stream in streams:
        owner = db.session.get(User, stream.owner_id) if stream.owner_id else None
        operator_count = (
            db.session.query(User)
            .filter_by(stream_id=stream.id, role=OPERATOR, is_active=True)
            .count()
        )
        data = stream.to_dict()
        data["owner_username"] = owner.username if owner else ""
        data["operator_count"] = operator_count
        items.append(data)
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
