# -*- coding: utf-8 -*-
"""程序入口：创建 Flask 应用 + SocketIO 启动。"""

import logging
import os

from flask import Flask, jsonify, send_from_directory
from flask_cors import CORS

from config import Config
from extensions import bcrypt, db, limiter, socketio

logger = logging.getLogger(__name__)


def _seed_admin(app):
    """首次启动创建默认总管理员，已存在就跳过（幂等）。"""
    from models import SUPER_ADMIN, User

    username = app.config["DEFAULT_ADMIN_USER"]
    if User.query.filter_by(username=username).first():
        return
    user = User(username=username, role=SUPER_ADMIN, is_active=True, stream_id=None)
    user.set_password(app.config["DEFAULT_ADMIN_PASSWORD"])
    db.session.add(user)
    db.session.commit()
    # 不把密码打进日志：日志文件可能被拷走
    logger.info("已创建默认总管理员：%s（请尽快修改默认密码）", username)


def create_app():
    app = Flask(__name__)
    app.config.from_object(Config)

    # 日志要在最前面初始化，后面所有模块的 logger 都会用这套 handler
    from utils.applog import setup_logging

    setup_logging()

    os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)

    db.init_app(app)
    bcrypt.init_app(app)
    limiter.init_app(app)

    # 只放行白名单域名，不使用 *
    # 白名单 = .env 配置 + 本机各网卡地址（见 config.py 的 _build_cors_origins）
    CORS(
        app,
        resources={r"/api/*": {"origins": app.config["CORS_ORIGINS"]}},
        supports_credentials=True,
    )
    socketio.init_app(app, cors_allowed_origins=app.config["CORS_ORIGINS"])

    # 生产环境跑在 Nginx 后面：不还原真实客户端 IP 的话，所有请求的来源都是
    # Nginx 容器的内网地址，登录限流会变成"全体用户共用一个额度"，很容易误伤。
    # 放在 socketio.init_app 之后，ProxyFix 处于最外层，REST 和 WebSocket 都生效。
    from werkzeug.middleware.proxy_fix import ProxyFix

    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

    # 安全审计 + 安全响应头。放在最前面，后面所有请求（含 404）都会经过它。
    from utils.security_guard import install_security_guard

    install_security_guard(app)

    # ---------- 蓝图注册 ----------
    from routes.auth import auth_bp
    from routes.device import device_bp
    from routes.record import record_bp
    from routes.security import security_bp
    from routes.setting import setting_bp
    from routes.system import system_bp
    from routes.train import train_bp
    from routes.arm import arm_bp
    from routes.user import user_bp
    from routes.stream import stream_bp

    app.register_blueprint(auth_bp, url_prefix="/api/auth")
    app.register_blueprint(device_bp, url_prefix="/api/device")
    app.register_blueprint(record_bp, url_prefix="/api/record")
    app.register_blueprint(security_bp, url_prefix="/api/security")
    app.register_blueprint(setting_bp, url_prefix="/api/setting")
    app.register_blueprint(system_bp, url_prefix="/api/system")
    app.register_blueprint(train_bp, url_prefix="/api/train")
    app.register_blueprint(arm_bp, url_prefix="/api/arm")
    app.register_blueprint(user_bp, url_prefix="/api/user")
    app.register_blueprint(stream_bp, url_prefix="/api/stream")

    # ---------- 上传图片的访问入口 ----------
    @app.get("/uploads/<path:filename>")
    def uploaded_file(filename):
        # send_from_directory 内部做了路径穿越防护
        resp = send_from_directory(app.config["UPLOAD_FOLDER"], filename, max_age=60)
        # 安卓安装包默认会被识别成 octet-stream，覆盖为 apk 专用 MIME，手机端可直接调起安装
        if filename.lower().endswith(".apk"):
            resp.headers["Content-Type"] = "application/vnd.android.package-archive"
        return resp

    # ---------- 统一错误响应 ----------
    @app.errorhandler(413)
    def too_large(_):
        return jsonify(code=413, msg="上传内容超过大小限制"), 413

    @app.errorhandler(429)
    def too_many(_):
        return jsonify(code=429, msg="请求过于频繁，请稍后再试"), 429

    @app.get("/api/health")
    def health():
        return jsonify(code=0, msg="ok", data={"service": "fruit-sorting-backend"})

    # ---------- SocketIO 连接鉴权 ----------
    # 之前是裸广播：任何人连上 /socket.io/ 就能收到全量分拣数据。
    # 现在握手阶段必须携带有效 JWT（放在 auth 里），否则拒绝连接。
    @socketio.on("connect")
    def _check_socket_auth(auth):
        from models import User
        from utils.security import decode_token

        token = ""
        if isinstance(auth, dict):
            token = (auth.get("token") or "").strip()

        if not token:
            logger.warning("SocketIO 拒绝连接：未携带令牌")
            return False

        try:
            payload = decode_token(token)
        except Exception:
            logger.warning("SocketIO 拒绝连接：令牌无效或已过期")
            return False

        # 和 REST 接口一样，以数据库为准，不信任 token 里的 role
        user = db.session.get(User, payload.get("uid"))
        if user is None or not user.is_active:
            logger.warning("SocketIO 拒绝连接：账号不存在或已被禁用")
            return False

        # 按角色 / 数据流加入对应房间，新记录只推给同流与总管理员
        from flask_socketio import join_room
        from utils.realtime import rooms_for_user

        for room in rooms_for_user(user):
            join_room(room)
        logger.info("SocketIO 已连接：%s (%s)", user.username, user.role)
        return True

    # ---------- 建表 + 初始数据 ----------
    with app.app_context():
        db.create_all()
        # 多数据流结构迁移：补归属列、建默认流、回填历史数据、旧角色升级
        from utils.tenant_migrate import run_tenant_migration

        run_tenant_migration()
        _seed_admin(app)

    logger.info("应用初始化完成，跨域白名单：%s", ", ".join(app.config["CORS_ORIGINS"]))

    # ---------- 分拣记录批量写（M5） ----------
    # 只在这里注册应用引用和退出钩子，后台线程等第一条记录进队列时才启动
    from services import write_buffer

    write_buffer.init_app(app)

    # ---------- 启动时的安全巡检提示 ----------
    # 这几项是「示例值 / 短密钥」级别的风险，改了会影响现有设备或登录，
    # 所以不擅自替换，只在日志里显式提醒。
    if app.config["DEVICE_TOKEN"] == "openmv-device-2026":
        logger.warning(
            "DEVICE_TOKEN 仍是示例值 openmv-device-2026，知道它的人可以伪造设备上报。"
            "请在 .env 生成随机串，并同步修改 openmv_script/main.py、nn_classify.py"
        )
    if len(app.config["JWT_SECRET"]) < 32 or app.config["JWT_SECRET"] == app.config["SECRET_KEY"]:
        logger.warning("JWT_SECRET 过短或与 SECRET_KEY 相同，令牌存在被伪造风险")

    return app


app = create_app()


if __name__ == "__main__":
    # 开发环境默认 debug=True；部署时用 FLASK_DEBUG=0 关掉
    debug = os.getenv("FLASK_DEBUG", "1") == "1"

    # Werkzeug 的 reloader 会把本文件跑两遍，只在真正服务的子进程里起清理线程
    if (not debug) or os.environ.get("WERKZEUG_RUN_MAIN") == "true":
        from utils.housekeeping import start_cleanup_thread

        start_cleanup_thread(app)

    # allow_unsafe_werkzeug=True 是 Flask-SocketIO 开发模式下用 Werkzeug 的开关
    socketio.run(
        app,
        host=os.getenv("HOST", "0.0.0.0"),
        port=int(os.getenv("PORT", "5000")),
        debug=debug,
        allow_unsafe_werkzeug=True,
    )
