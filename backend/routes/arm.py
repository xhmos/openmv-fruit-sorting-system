# -*- coding: utf-8 -*-
"""
机械臂动作模板管理：上传文本指令文件 -> 解析成动作步骤 -> 存库 -> 预览/删除。

模板文件约定（纯文本，一行一条指令）：
    · 支持 .txt / .ini / .csv，UTF-8 或 GBK 编码；
    · 以 #、;、// 开头的行是注释，空行跳过；
    · 一行一条指令，可在后面用逗号或空格带「延迟毫秒」，例如：
        K3(10-19,1000),800
        # 注释行
        #1PSCK+1500!
    · 解析后每条步骤记为 {order, cmd, delay}。

指令安全：
    串口指令只允许出现机械臂协议里的字符（字母数字、#、!、+、-、逗号、
    括号、空格），不接受分号管道反引号等 shell/脚本字符，防止上传文件注入。
    后端只做解析存档，真正下发时再由 arm_controller 走串口，本模块不执行指令。

权限：
    列表 / 详情 —— 已登录即可查看；
    上传 / 删除 —— 仅管理员（admin_required）。
"""

import json
import re
from datetime import datetime

from flask import Blueprint, jsonify, request

from config import Config
from extensions import db
from models import ArmTemplate
from utils.security import (
    admin_required,
    apply_stream_scope,
    current_stream_id,
    ensure_same_stream,
    login_required,
    sanitize_text,
    write_operation_log,
)

arm_bp = Blueprint("arm", __name__)

# 允许上传的文本后缀
ALLOWED_EXTS = {".txt", ".ini", ".csv", ".cfg"}

# 单条指令允许的字符集：机械臂协议字符 + 常规数字字母符号
# 不含 ; | ` $ (反引号) & 等可被脚本/ shell 解释的字符
_CMD_RE = re.compile(r"^[A-Za-z0-9#!+\-(),.\s]*$")

# 一条指令里可识别的协议片段（动作组/单帧/舵机），用于校验至少是条合法指令
_KNOWN_CMD_RE = re.compile(
    r"^(K\d+\(|G\d+-|#\d+(PSCK|PULK|PULR|PMOD|PRAD|PCLE|PID|PVER)|CLASS\d)",
    re.IGNORECASE,
)

MAX_FILE_BYTES = 256 * 1024       # 文本模板最多 256KB
MAX_STEPS = 200                    # 一个模板最多 200 条步骤
MAX_DELAY_MS = 10000               # 单步延迟上限 10 秒


def _decode_bytes(raw: bytes) -> str:
    """按 UTF-8 解码，失败回退 GBK，尽量不丢中文注释。"""
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("gbk", errors="replace")


def _parse_template_text(text: str):
    """
    把模板文本解析成步骤列表。
    返回 (steps, warnings)：steps=[{order, cmd, delay}]，warnings 为跳过原因列表。
    """
    steps = []
    warnings = []
    order = 0

    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        # 注释行：; 或 // 开头；# 只有后面不接数字时才算注释（#1PULK! 是舵机指令）
        if line.startswith((";", "//")):
            continue
        if line.startswith("#") and not re.match(r"#\d", line):
            continue

        # 拆出指令和可选延迟：只取行尾最后一个独立数字当延迟（括号内的逗号/数字属于指令）
        delay = 0
        m_delay = re.search(r"[\s,]+(\d{1,5})\s*$", line)
        if m_delay and m_delay.group(1).isdigit():
            delay = max(0, min(MAX_DELAY_MS, int(m_delay.group(1))))
            cmd = line[:m_delay.start()].strip().rstrip(",")
        else:
            cmd = line

        if not cmd:
            continue
        if not _CMD_RE.match(cmd):
            warnings.append("含非法字符，已跳过：%s" % cmd[:40])
            continue
        if not _KNOWN_CMD_RE.match(cmd):
            warnings.append("不像已知机械臂指令，已跳过：%s" % cmd[:40])
            continue

        order += 1
        steps.append({"order": order, "cmd": cmd, "delay": delay})

        if len(steps) >= MAX_STEPS:
            warnings.append("步骤超过 %d 条，其余忽略" % MAX_STEPS)
            break

    return steps, warnings


# ---------------------------------------------------------------- 列表
@arm_bp.get("/templates")
@login_required
def list_templates():
    stmt = apply_stream_scope(
        db.select(ArmTemplate), ArmTemplate
    ).order_by(ArmTemplate.id.desc())
    items = db.session.execute(stmt).scalars().all()
    return jsonify(code=0, msg="ok", data={"items": [t.to_dict() for t in items]})


# ---------------------------------------------------------------- 详情
@arm_bp.get("/templates/<int:tpl_id>")
@login_required
def get_template(tpl_id):
    tpl = db.session.get(ArmTemplate, tpl_id)
    if tpl is None:
        return jsonify(code=404, msg="模板不存在或已被删除"), 404
    tpl, error = ensure_same_stream(tpl)
    if error:
        return error
    return jsonify(code=0, msg="ok", data=tpl.to_dict())


# ---------------------------------------------------------------- 上传
@arm_bp.post("/templates")
@admin_required
def upload_template():
    """
    上传文本模板文件。表单字段：
        file   文本文件（.txt/.ini/.csv）
        name   模板名（可选，缺省用文件名）
        trigger 触发条件 good/bad/品种（可选）
        note   备注（可选）
    """
    file = request.files.get("file")
    if file is None or not file.filename:
        return jsonify(code=400, msg="没有收到模板文件"), 400

    filename = file.filename or "未命名"
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if ("." + ext) not in ALLOWED_EXTS:
        return jsonify(code=400, msg="只支持 txt / ini / csv / cfg 文本文件"), 400

    raw = file.read()
    if not raw:
        return jsonify(code=400, msg="文件内容为空"), 400
    if len(raw) > MAX_FILE_BYTES:
        return jsonify(code=400, msg="文件超过 256KB 限制"), 400

    text = _decode_bytes(raw)
    steps, warnings = _parse_template_text(text)
    if not steps:
        return jsonify(code=400, msg="没有解析到有效指令行，文件格式可能不对"), 400

    name = sanitize_text(request.form.get("name"), 64).strip() or filename.rsplit(".", 1)[0]
    trigger = sanitize_text(request.form.get("trigger"), 32).strip().lower()
    note = sanitize_text(request.form.get("note"), 200).strip()

    # 模板归属当前数据流；总管理员未选定流时拒绝写入，不产生无主模板
    sid = current_stream_id()
    if not sid:
        return jsonify(code=400, msg="请先选择要归属的数据流"), 400

    tpl = ArmTemplate(
        name=name,
        trigger=trigger,
        steps=json.dumps(steps, ensure_ascii=False),
        source_file=filename[:128],
        note=note,
        step_count=len(steps),
        stream_id=sid,
    )
    db.session.add(tpl)
    db.session.flush()

    write_operation_log(
        "上传机械臂模板", target=name, detail="%d 条步骤；%s" % (len(steps), filename)
    )
    db.session.commit()

    return jsonify(
        code=0,
        msg="已保存 %d 条动作步骤" % len(steps),
        data={"item": tpl.to_dict(), "warnings": warnings},
    ), 201


# ---------------------------------------------------------------- 删除
@arm_bp.delete("/templates/<int:tpl_id>")
@admin_required
def delete_template(tpl_id):
    tpl = db.session.get(ArmTemplate, tpl_id)
    if tpl is None:
        return jsonify(code=404, msg="模板不存在或已被删除"), 404
    tpl, error = ensure_same_stream(tpl)
    if error:
        return error

    write_operation_log("删除机械臂模板", target=tpl.name, detail="步骤数 %d" % tpl.step_count)
    db.session.delete(tpl)
    db.session.commit()
    return jsonify(code=0, msg="已删除")


# ---------------------------------------------------------------- 手动下发（演练）
@arm_bp.post("/templates/<int:tpl_id>/run")
@admin_required
def run_template(tpl_id):
    """
    把模板步骤逐条交给 arm_controller 下发（串口未配置时为演练模式）。
    注意：这里按步骤顺序下发，delay 由控制器侧节流；本接口不阻塞等待整条播完。
    """
    tpl = db.session.get(ArmTemplate, tpl_id)
    if tpl is None:
        return jsonify(code=404, msg="模板不存在或已被删除"), 404
    tpl, error = ensure_same_stream(tpl)
    if error:
        return error

    from services.camera_service import _get_arm

    arm = _get_arm()
    steps = json.loads(tpl.steps or "[]")
    sent = arm.run_steps(steps)

    write_operation_log("手动下发机械臂模板", target=tpl.name, detail="下发 %d/%d 条" % (sent, tpl.step_count))
    db.session.commit()

    return jsonify(code=0, msg="已下发 %d 条指令" % sent, data={"sent": sent})
