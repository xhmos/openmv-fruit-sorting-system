# -*- coding: utf-8 -*-
"""安全工具：文本转义、JWT、权限装饰器、上传图片校验。"""

import html
import os
import re
import time
import uuid
from datetime import datetime, timedelta, timezone
from functools import wraps

import jwt
from flask import g, jsonify, request

from config import Config
from extensions import db
from models import (
    GROUP_ADMIN,
    OPERATOR,
    SUPER_ADMIN,
    User,
)
from utils import kv

USERNAME_RE = re.compile(r"^[A-Za-z0-9_]{3,20}$")

# 图片真实文件头（魔数），用来防“改后缀”绕过
IMAGE_SIGNATURES = (
    (b"\xff\xd8\xff", "jpg"),
    (b"\x89PNG\r\n\x1a\n", "png"),
)


# ---------------------------------------------------------------- 输入过滤
def sanitize_text(value, max_len=50):
    """去首尾空格 + HTML 转义，挡住往用户名里塞 <script> 的 XSS。"""
    if not isinstance(value, str):
        return ""
    return html.escape(value.strip())[:max_len]


def is_valid_username(username: str) -> bool:
    return bool(username) and bool(USERNAME_RE.match(username))


# ---------------------------------------------------------------- JWT
def generate_token(user: User) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "uid": user.id,
        "username": user.username,
        "role": user.role,
        # 令牌版本（M10）：改密 / 停用 / 改角色会让库里的值 +1，
        # 于是所有旧令牌下一次请求就 401，不必等 8 小时自然过期
        "tv": int(getattr(user, "token_version", 0) or 0),
        "iat": now,
        "exp": now + timedelta(hours=Config.JWT_EXPIRE_HOURS),
    }
    return jwt.encode(payload, Config.JWT_SECRET, algorithm="HS256")


def decode_token(token: str) -> dict:
    return jwt.decode(token, Config.JWT_SECRET, algorithms=["HS256"])


def token_version_ok(user, payload) -> bool:
    """
    令牌版本是否仍然有效（M10）。

    迁移前签发的令牌没有 tv 字段，按 0 处理——那时库里也都是 0，
    所以老会话不会因为这次上线被踢；一旦改过密码，库里变成 1，老令牌立刻失效。
    """
    try:
        sent = int(payload.get("tv", 0))
    except (TypeError, ValueError):
        sent = -1
    return sent == int(getattr(user, "token_version", 0) or 0)


def invalidate_tokens(user) -> int:
    """
    让该用户此前签发的所有令牌失效，返回新的版本号。

    调用方负责 commit（和业务改动在同一个事务里，避免只踢人不改数据）。
    """
    return user.bump_token_version()


def _authenticate():
    """解析请求头 token 并查库。成功返回 (user, None)，失败返回 (None, 响应)。"""
    auth = request.headers.get("Authorization", "")
    if not auth.startswith("Bearer "):
        return None, (jsonify(code=401, msg="未登录或缺少令牌"), 401)
    token = auth[7:].strip()
    if not token:
        return None, (jsonify(code=401, msg="令牌为空"), 401)
    try:
        payload = decode_token(token)
    except jwt.ExpiredSignatureError:
        return None, (jsonify(code=401, msg="登录已过期，请重新登录"), 401)
    except jwt.InvalidTokenError:
        return None, (jsonify(code=401, msg="令牌无效"), 401)

    # 注意：角色以数据库为准，不信任 token 里的 role
    user = db.session.get(User, payload.get("uid"))
    if user is None or not user.is_active:
        return None, (jsonify(code=401, msg="账号不存在或已被禁用"), 401)

    # 改过密码 / 被停用过 / 角色变过之后，旧令牌立刻作废（M10）
    if not token_version_ok(user, payload):
        return None, (jsonify(code=401, msg="登录已失效，请重新登录"), 401)

    # 总管理员选了某个数据流时，先确认这条流真实存在且未停用。
    # 不在这里拦，后面所有按流过滤的查询都会静默退回“全量”，
    # 界面上仍显示着流名，看到的数据却不是那条流——这种串台比报错难查得多。
    if user.role == SUPER_ADMIN:
        sid = _explicit_stream_id()
        if sid is not None:
            if not _stream_active(sid):
                return None, (jsonify(code=404, msg="数据流不存在或已停用"), 404)

    return user, None


# ---------------------------------------------------------------- 归属与角色判定
def current_user():
    """取当前请求登录的用户（未登录为 None）。"""
    return getattr(g, "current_user", None)


def is_super_admin(user=None) -> bool:
    """是否总管理员（跨全部数据流）。"""
    user = user or current_user()
    return bool(user and user.role == SUPER_ADMIN)


def _stream_active(sid):
    """
    数据流是否存在且启用。

    总管理员带 stream_id 时几乎每个请求都要判断一次，而数据流建好后
    当前没有任何停用/改名接口，所以结果适合放 Redis 缓存，省掉一次查库。
    缓存 60 秒：万一有人在库里手工停用了某条流，最多延迟一分钟生效。
    没有 Redis 时直接查库，行为和以前完全一致。
    """
    client = kv.get_client()
    cache_key = kv.key("stream", sid, "active")
    if client is not None:
        try:
            raw = client.get(cache_key)
            if raw is not None:
                return raw == "1"
        except Exception as exc:
            kv.mark_failed(exc)

    from models import Stream

    stream = db.session.get(Stream, sid)
    active = bool(stream and stream.is_active)

    if client is not None:
        try:
            client.set(cache_key, "1" if active else "0", ex=60)
        except Exception:
            pass
    return active


def _explicit_stream_id():
    """
    总管理员显式选择要接入的数据流 id。

    为什么需要：总管理员本身跨全部流，但实时画面、采集服务、设备在线状态
    在物理上只能同时跟一路走；不让他选，A 流的画面和 B 流的帧就会互相覆盖。
    因此允许他通过 ?stream_id= 或 JSON 体里的 stream_id 指定“现在只接这一条”。

    一级 / 二级不读这个值，永远只认自己账号所属的流，不存在越权指定。
    解析结果缓存到 g，同一次请求内多个函数调用不会重复解析。
    """
    if hasattr(g, "_explicit_stream_id"):
        return g._explicit_stream_id

    raw = request.args.get("stream_id")
    if raw is None:
        body = request.get_json(silent=True)
        if isinstance(body, dict):
            raw = body.get("stream_id")

    sid = None
    if raw not in (None, "", "0", 0, "all"):
        try:
            sid = int(raw)
        except (TypeError, ValueError):
            sid = None

    g._explicit_stream_id = sid
    return sid


def resolve_stream_id(raw=None):
    """
    不开登录装饰器的入口（浏览器 <img> 拉 MJPEG 这类）手动解析数据流。

    返回 (stream_id, None) 表示解析通过；返回 (None, (响应, 状态码)) 表示非法。
    raw 为空表示“没有指定”，由调用方决定是全量还是拒绝。
    """
    if raw in (None, "", "0", 0):
        return None, None

    try:
        sid = int(raw)
    except (TypeError, ValueError):
        return None, (jsonify(code=400, msg="stream_id 必须是整数"), 400)

    if not _stream_active(sid):
        return None, (jsonify(code=404, msg="数据流不存在或已停用"), 404)
    return sid, None


def current_stream_id():
    """
    当前请求应归属的数据流 id。

    一级 / 二级返回其所属流 id，查询和写入都限制在本流内；
    总管理员默认返回 None（查询不加流过滤，可看全部），
    但在界面上选了“当前接入流”之后返回该流 id ——
    这样看板、记录、参数、设备都跟着一起收敛到一条流，避免数据串台。
    """
    user = current_user()
    if user is None:
        return None
    if user.role == SUPER_ADMIN:
        return _explicit_stream_id()
    return user.stream_id


def apply_stream_scope(stmt, model):
    """把列表 / 统计查询按当前用户所属数据流过滤；总管理员不过滤。"""
    sid = current_stream_id()
    if sid is not None:
        stmt = stmt.where(model.stream_id == sid)
    return stmt


def ensure_same_stream(obj):
    """
    写操作前校验对象归属：非总管理员只能操作本流的数据。

    返回 (对象, None) 校验通过；返回 (None, (响应, 状态码)) 越权或不存在。
    """
    user = current_user()
    if (
        user is not None
        and user.role != SUPER_ADMIN
        and obj is not None
        and getattr(obj, "stream_id", None) != user.stream_id
    ):
        return None, (jsonify(code=404, msg="数据不存在或不属于当前数据流"), 404)
    return obj, None


def _require_roles(*roles):
    """按角色集合校验登录权限的内部工厂。"""

    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            user, error = _authenticate()
            if error:
                return error
            if user.role not in roles:
                return jsonify(code=403, msg="无权限，仅管理员可操作"), 403
            g.current_user = user
            return fn(*args, **kwargs)

        return wrapper

    return decorator


def login_required(fn):
    """任意已登录用户（总管理员 / 一级 / 二级）可访问。"""

    @wraps(fn)
    def wrapper(*args, **kwargs):
        user, error = _authenticate()
        if error:
            return error
        g.current_user = user
        return fn(*args, **kwargs)

    return wrapper


def stream_admin_required(fn):
    """
    流内管理员及以上：总管理员 + 一级管理员。

    对应原来的 admin_required：在本流内，一级管理员等同于管理员，
    可以管理本流的设备、模板、记录、参数和二级账号。
    """
    return _require_roles(SUPER_ADMIN, GROUP_ADMIN)(fn)


def super_admin_required(fn):
    """仅总管理员：安全中心、全量用户/数据流管理、清理事件等跨流操作。"""
    return _require_roles(SUPER_ADMIN)(fn)


# 兼容旧调用名：历史路由里 import 的 admin_required 即流内管理员权限
admin_required = stream_admin_required


# ---------------------------------------------------------------- 上传校验
def _sniff_image_type(head: bytes):
    for signature, ext in IMAGE_SIGNATURES:
        if head.startswith(signature):
            return ext
    return None


def sniff_image_type(head: bytes):
    """公开版魔数识别，供 raw body 上传（M7）判断真实格式用。"""
    return _sniff_image_type(head)


def save_upload_image(file_storage, sub_dir="records"):
    """
    校验并保存一张图片。
    返回 (True, 相对 uploads 的路径) 或 (False, 错误原因)。
    顺序：有无文件 -> 后缀白名单 -> 体积 -> 真实文件头 -> 重命名落盘。
    """
    if file_storage is None or not file_storage.filename:
        return False, "未接收到图片文件"

    filename = file_storage.filename
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if ext not in Config.ALLOWED_EXTENSIONS:
        return False, "只允许上传 jpg / jpeg / png 图片"

    data = file_storage.read()
    file_storage.seek(0)
    if not data:
        return False, "图片内容为空"
    if len(data) > Config.MAX_IMAGE_BYTES:
        return False, "图片超过 2MB 限制"

    real_ext = _sniff_image_type(data[:16])
    if real_ext is None:
        return False, "文件内容不是有效图片（疑似改后缀绕过）"
    if real_ext == "png" and ext != "png":
        return False, "文件后缀与真实格式不一致"
    if real_ext == "jpg" and ext not in ("jpg", "jpeg"):
        return False, "文件后缀与真实格式不一致"

    folder = os.path.join(Config.UPLOAD_FOLDER, sub_dir)
    os.makedirs(folder, exist_ok=True)

    # 用时间戳 + 随机串重命名，丢弃客户端文件名，防 ../ 路径穿越
    safe_name = f"{datetime.now().strftime('%Y%m%d%H%M%S')}_{uuid.uuid4().hex[:10]}.{real_ext}"
    abs_path = os.path.join(folder, safe_name)
    with open(abs_path, "wb") as f:
        f.write(data)

    return True, f"{sub_dir}/{safe_name}"

# ---------------------------------------------------------------- 设备鉴权
# 设备令牌 -> 绑定流 的短缓存（M7）。
#
# 为什么：每帧上传都要验证令牌，30fps × 每帧一条 SQL 就把 MySQL 变成了帧链路的天花板。
# 缓存 5 秒：令牌被停用后最多 5 秒仍然能上报——对「心跳级」设备完全可以接受，
# 而它省下的是每秒几十次数据库往返。
_DEVICE_TOKEN_TTL = float(os.getenv("DEVICE_TOKEN_CACHE_SECONDS", "5"))
_device_token_cache = {}


def _bound_stream_for_token(token):
    """令牌对应的数据流 id；无效 / 未绑定 / 已停用返回 None。结果缓存 5 秒。"""
    now = time.time()
    hit = _device_token_cache.get(token)
    if hit is not None and now - hit[0] < _DEVICE_TOKEN_TTL:
        return hit[1]

    from models import DeviceToken

    binding = DeviceToken.query.filter_by(token=token, is_active=True).first()
    stream_id = binding.stream_id if (binding and binding.stream_id) else None
    # 无效令牌也缓存：否则一屋子伪造请求每次都能把数据库打穿
    _device_token_cache[token] = (now, stream_id)
    return stream_id


def current_device_stream_id():
    """设备令牌绑定的数据流 id；非设备接入或未绑定时返回 None。"""
    return getattr(g, "device_stream_id", None)


def device_required(fn):
    """OpenMV 用绑定到数据流的设备令牌接入，不参与用户登录体系。

    令牌必须在 device_token 表中存在且启用，并绑定了数据流；
    未绑定流 / 停用 / 伪造的令牌一律 401 拒绝，不再匿名落默认流。
    """

    @wraps(fn)
    def wrapper(*args, **kwargs):
        token = request.headers.get("X-Device-Token", "")
        stream_id = _bound_stream_for_token(token) if token else None
        if not stream_id:
            # 令牌不对要么是设备没配好，要么是有人在伪造上报，记下来供安全中心统计
            from utils.security_guard import record_event

            record_event(
                "bad_device_token",
                detail="X-Device-Token 校验失败或未绑定数据流" if token else "缺少 X-Device-Token",
                status_code=401,
            )
            return jsonify(code=401, msg="设备令牌无效或未绑定数据流"), 401
        # 把令牌绑定的数据流挂到本次请求上下文，供上报记录 / 拉参数归属使用
        g.device_stream_id = stream_id
        return fn(*args, **kwargs)

    return wrapper


# ---------------------------------------------------------------- 审计日志
def write_operation_log(action, target="", detail=""):
    """
    记录敏感操作。只 add 不 commit，跟随调用方的事务一起提交，
    这样业务失败时不会留下“假日志”。
    """
    from models import OperationLog

    user = getattr(g, "current_user", None)
    log = OperationLog(
        user_id=user.id if user else None,
        stream_id=user.stream_id if user else None,
        username=user.username if user else "system",
        action=str(action)[:100],
        target=str(target)[:100],
        detail=str(detail)[:255],
        ip=(request.headers.get("X-Forwarded-For", request.remote_addr) or "")[:50],
    )
    db.session.add(log)
