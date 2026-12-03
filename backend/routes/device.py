# -*- coding: utf-8 -*-
"""设备接口：OpenMV 上报识别结果、上传实时帧、MJPEG 取流，以及后端直连摄像头。"""

import os
import time
from datetime import datetime
from uuid import uuid4

from flask import Blueprint, Response, current_app, jsonify, request

from config import Config
from extensions import db, socketio
from models import SavedDevice, SortRecord, SUPER_ADMIN, User
from services import write_buffer
from services.camera_service import (
    _trigger_arm,
    claim_stream_lock,
    get_camera_service,
    release_stream_lock,
    request_remote_stop,
    start_lock_sync,
    stream_status,
)
from services.device_state import build_status, touch
from utils.idempotency import idempotent
from utils.security import (
    admin_required,
    current_device_stream_id,
    current_stream_id,
    decode_token,
    device_required,
    login_required,
    resolve_stream_id,
    sanitize_text,
    save_upload_image,
    sniff_image_type,
    write_operation_log,
)

device_bp = Blueprint("device", __name__)


def _as_bool(value, default=False):
    """JSON 里可能是 true / False / "true" / 1，统一成布尔，避免 "false" 被当成真。"""
    if isinstance(value, bool):
        return value
    if value is None:
        return default
    return str(value).strip().lower() in ("1", "true", "yes", "on")

RESULT_WHITELIST = {"good", "bad"}
LIVE_DIR = os.path.join(Config.UPLOAD_FOLDER, "live")
LIVE_FILE = os.path.join(LIVE_DIR, "latest.jpg")
VIDEO_DIR = os.path.join(Config.UPLOAD_FOLDER, "videos")
VIDEO_EXTS = (".mp4", ".avi", ".mov")


def _live_file(stream_id):
    """
    某条数据流的实时帧落点。

    按流分目录存是关键：原来所有设备都覆盖同一个 uploads/live/latest.jpg，
    两条流同时推帧时，看板上 A 流的画面会被 B 流的帧顶掉。
    """
    if stream_id in (None, "", 0):
        return LIVE_FILE
    return os.path.join(LIVE_DIR, f"stream_{int(stream_id)}", "latest.jpg")


# 落盘节流（M7）：内存缓存生效时，磁盘最多每 0.1 秒写一次。
# 读端优先读内存，磁盘只是 Redis 不可用/过期时的兜底；10fps 的兜底画面够用，
# 而省下来的磁盘写正好是帧率上不去的那部分。
_DISK_PERSIST_INTERVAL = float(os.getenv("FRAME_DISK_INTERVAL", "0.1"))
_last_persist_at = {}


def _should_persist(stream_id, cached):
    """这一帧要不要真的写盘。内存缓存没写成功时一律写盘，不能靠一个不存在的兜底。"""
    if not cached:
        return True
    now = time.time()
    key = int(stream_id) if stream_id else 0
    if now - _last_persist_at.get(key, 0.0) >= _DISK_PERSIST_INTERVAL:
        _last_persist_at[key] = now
        return True
    return False


def _media_stream_id(raw_stream_id):
    """
    取流入口的归属解析（/stream、/live 这类浏览器 <img> 直连的地址）。

    一级 / 二级：固定读自己账号所属的流，忽略 URL 上的参数，防越权偷看别流画面。
    总管理员：必须显式带 ?stream_id=，否则拒绝 —— 多路画面本来就无法同时显示，
               与其随便挑一张糊弄，不如让他先选。
    """
    try:
        payload = decode_token(request.args.get("token", ""))
    except Exception:
        return None, (jsonify(code=401, msg="token 无效或已过期"), 401)

    user = db.session.get(User, payload.get("uid"))
    if user is not None and user.role != SUPER_ADMIN:
        return user.stream_id, None

    sid, error = resolve_stream_id(raw_stream_id)
    if error:
        return None, error
    if sid is None:
        return None, (jsonify(code=400, msg="请先选择要接入的数据流"), 400)
    return sid, None


def _record_exists(stream_id, device_seq):
    """
    同一设备序号是否已经入过库。

    要同时查「库里」和「还没落库的缓冲区」——批量写之后，
    记录从上报到入库中间有最多 200ms 的空档，只查库会把重试当成新记录。
    """
    if SortRecord.query.filter_by(stream_id=stream_id, device_seq=device_seq).first() is not None:
        return True
    return write_buffer.contains_seq(stream_id, device_seq)


@device_bp.post("/report")
@device_required
@idempotent("device-report")
def report():
    """OpenMV 识别完成后调用：表单字段 + 一张标记图。"""
    fruit_type = sanitize_text(request.form.get("fruit_type"), 30)
    result = (request.form.get("result") or "").strip().lower()

    if not fruit_type:
        return jsonify(code=400, msg="fruit_type 不能为空"), 400
    if result not in RESULT_WHITELIST:
        return jsonify(code=400, msg="result 只能是 good / bad"), 400

    try:
        confidence = float(request.form.get("confidence", 0))
        area = int(float(request.form.get("area", 0)))
    except (TypeError, ValueError):
        return jsonify(code=400, msg="confidence / area 必须是数字"), 400

    # 收敛到合法区间，脏数据不进库
    confidence = max(0.0, min(1.0, confidence))
    area = max(0, area)

    img_path = ""
    image = request.files.get("image")
    if image is not None and image.filename:
        ok, path_or_msg = save_upload_image(image, sub_dir="records")
        if not ok:
            return jsonify(code=400, msg=path_or_msg), 400
        img_path = path_or_msg

    # 归属设备令牌绑定的数据流；装饰器已保证绑定存在，这里再防御一次
    stream_id = current_device_stream_id()
    if not stream_id:
        return jsonify(code=401, msg="设备未绑定数据流"), 401

    # 设备侧自增序号（可选）：板端网络超时重发时靠它去重，同一 (流, seq) 只记一条
    device_seq = None
    seq_raw = (request.form.get("seq") or "").strip()
    if seq_raw:
        try:
            device_seq = int(seq_raw)
        except (TypeError, ValueError):
            return jsonify(code=400, msg="seq 必须是整数"), 400
        if _record_exists(stream_id, device_seq):
            # 重复上报直接告诉他成功，既不改数也不再推一条给看板
            return (
                jsonify(code=0, msg="该记录已入库（重复上报已忽略）", data={"duplicate": True, "seq": device_seq}),
                200,
            )

    # 进批量写队列：不再每条记录一次 commit，由 write_buffer 攒批落库后再推送
    record = SortRecord(
        fruit_type=fruit_type,
        result=result,
        confidence=confidence,
        area=area,
        img_path=img_path,
        stream_id=stream_id,
        device_seq=device_seq,
        # 显式给时间：批量落库前 to_dict 也能返回正常值，且顺序与上报一致
        create_time=datetime.now(),
    )
    write_buffer.add(record)

    # 记一笔设备心跳：看板靠这个判断板子还在不在（按流记，不串台）
    touch("report", request.remote_addr or "", stream_id)

    payload = record.to_dict()
    payload["img_url"] = f"/uploads/{img_path}" if img_path else ""

    # 识别结果 -> 选动作组，串口下发给机械臂（模板限定本流；未配串口时为演练模式）
    try:
        _trigger_arm(fruit_type, result, stream_id)
    except Exception as arm_exc:
        current_app.logger.warning("机械臂触发失败：%s" % arm_exc)

    return jsonify(code=0, msg="上报成功", data=payload), 201


def _save_raw_frame():
    """
    读取 raw body 形式的帧（M7 的新上传方式）。

    返回 (data, error)：
        data 为 None 且 error 为 None —— 这次不是 raw 模式，调用方走老的 multipart；
        data 为 None 且 error 不为 None —— 是 raw 但内容不合格，直接回错误。

    为什么只认 JPEG：板端 OpenMV 出的就是 JPEG，raw 模式落点固定写 latest.jpg；
    收一张 PNG 却叫 latest.jpg，读端按 image/jpeg 声明发出去，浏览器能不能解全看运气。
    """
    ctype = (request.content_type or "").lower()
    if not ctype.startswith("image/"):
        return None, None

    data = request.get_data(cache=False, as_text=False)
    if not data:
        return None, (jsonify(code=400, msg="未接收到图片"), 400)
    if len(data) > Config.MAX_FRAME_BYTES:
        return None, (jsonify(code=413, msg="单帧超过大小限制"), 413)
    if sniff_image_type(data[:16]) != "jpg":
        return None, (jsonify(code=400, msg="raw body 只接受 JPEG，PNG 请继续用表单上传"), 400)
    return data, None


@device_bp.post("/frame")
@device_required
def upload_frame():
    """
    OpenMV 持续上传当前画面，覆盖成 <流目录>/latest.jpg，供 MJPEG 取流。

    两种上传方式都收（M7）：
        raw body（推荐）—— `Content-Type: image/jpeg` 直接塞 JPEG 字节，
                            服务端不做 base64 / multipart 解析，省 30~40% CPU；
        表单（兼容）    —— 老固件 multipart 传 image 文件，行为与改造前一致。
    """
    raw, raw_error = _save_raw_frame()
    if raw_error:
        return raw_error

    if raw is not None:
        data = raw
    else:
        image = request.files.get("image")
        if image is None or not image.filename:
            return jsonify(code=400, msg="未接收到图片"), 400
        ok, path_or_msg = save_upload_image(image, sub_dir="live/_tmp")
        if not ok:
            return jsonify(code=400, msg=path_or_msg), 400
        src = os.path.join(Config.UPLOAD_FOLDER, path_or_msg)
        try:
            with open(src, "rb") as f:
                data = f.read()
        finally:
            try:
                os.remove(src)
            except OSError:
                pass

    # 帧归属设备令牌绑定的流：每条流各存一份，互不覆盖
    stream_id = current_device_stream_id()
    live_file = _live_file(stream_id)

    # 先进内存缓存（读端优先读它），再决定要不要落盘
    from services import frame_cache

    cached = frame_cache.put(stream_id, data)

    if _should_persist(stream_id, cached):
        os.makedirs(os.path.dirname(live_file), exist_ok=True)
        # 写临时文件再原子替换：读端永远不会读到半个文件。
        # 临时名带随机串，多块板子 / 多个 worker 同时写同一条流也不会互相踩。
        tmp = f"{live_file}.{uuid4().hex[:8]}.tmp"
        try:
            with open(tmp, "wb") as f:
                f.write(data)
            os.replace(tmp, live_file)
        finally:
            if os.path.exists(tmp):
                try:
                    os.remove(tmp)
                except OSError:
                    pass

    # 帧上传也算心跳：板子只推画面不出结果时，也能看到它在线
    touch("frame", request.remote_addr or "", stream_id)

    # 带上流 id，只推给本流房间与总管理员，不再全站广播
    from utils.realtime import broadcast_frame

    broadcast_frame({"ts": int(time.time() * 1000), "stream_id": stream_id}, stream_id)
    return jsonify(code=0, msg="ok")


@device_bp.get("/stream")
def stream():
    """
    MJPEG 实时流。浏览器 <img> 无法带 Authorization 头，
    所以这里用 ?token=<JWT> 校验身份，并靠 ?stream_id= 指定要接哪条流。
    """
    stream_id, error = _media_stream_id(request.args.get("stream_id"))
    if error:
        return error
    live_file = _live_file(stream_id)

    def _read_frame():
        """优先取内存里那一帧（M7）；没有就回退读磁盘，画面不会断。"""
        from services import frame_cache

        data = frame_cache.get(stream_id)
        if data:
            return data
        try:
            with open(live_file, "rb") as f:
                return f.read()
        except OSError:
            return None

    def gen():
        last_data = b""
        last_emit = 0.0
        while True:
            data = _read_frame()
            now = time.time()
            # 有新帧立刻吐（延迟从 ~150ms 降到 ~50ms）；同一帧最多 0.5 秒重发一次当心跳，
            # 完全不发的话中间的代理会认为连接空闲把它掐掉
            if data and (data != last_data or now - last_emit >= 0.5):
                last_data = data
                last_emit = now
                yield (
                    b"--frame\r\n"
                    b"Content-Type: image/jpeg\r\n"
                    b"Content-Length: " + str(len(data)).encode() + b"\r\n\r\n"
                    + data
                    + b"\r\n"
                )
            time.sleep(0.05)

    return Response(
        gen(),
        mimetype="multipart/x-mixed-replace; boundary=frame",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@device_bp.get("/status")
@login_required
def device_status():
    """
    设备在线状态。

    判定口径：最近一次「识别结果上报」或「实时帧上传」距今不超过
    DEVICE_OFFLINE_SECONDS（默认 120 秒）就算在线。
    进程内存里没有记录时（比如刚重启），用数据库最后一条分拣记录兜底，
    避免重启后看板显示「从未收到设备数据」。
    """
    db_last_ts = 0.0
    stream_id = current_stream_id()
    query = db.session.query(SortRecord)
    if stream_id is not None:
        # 指定了流就只看这条流：总管理员切到 A 流时，不能被 B 流的记录“续命”成在线
        query = query.filter(SortRecord.stream_id == stream_id)
    last = query.order_by(SortRecord.id.desc()).first()
    if last is not None and last.create_time is not None:
        db_last_ts = last.create_time.timestamp()

    data = build_status(Config.DEVICE_OFFLINE_SECONDS, db_last_ts, stream_id=stream_id)
    return jsonify(code=0, msg="ok", data=data)


@device_bp.get("/latest")
@login_required
def latest():
    """最新一条分拣记录，页面打开时先渲染一次（按当前接入流取）。"""
    stream_id = current_stream_id()
    query = db.session.query(SortRecord)
    if stream_id is not None:
        query = query.filter(SortRecord.stream_id == stream_id)
    record = query.order_by(SortRecord.id.desc()).first()
    if record is None:
        return jsonify(code=0, msg="ok", data=None)
    data = record.to_dict()
    data["img_url"] = f"/uploads/{record.img_path}" if record.img_path else ""
    return jsonify(code=0, msg="ok", data=data)


# ======================= 后端直连摄像头 =======================

@device_bp.get("/live")
def live():
    """
    摄像头实时流：直接读内存里那张 JPEG，不落盘。

    与 /stream 的区别：
        /stream —— 读设备端（OpenMV 板 / pc_camera_device.py）上传的 latest.jpg
        /live   —— 读后端自己抓的帧，全程只在内存里，不会写任何文件
    """
    stream_id, error = _media_stream_id(request.args.get("stream_id"))
    if error:
        return error
    service = get_camera_service(stream_id)

    def gen():
        last_ts = 0.0
        while True:
            data, ts = service.latest_jpeg()
            if data and ts != last_ts:
                last_ts = ts
                yield (
                    b"--frame\r\n"
                    b"Content-Type: image/jpeg\r\n"
                    b"Content-Length: " + str(len(data)).encode() + b"\r\n\r\n"
                    + data
                    + b"\r\n"
                )
            else:
                time.sleep(0.05)  # 还没新帧，别空转烧 CPU

    return Response(
        gen(),
        mimetype="multipart/x-mixed-replace; boundary=frame",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@device_bp.get("/camera/status")
@login_required
def camera_status():
    """
    采集服务状态：按当前接入流返回，各流的采集互不干扰。

    多 worker 下不能只看本地实例：采集可能跑在别的 worker 里，
    这里会读 Redis 里那份状态快照，否则刷新几次页面状态就在「运行/停止」之间闪。
    """
    return jsonify(code=0, msg="ok", data=stream_status(current_stream_id()))


@device_bp.post("/camera/start")
@admin_required
@idempotent("camera-start")
def camera_start():
    """启动采集。没指定 source 时自动挑「我的设备」里第一个摄像头。"""
    body = request.get_json(silent=True) or {}
    source = str(body.get("source") or "").strip()

    if not source:
        dev = (
            SavedDevice.query.filter_by(dev_type="camera")
            .order_by(SavedDevice.id.asc())
            .first()
        )
        source = dev.target if dev else "0"

    try:
        fps = int(body.get("fps") or 8)
        min_area = int(body.get("min_area") or 300)
        cooldown = float(body.get("cooldown") or 3.0)
        min_confidence = float(body.get("min_confidence") or 0.65)
    except (TypeError, ValueError):
        return jsonify(code=400, msg="fps / min_area / cooldown / min_confidence 必须是数字"), 400

    # 采集记录要归属启动人所属数据流；总管理员未选定流时拒绝启动，不落匿名记录
    sid = current_stream_id()
    if not sid:
        return jsonify(code=400, msg="请先选择要采集的数据流"), 400

    service = get_camera_service(sid)
    # 摄像头是独占硬件：先抢归属锁，抢不到说明别的 worker 正在采这条流
    if not service.status().get("running") and not claim_stream_lock(sid):
        return (
            jsonify(code=409, msg="该数据流已在其它服务实例中采集，请先停止后再启动"),
            409,
        )

    ok, msg = service.start(
        current_app._get_current_object(),
        source=source,
        fps=fps,
        detect=_as_bool(body.get("detect"), True),
        snapshot=_as_bool(body.get("snapshot"), True),
        record=_as_bool(body.get("record"), False),
        min_area=min_area,
        cooldown=cooldown,
        min_confidence=min_confidence,
        stream_id=sid,
    )

    if ok:
        # 起一个续期线程：定期刷新锁 TTL、写状态快照、响应别的 worker 发来的停止请求
        start_lock_sync(service, sid)
    else:
        # 启动失败（比如摄像头被占用）要立刻放锁，否则 60 秒内谁都启动不了
        release_stream_lock(sid)

    write_operation_log("启动摄像头采集", target=source, detail="fps=%d" % fps)
    db.session.commit()

    return jsonify(code=0 if ok else 500, msg=msg, data=stream_status(sid))


@device_bp.post("/camera/stop")
@admin_required
@idempotent("camera-stop")
def camera_stop():
    """停止采集，释放摄像头（只停当前接入流的采集，不影响别的流）。"""
    sid = current_stream_id()
    if not sid:
        return jsonify(code=400, msg="请先选择要操作的数据流"), 400
    service = get_camera_service(sid)
    if service.status().get("running"):
        ok, msg = service.stop()
        release_stream_lock(sid)
    else:
        # 本地没在采，可能是别的 worker 在采：发一个停止标记，由持有者自己发现后停
        if request_remote_stop(sid):
            ok, msg = True, "已通知采集实例停止"
        else:
            ok, msg = False, "当前没有正在运行的采集服务"

    write_operation_log("停止摄像头采集", target="camera", detail="stream=%s" % sid)
    db.session.commit()
    return jsonify(code=0 if ok else 500, msg=msg, data=stream_status(sid))


@device_bp.patch("/camera/config")
@admin_required
def camera_config():
    """
    运行中切换开关，不用重启摄像头。
    detect=识别 / snapshot=命中存图并写记录 / record=命中另存短视频，三者互相独立。
    """
    body = request.get_json(silent=True) or {}
    kwargs = {}

    if "detect" in body:
        kwargs["detect"] = _as_bool(body.get("detect"))
    if "snapshot" in body:
        kwargs["snapshot"] = _as_bool(body.get("snapshot"))
    if "record" in body:
        kwargs["record"] = _as_bool(body.get("record"))
    if "min_area" in body:
        try:
            kwargs["min_area"] = int(body.get("min_area"))
        except (TypeError, ValueError):
            return jsonify(code=400, msg="min_area 必须是数字"), 400
    if "cooldown" in body:
        try:
            kwargs["cooldown"] = float(body.get("cooldown"))
        except (TypeError, ValueError):
            return jsonify(code=400, msg="cooldown 必须是数字"), 400
    if "min_confidence" in body:
        try:
            kwargs["min_confidence"] = float(body.get("min_confidence"))
        except (TypeError, ValueError):
            return jsonify(code=400, msg="min_confidence 必须是数字"), 400

    sid = current_stream_id()
    if not sid:
        return jsonify(code=400, msg="请先选择要操作的数据流"), 400
    service = get_camera_service(sid)
    if not service.status().get("running"):
        # 采集跑在别的 worker 上时，开关状态存在那个进程的内存里，这边改不了
        if stream_status(sid).get("remote"):
            return (
                jsonify(code=409, msg="采集运行在其它服务实例中，请停止后重新启动再调整参数"),
                409,
            )
    return jsonify(code=0, msg="ok", data=service.update_switches(**kwargs))


# ---------------------------------------------------------------- 录像文件
def _size_text(size):
    if size >= 1024 * 1024:
        return f"{size / 1024 / 1024:.1f} MB"
    if size >= 1024:
        return f"{size / 1024:.0f} KB"
    return f"{size} B"


@device_bp.get("/videos")
@login_required
def list_videos():
    """列出 uploads/videos 下的录像文件，按时间倒序。"""
    items = []
    if os.path.isdir(VIDEO_DIR):
        for name in os.listdir(VIDEO_DIR):
            if not name.lower().endswith(VIDEO_EXTS):
                continue
            abs_path = os.path.join(VIDEO_DIR, name)
            if not os.path.isfile(abs_path):
                continue
            try:
                st = os.stat(abs_path)
            except OSError:
                continue
            items.append({
                "name": name,
                "size": st.st_size,
                "size_text": _size_text(st.st_size),
                "mtime": int(st.st_mtime),
                "create_time": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(st.st_mtime)),
                # 前端直接拼 API_BASE 用，路径固定在这一个位置
                "url": f"/uploads/videos/{name}",
            })

    items.sort(key=lambda x: x["mtime"], reverse=True)
    return jsonify(code=0, msg="ok", data={"items": items, "total": len(items)})


@device_bp.delete("/videos/<name>")
@admin_required
def delete_video(name):
    """
    删除一段录像。
    只接受纯文件名（不含目录、不含 ..），并用 realpath 复核落点，
    防止有人构造 ../../ 去删别处的文件。
    """
    if name != os.path.basename(name) or ".." in name:
        return jsonify(code=400, msg="文件名不合法"), 400
    if not name.lower().endswith(VIDEO_EXTS):
        return jsonify(code=400, msg="只允许删除视频文件"), 400

    abs_path = os.path.realpath(os.path.join(VIDEO_DIR, name))
    video_root = os.path.realpath(VIDEO_DIR)
    if not abs_path.startswith(video_root + os.sep):
        return jsonify(code=400, msg="文件名不合法"), 400
    if not os.path.isfile(abs_path):
        return jsonify(code=404, msg="文件不存在"), 404

    try:
        os.remove(abs_path)
    except OSError as e:
        return jsonify(code=500, msg=f"删除失败：{e}"), 500

    write_operation_log("删除录像", target=name, detail="uploads/videos")
    db.session.commit()
    return jsonify(code=0, msg="已删除")
