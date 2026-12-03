# -*- coding: utf-8 -*-
"""
用户管理接口。

权限分层：
    总管理员 super_admin —— 跨数据流，可查看 / 管理所有账号，可指定数据流新建账号；
    一级管理员 group_admin —— 只能查看和管理本流的二级操作员，最多 {MAX_OPERATORS} 个；
    二级操作员 operator   —— 没有用户管理权限。
"""

from flask import Blueprint, g, jsonify, request

from extensions import db
from models import (
    GROUP_ADMIN,
    MAX_OPERATORS_PER_STREAM,
    OPERATOR,
    Stream,
    SUPER_ADMIN,
    User,
)
from utils.security import (
    is_valid_username,
    login_required,
    sanitize_text,
    write_operation_log,
)

user_bp = Blueprint("user", __name__)

# 后台可创建/调整的角色：总管理员不通过后台创建
ROLE_WHITELIST = {GROUP_ADMIN, OPERATOR}


def _is_super() -> bool:
    return g.current_user.role == SUPER_ADMIN


def _operator_count(stream_id):
    """统计某个数据流下的二级账号数量（含已禁用，按账号总数卡上限）。"""
    return db.session.query(User).filter_by(stream_id=stream_id, role=OPERATOR).count()


def _can_manage(target: User) -> bool:
    """当前用户能否管理目标账号。"""
    me = g.current_user
    if me.role == SUPER_ADMIN:
        return True
    # 一级只能管理本流的二级操作员，不能碰其他一级或别的流账号
    if me.role == GROUP_ADMIN:
        return target.stream_id == me.stream_id and target.role == OPERATOR
    return False


@user_bp.get("/list")
@login_required
def list_users():
    me = g.current_user
    if me.role == OPERATOR:
        return jsonify(code=403, msg="无权限访问用户管理"), 403

    try:
        page = max(1, int(request.args.get("page", 1)))
        page_size = min(100, max(1, int(request.args.get("page_size", 10))))
    except (TypeError, ValueError):
        return jsonify(code=400, msg="分页参数不合法"), 400

    keyword = sanitize_text(request.args.get("keyword"), 50)
    stmt = db.select(User)

    if me.role == GROUP_ADMIN:
        # 一级只看本流二级
        stmt = stmt.where(User.stream_id == me.stream_id, User.role == OPERATOR)
    else:
        # 总管理员可按数据流过滤
        stream_id = request.args.get("stream_id")
        if stream_id:
            stmt = stmt.where(User.stream_id == stream_id)

    if keyword:
        stmt = stmt.where(User.username.like(f"%{keyword}%"))
    stmt = stmt.order_by(User.id.asc())

    page_obj = db.paginate(stmt, page=page, per_page=page_size, error_out=False)
    return jsonify(
        code=0,
        msg="ok",
        data={
            "items": [u.to_dict() for u in page_obj.items],
            "total": page_obj.total,
            "page": page,
            "page_size": page_size,
            "pages": page_obj.pages,
        },
    )


@user_bp.post("/create")
@login_required
def create_user():
    me = g.current_user
    if me.role == OPERATOR:
        return jsonify(code=403, msg="无权限创建账号"), 403

    payload = request.get_json(silent=True) or {}
    username = sanitize_text(payload.get("username"), 50)
    password = payload.get("password")
    role = (payload.get("role") or "").strip()

    if not is_valid_username(username):
        return jsonify(code=400, msg="用户名只能是 3~20 位字母、数字或下划线"), 400
    if not isinstance(password, str) or not (6 <= len(password) <= 64):
        return jsonify(code=400, msg="密码长度需在 6~64 位之间"), 400

    if me.role == GROUP_ADMIN:
        # 一级只能在本流创建二级，角色强制为 operator，并受数量上限约束
        role = OPERATOR
        stream_id = me.stream_id
        if _operator_count(stream_id) >= MAX_OPERATORS_PER_STREAM:
            return jsonify(
                code=400,
                msg=f"本流二级账号已达上限 {MAX_OPERATORS_PER_STREAM} 个，请先清理旧账号",
            ), 400
    else:
        # 总管理员：必须指定归属数据流，角色限一级 / 二级
        if role not in ROLE_WHITELIST:
            return jsonify(code=400, msg="角色只能是一级管理员 / 操作员"), 400
        stream_id = payload.get("stream_id")
        if not stream_id:
            return jsonify(code=400, msg="请选择归属数据流"), 400
        stream = db.session.get(Stream, stream_id)
        if stream is None or not stream.is_active:
            return jsonify(code=404, msg="数据流不存在或已停用"), 404

    if db.session.query(User).filter_by(username=username).first():
        return jsonify(code=409, msg="用户名已存在"), 409

    user = User(username=username, role=role, stream_id=stream_id, is_active=True)
    user.set_password(password)
    db.session.add(user)
    db.session.flush()

    # 总管理员新建一级时，把该账号挂为对应数据流的 owner
    if role == GROUP_ADMIN:
        stream = db.session.get(Stream, stream_id)
        if stream is not None:
            stream.owner_id = user.id

    write_operation_log("新增用户", username, f"role={role}, stream={stream_id}")
    db.session.commit()

    return jsonify(code=0, msg="已创建", data=user.to_dict()), 201


@user_bp.put("/<int:user_id>/status")
@login_required
def update_status(user_id):
    target = db.session.get(User, user_id)
    if target is None:
        return jsonify(code=404, msg="用户不存在"), 404
    if not _can_manage(target):
        return jsonify(code=403, msg="只能管理本流的二级账号"), 403

    is_active = (request.get_json(silent=True) or {}).get("is_active")
    if not isinstance(is_active, bool):
        return jsonify(code=400, msg="is_active 必须是 true / false"), 400

    if not is_active and target.id == g.current_user.id:
        return jsonify(code=400, msg="不能禁用当前登录的自己"), 400
    if target.role == SUPER_ADMIN:
        return jsonify(code=400, msg="不能禁用总管理员"), 400

    target.is_active = is_active
    write_operation_log(
        "启用用户" if is_active else "禁用用户", target.username, f"id={target.id}"
    )
    db.session.commit()

    return jsonify(code=0, msg="已更新", data=target.to_dict())


@user_bp.put("/<int:user_id>/password")
@login_required
def reset_password(user_id):
    target = db.session.get(User, user_id)
    if target is None:
        return jsonify(code=404, msg="用户不存在"), 404
    if not _can_manage(target):
        return jsonify(code=403, msg="只能管理本流的二级账号"), 403

    password = (request.get_json(silent=True) or {}).get("password")
    if not isinstance(password, str) or not (6 <= len(password) <= 64):
        return jsonify(code=400, msg="密码长度需在 6~64 位之间"), 400

    target.set_password(password)
    write_operation_log("重置密码", target.username, f"id={target.id}")
    db.session.commit()

    return jsonify(code=0, msg="密码已重置")


@user_bp.put("/<int:user_id>/role")
@login_required
def update_role(user_id):
    # 角色调整仅总管理员可用；一级不能改角色
    if not _is_super():
        return jsonify(code=403, msg="仅总管理员可调整角色"), 403

    target = db.session.get(User, user_id)
    if target is None:
        return jsonify(code=404, msg="用户不存在"), 404
    if target.role == SUPER_ADMIN:
        return jsonify(code=400, msg="不能调整总管理员角色"), 400
    if target.id == g.current_user.id:
        return jsonify(code=400, msg="不能修改自己的角色"), 400

    role = ((request.get_json(silent=True) or {}).get("role") or "").strip()
    if role not in ROLE_WHITELIST:
        return jsonify(code=400, msg="角色只能是一级管理员 / 操作员"), 400

    old_role = target.role
    target.role = role
    if role == GROUP_ADMIN:
        stream = db.session.get(Stream, target.stream_id)
        if stream is not None:
            stream.owner_id = target.id
    write_operation_log("修改角色", target.username, f"{old_role} -> {role}")
    db.session.commit()

    return jsonify(code=0, msg="已更新", data=target.to_dict())


@user_bp.delete("/<int:user_id>")
@login_required
def delete_user(user_id):
    target = db.session.get(User, user_id)
    if target is None:
        return jsonify(code=404, msg="用户不存在"), 404
    if not _can_manage(target):
        return jsonify(code=403, msg="只能管理本流的二级账号"), 403
    if target.id == g.current_user.id:
        return jsonify(code=400, msg="不能删除当前登录的自己"), 400
    if target.role == SUPER_ADMIN:
        return jsonify(code=400, msg="不能删除总管理员"), 400

    username = target.username
    # 若删掉的是某流一级管理员，同步清空流的 owner 指向
    if target.role == GROUP_ADMIN:
        stream = db.session.get(Stream, target.stream_id)
        if stream is not None and stream.owner_id == target.id:
            stream.owner_id = None

    db.session.delete(target)
    write_operation_log("删除用户", username, f"id={user_id}")
    db.session.commit()

    return jsonify(code=0, msg="已删除")
