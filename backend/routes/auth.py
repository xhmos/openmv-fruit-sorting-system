# -*- coding: utf-8 -*-
"""认证接口：登录 / 当前用户 / 头像 / 退出。"""

import os
import re

from flask import Blueprint, g, jsonify, request

from config import Config
from extensions import db, limiter
from models import GROUP_ADMIN, Stream, User
from utils.security import (
    generate_token,
    is_valid_username,
    login_required,
    sanitize_text,
    save_upload_image,
    write_operation_log,
)
from utils.security_guard import record_event
from utils.system_config import KEY_REGISTER_LIMIT, get_int

auth_bp = Blueprint("auth", __name__)

# 数据流名称：2~30 位中文、字母、数字、下划线、横线或空格
STREAM_NAME_RE = re.compile(r"^[一-龥A-Za-z0-9_\-\s]{2,30}$")


def _is_valid_stream_name(name: str) -> bool:
    return bool(name) and bool(STREAM_NAME_RE.match(name))


@auth_bp.post("/login")
@limiter.limit("10 per minute")  # 防暴力破解：同一 IP 每分钟最多 10 次
def login():
    payload = request.get_json(silent=True) or {}
    username = sanitize_text(payload.get("username"), 50)
    password = payload.get("password")

    if not is_valid_username(username) or not isinstance(password, str):
        return jsonify(code=400, msg="账号或密码格式不正确"), 400
    if not (6 <= len(password) <= 64):
        return jsonify(code=400, msg="账号或密码格式不正确"), 400

    user = User.query.filter_by(username=username).first()
    # 不区分“用户不存在”和“密码错误”，避免枚举账号
    if user is None or not user.check_password(password):
        # 安全审计：这条就是「有人在撞密码」的证据，按来源 IP 合并计数
        record_event(
            "brute_force",
            detail="账号或密码错误",
            username=username,
            status_code=401,
        )
        return jsonify(code=401, msg="账号或密码错误"), 401
    if not user.is_active:
        return jsonify(code=403, msg="该账号已被禁用，请联系管理员"), 403

    return jsonify(
        code=0,
        msg="登录成功",
        data={"token": generate_token(user), "user": user.to_dict()},
    )


@auth_bp.post("/register")
@limiter.limit("5 per minute")  # 注册限流：防止批量刷账号
def register():
    """
    注册一级管理员（数据流管理员）。

    提交账号、密码、数据流名称后立即生效：
        · 新建一条独立数据流；
        · 注册账号作为该流唯一的一级管理员；
        · 登录后只能看到和管理本流数据，可再创建不超过 4 个二级操作员。
    """
    payload = request.get_json(silent=True) or {}
    username = sanitize_text(payload.get("username"), 50)
    password = payload.get("password")
    stream_name = sanitize_text(payload.get("stream_name"), 30).strip()

    if not is_valid_username(username):
        return jsonify(code=400, msg="用户名只能是 3~20 位字母、数字或下划线"), 400
    if not isinstance(password, str) or not (6 <= len(password) <= 64):
        return jsonify(code=400, msg="密码长度需在 6~64 位之间"), 400
    if not _is_valid_stream_name(stream_name):
        return jsonify(code=400, msg="数据流名称需为 2~30 位中文、字母、数字、下划线或横线"), 400
    if db.session.query(User).filter_by(username=username).first():
        return jsonify(code=409, msg="用户名已存在"), 409
    if db.session.query(Stream).filter_by(name=stream_name).first():
        return jsonify(code=409, msg="该数据流名称已存在"), 409

    # 注册总量封顶：统计「已绑定一级管理员」的数据流数量（系统默认流 owner_id 为空，不计入名额）。
    # 达到上限后拒绝新注册，防止被刷出大量账号 / 数据流把数据库撑爆；0 表示不限制。
    # 上限值由总管理员在安全中心配置，未配置时回退 Config 默认值。
    max_streams = get_int(KEY_REGISTER_LIMIT)
    if max_streams > 0:
        owned_count = (
            db.session.query(Stream).filter(Stream.owner_id.isnot(None)).count()
        )
        if owned_count >= max_streams:
            return jsonify(code=403, msg="系统注册名额已满，请联系管理员开通"), 403

    # 同一事务里建数据流 + 一级管理员，避免出现「有流无人」或「有人无流」的中间态
    stream = Stream(name=stream_name, note="注册创建", is_active=True)
    db.session.add(stream)
    db.session.flush()

    user = User(username=username, role=GROUP_ADMIN, is_active=True, stream_id=stream.id)
    user.set_password(password)
    db.session.add(user)
    db.session.flush()
    # 回填流的一级管理员 id，形成双向关联
    stream.owner_id = user.id

    write_operation_log("注册数据流", username, f"stream={stream_name}")
    db.session.commit()

    return jsonify(
        code=0,
        msg="注册成功",
        data={"token": generate_token(user), "user": user.to_dict()},
    ), 201


@auth_bp.get("/me")
@login_required
def me():
    return jsonify(code=0, msg="ok", data=g.current_user.to_dict())


@auth_bp.post("/logout")
@login_required
def logout():
    # JWT 无状态，前端删本地 token 即可；保留接口方便以后加黑名单
    return jsonify(code=0, msg="已退出登录")


def _remove_avatar_file(rel_path):
    """删掉旧头像文件。失败不影响接口返回，最多留个孤儿文件。"""
    if not rel_path:
        return
    try:
        abs_path = os.path.join(Config.UPLOAD_FOLDER, rel_path)
        if os.path.isfile(abs_path):
            os.remove(abs_path)
    except OSError:
        pass


@auth_bp.post("/avatar")
@login_required
def upload_avatar():
    """上传/更换当前用户头像。表单字段名 file，只收 jpg / png，2MB 以内。"""
    file = request.files.get("file")
    ok, result = save_upload_image(file, "avatars")
    if not ok:
        return jsonify(code=400, msg=result), 400

    user = g.current_user
    old = user.avatar
    user.avatar = result
    db.session.commit()

    # 换新图后删旧图，避免 uploads/avatars 一直涨
    _remove_avatar_file(old)

    return jsonify(code=0, msg="头像已更新", data=user.to_dict())


@auth_bp.delete("/avatar")
@login_required
def reset_avatar():
    """移除头像，界面回到「首字母」占位。"""
    user = g.current_user
    old = user.avatar
    user.avatar = None
    db.session.commit()
    _remove_avatar_file(old)
    return jsonify(code=0, msg="头像已移除", data=user.to_dict())


@auth_bp.post("/password")
@login_required
def change_password():
    """
    用户自助改密码（不用找管理员重置）。

    三条规则：
      1. 必须提供原密码，防止别人趁你离开电脑顺手改掉；
      2. 新密码 6-64 位，且不能和原密码一样（等于没改）；
      3. 改完前端会清掉本地令牌重新登录 —— JWT 是签发的，改密码不会让
         已经发出去的令牌立刻失效，重登一次最省事也最安全。
    """
    payload = request.get_json(silent=True) or {}
    old_password = payload.get("old_password")
    new_password = payload.get("new_password")

    if not isinstance(old_password, str) or not isinstance(new_password, str):
        return jsonify(code=400, msg="密码格式不正确"), 400
    if not (6 <= len(new_password) <= 64):
        return jsonify(code=400, msg="新密码长度需在 6-64 位之间"), 400
    if new_password == old_password:
        return jsonify(code=400, msg="新密码不能与当前密码相同"), 400

    user = g.current_user
    if not user.check_password(old_password):
        # 已登录的人拿着错误原密码来改，可能是别人在用这台没锁屏的电脑
        record_event(
            "unauthorized",
            detail="自助改密码时原密码错误",
            username=user.username,
            status_code=400,
        )
        return jsonify(code=400, msg="原密码不正确"), 400

    user.set_password(new_password)
    write_operation_log("修改密码", target=user.username, detail="用户自助修改登录密码")
    db.session.commit()

    return jsonify(code=0, msg="密码已更新，请用新密码重新登录")
