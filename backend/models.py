# -*- coding: utf-8 -*-
"""数据库 ORM 模型：数据流 / 用户 / 分拣记录 / 系统参数 / 审计日志 / 已保存设备 / 动作模板。

权限与归属模型（多数据流）：
    super_admin  总管理员：stream_id 为空，可查看所有数据流的全部数据；
    group_admin  一级管理员（流内管理员）：归属某个数据流，在本流内等同管理员，可管理本流二级账号；
    operator     二级操作员：归属某个数据流，普通查看与操作权限。

业务表都带 stream_id 归属字段：查询时按当前用户所属数据流过滤，总管理员不过滤。
"""

from datetime import datetime

from config import Config
from extensions import bcrypt, db

# ---------------------------------------------------------------- 角色常量
SUPER_ADMIN = "super_admin"    # 总管理员（跨全部数据流）
GROUP_ADMIN = "group_admin"    # 一级管理员（数据流内管理员）
OPERATOR = "operator"          # 二级操作员

# 旧角色到新角色的迁移映射：线上老库里的 admin 升级为总管理员
LEGACY_ROLE_MAP = {"admin": SUPER_ADMIN, "operator": OPERATOR}

# 每个数据流最多可创建的二级操作员数量（全局默认值）
# 实际校验走 utils/quota：流内配置 > 全局配置 > 这个默认值，均可在后台调整
MAX_OPERATORS_PER_STREAM = Config.MAX_OPERATORS_PER_STREAM


class Stream(db.Model):
    """
    数据流（一个分拣产线 / 一组账号的数据隔离单位）。

    一个数据流只有一个一级管理员（owner_id），下面挂最多 4 个二级操作员。
    业务记录、设备、动作模板、参数都按 stream_id 归到对应数据流。
    """

    __tablename__ = "sort_stream"

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    name = db.Column(db.String(64), unique=True, nullable=False, index=True)
    # 一级管理员用户 id（唯一：一个流只能有一个一级）；总管理员代管的默认流可为空
    owner_id = db.Column(db.Integer, unique=True, nullable=True)
    note = db.Column(db.String(200), default="")
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    create_time = db.Column(db.DateTime, default=datetime.now)

    def to_dict(self):
        return {
            "id": self.id,
            "name": self.name or "",
            "owner_id": self.owner_id,
            "note": self.note or "",
            "is_active": bool(self.is_active),
            "create_time": self.create_time.strftime("%Y-%m-%d %H:%M:%S")
            if self.create_time else None,
        }


class User(db.Model):
    __tablename__ = "user"

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    username = db.Column(db.String(50), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(120), nullable=False)
    # super_admin / group_admin / operator；老库里的 admin 在启动迁移时映射为 super_admin
    role = db.Column(db.String(20), nullable=False, default=OPERATOR)
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    # 所属数据流；总管理员为空（跨流），一级/二级必须归属某个流
    stream_id = db.Column(db.Integer, nullable=True, index=True)
    # 头像：存 uploads 下的相对路径（如 avatars/20261110153000_ab12cd34ef.jpg），空表示没传过
    avatar = db.Column(db.String(200))
    # 令牌版本号（M10）：改密 / 停用 / 改角色时 +1，JWT 里的 tv 对不上就判旧令牌失效。
    # 老账号迁移时补列默认 0，已发出的令牌在有效期内继续可用（不做断崖式踢下线）。
    token_version = db.Column(db.Integer, nullable=False, default=0, server_default="0")
    create_time = db.Column(db.DateTime, default=datetime.now)

    # 关联到所属数据流（joined 一次性带出，避免 to_dict 时再查一次库）。
    # 旧表没有数据库级外键约束，这里用 primaryjoin 显式指定关联列。
    stream = db.relationship(
        "Stream",
        primaryjoin="User.stream_id == Stream.id",
        foreign_keys="User.stream_id",
        lazy="joined",
    )

    def set_password(self, raw_password: str):
        """只允许通过这里写密码，业务代码里不出现明文。"""
        self.password_hash = bcrypt.generate_password_hash(raw_password).decode("utf-8")

    def check_password(self, raw_password: str) -> bool:
        if not self.password_hash:
            return False
        return bcrypt.check_password_hash(self.password_hash, raw_password)

    def bump_token_version(self) -> int:
        """
        让该账号此前签发的所有 JWT 立刻失效（M10）。

        改密、被停用、角色被调整时调用：令牌里带着签发时的 tv，
        校验时和库里的 token_version 一比，对不上就 401。
        只加不减，避免回绕。
        """
        self.token_version = int(self.token_version or 0) + 1
        return self.token_version

    def to_dict(self):
        return {
            "id": self.id,
            "username": self.username,
            "role": self.role,
            "is_active": bool(self.is_active),
            "avatar": self.avatar or "",
            "stream_id": self.stream_id,
            "stream_name": self.stream.name if self.stream else "",
            "create_time": self.create_time.strftime("%Y-%m-%d %H:%M:%S")
            if self.create_time else None,
        }


class SortRecord(db.Model):
    __tablename__ = "sort_record"

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    # 所属数据流；板端/后台摄像头等匿名上报在本轮先归入默认数据流
    stream_id = db.Column(db.Integer, nullable=True, index=True)
    fruit_type = db.Column(db.String(50), nullable=False, index=True)
    result = db.Column(db.String(20), nullable=False, index=True)  # good / bad
    confidence = db.Column(db.Float, nullable=False, default=0.0)
    area = db.Column(db.Integer, nullable=False, default=0)
    img_path = db.Column(db.String(255), nullable=False, default="")
    create_time = db.Column(db.DateTime, default=datetime.now, index=True)
    # 设备侧自增序号：设备超时重试时靠它做幂等，同一 (流, seq) 只记一条。
    # 允许为空：老固件不上报 seq，行为不受影响。
    device_seq = db.Column(db.BigInteger, nullable=True)

    # 列表页是「按流过滤 + 按时间倒序」，单列索引在排序阶段会退化成 filesort。
    # (stream_id, create_time) 的存储顺序天然含主键 id，正好覆盖
    # ORDER BY create_time DESC, id DESC 的整条排序链。
    __table_args__ = (
        db.Index("idx_stream_time", "stream_id", "create_time"),
        db.Index("idx_time_result", "create_time", "result"),
        db.UniqueConstraint("stream_id", "device_seq", name="uq_record_stream_seq"),
    )

    def to_dict(self):
        return {
            "id": self.id,
            "stream_id": self.stream_id,
            "fruit_type": self.fruit_type,
            "result": self.result,
            "confidence": round(float(self.confidence or 0), 3),
            "area": self.area or 0,
            "img_path": self.img_path or "",
            "create_time": self.create_time.strftime("%Y-%m-%d %H:%M:%S")
            if self.create_time else None,
        }


class SysSetting(db.Model):
    """识别参数：每个数据流一套独立的键值配置。"""

    __tablename__ = "sys_setting"

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    # 所属数据流
    stream_id = db.Column(db.Integer, nullable=True, index=True)
    key_name = db.Column(db.String(50), nullable=False)
    value = db.Column(db.String(100), nullable=False, default="")
    remark = db.Column(db.String(100), default="")

    # 同一数据流内键名唯一；不同流可以有同名键
    __table_args__ = (
        db.UniqueConstraint("stream_id", "key_name", name="uq_setting_stream_key"),
    )

    def to_dict(self):
        # 对外仍用 key / value，前端和 OpenMV 都按这两个名字取
        return {
            "key": self.key_name,
            "value": self.value,
            "remark": self.remark or "",
        }


class OperationLog(db.Model):
    """敏感操作审计日志：谁、在哪个数据流、什么时候、对什么做了什么。"""

    __tablename__ = "operation_log"

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    user_id = db.Column(db.Integer, index=True)
    stream_id = db.Column(db.Integer, nullable=True, index=True)
    username = db.Column(db.String(50), default="")
    action = db.Column(db.String(100), nullable=False)
    target = db.Column(db.String(100), default="")
    detail = db.Column(db.String(255), default="")
    ip = db.Column(db.String(50), default="")
    create_time = db.Column(db.DateTime, default=datetime.now, index=True)

    def to_dict(self):
        return {
            "id": self.id,
            "username": self.username,
            "action": self.action,
            "target": self.target,
            "detail": self.detail,
            "ip": self.ip,
            "stream_id": self.stream_id,
            "create_time": self.create_time.strftime("%Y-%m-%d %H:%M:%S")
            if self.create_time else None,
        }


class SecurityEvent(db.Model):
    """
    安全事件：外部「尝试攻击」行为的落地记录。

    和 operation_log 的区别：
        operation_log —— 自己人干了什么（谁改了参数、谁删了记录）
        security_event —— 外面的人想干什么（扫路径、试注入、撞密码、越权）

    写入走独立连接（见 utils/security_guard.py），不参与业务事务，
    所以业务失败也不会把安全日志一起回滚。

    count：同一来源 + 同一类型 + 同一路径在合并窗口内的累计次数。
           扫描器一秒能发几十个请求，逐条落库会把表写爆，
           合并成一条带次数的记录，既保留「次数」又不炸库。
    """

    __tablename__ = "security_event"

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    ip = db.Column(db.String(50), nullable=False, default="", index=True)
    event_type = db.Column(db.String(32), nullable=False, index=True)
    severity = db.Column(db.String(10), nullable=False, default="low")  # high / medium / low
    method = db.Column(db.String(10), default="")
    path = db.Column(db.String(255), default="")
    status_code = db.Column(db.Integer, default=0)
    username = db.Column(db.String(50), default="")
    user_agent = db.Column(db.String(200), default="")
    detail = db.Column(db.String(255), default="")
    count = db.Column(db.Integer, nullable=False, default=1)
    first_time = db.Column(db.DateTime, default=datetime.now, index=True)
    last_time = db.Column(db.DateTime, default=datetime.now, index=True)

    def to_dict(self):
        return {
            "id": self.id,
            "ip": self.ip or "",
            "event_type": self.event_type,
            "severity": self.severity,
            "method": self.method or "",
            "path": self.path or "",
            "status_code": self.status_code or 0,
            "username": self.username or "",
            "user_agent": self.user_agent or "",
            "detail": self.detail or "",
            "count": int(self.count or 1),
            "first_time": self.first_time.strftime("%Y-%m-%d %H:%M:%S")
            if self.first_time else "",
            "last_time": self.last_time.strftime("%Y-%m-%d %H:%M:%S")
            if self.last_time else "",
        }


class SavedDevice(db.Model):
    """
    已保存的设备，类似电脑 WiFi 里的「已保存网络」。

    dev_type：
        camera —— 本地摄像头（target 存设备名，或采集脚本用的序号）
        serial —— 串口设备（target 存 COM7 这种端口号）
        stream —— 网络流（target 存 http://... 的 MJPEG 地址）

    这里只存「怎么连」的参数和最近一次连接结果，
    真正的图像采集仍由 pc_camera_device.py 这类脚本完成——
    后端进程不长期占用摄像头，避免两个程序抢同一个设备。
    """

    __tablename__ = "saved_device"

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    # 所属数据流
    stream_id = db.Column(db.Integer, nullable=True, index=True)
    name = db.Column(db.String(64), nullable=False, default="")
    dev_type = db.Column(db.String(16), nullable=False)
    target = db.Column(db.String(128), nullable=False, default="")
    note = db.Column(db.String(128), default="")
    auto_connect = db.Column(db.Boolean, nullable=False, default=True)
    last_status = db.Column(db.String(16), default="")  # ok / fail / ""
    last_message = db.Column(db.String(200), default="")
    last_connect_time = db.Column(db.DateTime)
    create_time = db.Column(db.DateTime, default=datetime.now)

    # 同一数据流内不允许重复添加同一目标；不同流可以有相同目标
    __table_args__ = (
        db.UniqueConstraint("stream_id", "dev_type", "target", name="uq_device_stream_type_target"),
    )

    def to_dict(self):
        return {
            "id": self.id,
            "stream_id": self.stream_id,
            "name": self.name or "",
            "dev_type": self.dev_type,
            "target": self.target or "",
            "note": self.note or "",
            "auto_connect": bool(self.auto_connect),
            "last_status": self.last_status or "",
            "last_message": self.last_message or "",
            "last_connect_time": self.last_connect_time.strftime("%Y-%m-%d %H:%M:%S")
            if self.last_connect_time else "",
            "create_time": self.create_time.strftime("%Y-%m-%d %H:%M:%S")
            if self.create_time else "",
        }


class ArmTemplate(db.Model):
    """
    机械臂动作模板：把上位机录好的一组动作指令（文本文件）存到服务器，
    识别结果命中某个触发条件时，按模板里的步骤逐条下发串口指令。

    trigger：触发条件，对应分拣结果/品种，如 good / bad / apple / banana，
             留空表示通用模板，不自动触发，只能手动预览/下发。
    steps：JSON 数组，每条 {"order": 序号, "cmd": 指令, "delay": 间隔ms}。
    source_file：上传时的原始文件名，仅作存档展示，不参与路径拼接。
    """

    __tablename__ = "arm_template"

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    # 所属数据流
    stream_id = db.Column(db.Integer, nullable=True, index=True)
    name = db.Column(db.String(64), nullable=False, default="")
    trigger = db.Column(db.String(32), nullable=False, default="", index=True)
    steps = db.Column(db.Text, nullable=False, default="[]")
    source_file = db.Column(db.String(128), default="")
    note = db.Column(db.String(200), default="")
    step_count = db.Column(db.Integer, nullable=False, default=0)
    create_time = db.Column(db.DateTime, default=datetime.now)

    def to_dict(self):
        import json
        try:
            steps = json.loads(self.steps or "[]")
        except Exception:
            steps = []
        return {
            "id": self.id,
            "stream_id": self.stream_id,
            "name": self.name or "",
            "trigger": self.trigger or "",
            "steps": steps,
            "source_file": self.source_file or "",
            "note": self.note or "",
            "step_count": int(self.step_count or len(steps)),
            "create_time": self.create_time.strftime("%Y-%m-%d %H:%M:%S")
            if self.create_time else "",
        }


class DeviceToken(db.Model):
    """
    设备令牌与数据流的绑定关系。

    OpenMV 板端没有登录态，靠 X-Device-Token 接入；令牌在这里绑定到一条明确的
    数据流，板端上报的记录、拉取的参数都归到该流。未绑定流 / 已停用的令牌
    一律拒绝接入，不再产生无主的匿名记录。

    一条数据流可以绑定多个令牌（多块板子），一个令牌只属于一条流。
    """

    __tablename__ = "device_token"

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    # 接入令牌（板端脚本里配置的 X-Device-Token），全局唯一
    token = db.Column(db.String(80), unique=True, nullable=False, index=True)
    # 绑定的数据流；不允许为空（未归属的令牌不允许接入）
    stream_id = db.Column(db.Integer, nullable=False, index=True)
    # 板子 / 采集通道备注名，便于后台区分是哪一块硬件
    name = db.Column(db.String(64), nullable=False, default="")
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    create_time = db.Column(db.DateTime, default=datetime.now)

    # 关联到绑定的数据流（joined 一次性带出流名）
    stream = db.relationship(
        "Stream",
        primaryjoin="DeviceToken.stream_id == Stream.id",
        foreign_keys="DeviceToken.stream_id",
        lazy="joined",
    )

    def to_dict(self):
        return {
            "id": self.id,
            "token": self.token,
            "stream_id": self.stream_id,
            "stream_name": self.stream.name if self.stream else "",
            "name": self.name or "",
            "is_active": bool(self.is_active),
            "create_time": self.create_time.strftime("%Y-%m-%d %H:%M:%S")
            if self.create_time else None,
        }


class SystemConfig(db.Model):
    """
    系统级配置（key-value），与按数据流归属的 SysSetting 区分开。

    这里存的是「整站只有一份」的容量上限类参数，例如：
        max_register_streams      开放注册的数据流名额上限
        security_event_max_rows   安全事件表条数硬上限

    由总管理员在安全中心修改；未配置时回退到 Config 里的默认值。
    """

    __tablename__ = "system_config"

    # 配置键，主键；值统一存字符串，读取时按用途转 int
    key = db.Column(db.String(64), primary_key=True)
    value = db.Column(db.String(255), nullable=False, default="")
    remark = db.Column(db.String(200), default="")
    updated_at = db.Column(db.DateTime, default=datetime.now, onupdate=datetime.now)

    def to_dict(self):
        return {
            "key": self.key,
            "value": self.value or "",
            "remark": self.remark or "",
            "updated_at": self.updated_at.strftime("%Y-%m-%d %H:%M:%S")
            if self.updated_at else None,
        }
