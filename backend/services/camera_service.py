# -*- coding: utf-8 -*-
"""
摄像头采集服务（后端直连摄像头）

为什么要有它：
    原来前端看到的「实时画面」是设备端（OpenMV 板或 pc_camera_device.py）
    先抓帧、写成 latest.jpg、再由 MJPEG 接口读文件喂给浏览器——
    也就是说每一帧都在写盘，而且想看看画面就必须另开一个程序。
    现在改成由后端自己开摄像头：

        摄像头 → 后台线程抓帧 → 内存里的一张 JPEG（不落盘）
                              → /api/device/live 直接把内存那张推给浏览器

    只有「检测到果实」时才会真的写文件（截图存档），
    录像则是一个完全独立的开关，与截图互不影响。

三个开关是分开的（这就是「把是否录像单独取出来」的落地）：
    detect   —— 跑不跑识别。关掉就只是纯看画面，不产生任何记录。
    snapshot —— 命中时要不要存一张证据图并写一条分拣记录。
    record   —— 命中时要不要另存一段短视频（命中前缓冲 + 之后 2 秒）。

资源上的注意：
    摄像头同一时间只能被一个程序打开。服务启动后 pc_camera_device.py
    就打不开了，前端会明确提示「采集服务正在占用摄像头」。
"""

import collections
import json
import os
import socket
import threading
import time

from utils import kv
from datetime import datetime

import cv2
import numpy as np

from config import Config
from extensions import db
from models import SortRecord
from services.arm_controller import ArmController

# HSV 预设与 pc_camera_device.py 保持一致（演示用经验值，实拍要按光照调）
FRUITS = {
    "apple": [((0, 80, 60), (10, 255, 255)), ((160, 80, 60), (179, 255, 255))],
    "lemon": [((20, 100, 80), (35, 255, 255))],
    "mango": [((15, 90, 80), (30, 255, 255))],
    "peach": [((10, 80, 60), (20, 255, 255))],
    "pear": [((35, 40, 80), (85, 255, 255))],
}

VIDEO_DIR_NAME = "videos"

_VIDEO_SUPPORT = {"checked": False, "ok": False}

# 机械臂控制器全局单例：采集线程命中果实后，按结果下发动作组指令
_arm = None


def _get_arm():
    """懒加载机械臂控制器；串口未配置时自动进入演练模式，不影响识别。"""
    global _arm
    if _arm is None:
        _arm = ArmController(
            port=Config.ARM_PORT,
            baud=Config.ARM_BAUD,
            cooldown_ms=Config.ARM_COOLDOWN_MS,
            dry_run=Config.ARM_DRY_RUN,
        )
        _arm.open()
    return _arm


def _match_template(fruit_type, result, stream_id=None):
    """
    按触发条件匹配已上传的动作模板。优先级：品种 > 合格/不合格 > 通用(空)。
    只在归属数据流范围内匹配模板，不跨流套用别的流的动作组。
    返回模板步骤列表（[{cmd, delay}]），没匹配到返回 None。
    """
    import json
    from models import ArmTemplate

    query = ArmTemplate.query
    if stream_id:
        query = query.filter_by(stream_id=stream_id)
    else:
        # 归属流未知时不允许捞到任何模板，避免串流动作
        query = query.filter(False)
    candidates = query.all()
    # 第一轮：品种精确匹配；第二轮：good/bad 匹配；第三轮：通用模板
    for key in (fruit_type, result, ""):
        if not key:
            continue
        for tpl in candidates:
            if (tpl.trigger or "").lower() == key.lower():
                try:
                    return json.loads(tpl.steps or "[]")
                except Exception:
                    return None
    return None


def _trigger_arm(fruit_type, result, stream_id=None):
    """
    统一触发入口：先套匹配到的动作模板步骤，没有模板再走默认动作组。
    采集线程和设备上报接口都调这里，保证两边行为一致。
    stream_id 用于限定模板匹配范围，避免跨流套用动作组。
    """
    arm = _get_arm()
    steps = _match_template(fruit_type, result, stream_id)
    if steps:
        arm.run_steps(steps)
        return
    arm.trigger(fruit_type, result)


def detect_fruit(frame, min_area):
    """在画面里找面积最大的色块，返回 (品种, 面积, 置信度, 外框) 或 None。"""
    hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
    best = None

    for fruit, segments in FRUITS.items():
        mask = None
        for lo, hi in segments:
            m = cv2.inRange(hsv, np.array(lo, dtype=np.uint8), np.array(hi, dtype=np.uint8))
            mask = m if mask is None else cv2.bitwise_or(mask, m)

        # 开运算去噪点、闭运算补空洞——和 OpenMV 里 morphology 的思路一致
        mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
        mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((7, 7), np.uint8))

        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        for c in contours:
            area = cv2.contourArea(c)
            if area < min_area:
                continue
            if best is not None and area <= best[1]:
                continue
            x, y, w, h = cv2.boundingRect(c)
            # 置信度用「外接框填充率」近似：圆润的果实填充率高，散落的低
            fill = area / float(w * h) if w * h else 0.0
            best = (fruit, int(area), round(min(0.99, max(0.05, fill)), 3), (x, y, w, h))
    return best


def annotate(frame, det):
    """画标记框，存下来的证据图就是这张。返回新图，不改原帧。"""
    out = frame.copy()
    if not det:
        cv2.putText(out, "no fruit", (10, 24), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 0, 255), 2)
        return out

    fruit, area, conf, (x, y, w, h) = det
    color = (0, 200, 0) if conf >= 0.6 else (0, 165, 255)
    cv2.rectangle(out, (x, y), (x + w, y + h), color, 2)
    cv2.putText(out, "%s %.2f A%d" % (fruit, conf, area), (x, max(18, y - 8)),
                cv2.FONT_HERSHEY_SIMPLEX, 0.6, color, 2)
    return out


def video_supported():
    """试探当前 opencv 构建能不能写 mp4，不能就让前端把录像开关灰掉。一次测完就缓存。"""
    if _VIDEO_SUPPORT["checked"]:
        return _VIDEO_SUPPORT["ok"]
    _VIDEO_SUPPORT["checked"] = True
    tmp = os.path.join(Config.UPLOAD_FOLDER, "_video_probe.mp4")
    try:
        os.makedirs(Config.UPLOAD_FOLDER, exist_ok=True)
        w = cv2.VideoWriter(tmp, cv2.VideoWriter_fourcc(*"mp4v"), 8, (320, 240))
        _VIDEO_SUPPORT["ok"] = bool(w.isOpened())
        w.release()
    except Exception:
        _VIDEO_SUPPORT["ok"] = False
    finally:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass
    return _VIDEO_SUPPORT["ok"]


def open_capture(source):
    """
    打开一路视频源，返回 (cap, 实际使用的描述) 或 (None, 错误说明)。

    为什么要这一层：
        OpenCV 的 VideoCapture 只认「摄像头编号」或「文件/流地址」，
        不认 Windows 的设备名。而「我的设备」里摄像头存的恰恰是设备名
        （比如 USB2.0 HD UVC WebCam），直接丢给 VideoCapture 一定打不开。
    """
    src = str(source or "").strip()

    # 1) 纯数字：按编号打开
    if src.isdigit():
        cap = cv2.VideoCapture(int(src), cv2.CAP_DSHOW)
        if cap.isOpened():
            return cap, "摄像头 #%s" % src
        cap.release()
        return None, "打不开摄像头 #%s：可能被其他程序占用或没有接好" % src

    # 2) 网络流地址：原样打开（手机 MJPEG 之类）
    if src.startswith("http://") or src.startswith("https://"):
        cap = cv2.VideoCapture(src)
        if cap.isOpened():
            return cap, src
        cap.release()
        return None, "打不开网络流 %s：检查地址与手机是否在同一 WiFi" % src

    # 3) Windows 设备名：OpenCV 认不了，按 0~4 依次试，取第一个能出帧的
    for idx in range(5):
        cap = cv2.VideoCapture(idx, cv2.CAP_DSHOW)
        if not cap.isOpened():
            cap.release()
            continue
        ok, frame = cap.read()
        if ok and frame is not None:
            return cap, "摄像头 #%d（按设备名「%s」自动匹配）" % (idx, src)
        cap.release()

    return None, (
        "按设备名「%s」没找到可用摄像头：确认它没被别的程序占用，"
        "或到「设备连接」页把摄像头改成编号 0/1" % src
    )


class CameraService:
    """单例采集服务：全局只有一个线程，随进程生命周期。"""

    def __init__(self):
        self._lock = threading.RLock()
        self._thread = None
        self._stop = threading.Event()
        self._app = None
        self._stream_id = None
        self._latest_jpeg = b""
        self._latest_ts = 0.0
        self._status = {
            "running": False,
            "source": "",
            "error": "",
            "fps": 8,
            "frames": 0,
            "width": 0,
            "height": 0,
            "started_at": "",
            "stream_id": None,
            "detect": True,
            "snapshot": True,
            "record": False,
            "hits": 0,
            "snapshots": 0,
            "videos": 0,
            "last_hit": None,
            "last_snapshot": "",
            "last_video": "",
            "min_area": 300,
            "cooldown": 3.0,
            "min_confidence": 0.65,
            "video_supported": False,
        }

    # ---------------- 对外接口 ----------------

    def status(self):
        with self._lock:
            data = dict(self._status)
            data["has_frame"] = bool(self._latest_jpeg)
            data["frame_at"] = round(self._latest_ts, 3)
            return data

    def latest_jpeg(self):
        with self._lock:
            return self._latest_jpeg, self._latest_ts

    def start(self, app, source="0", fps=8, detect=True, snapshot=True, record=False,
              min_area=300, cooldown=3.0, min_confidence=0.65, width=640, stream_id=None):
        """启动采集。已在运行则先停再起。返回 (成功?, 说明)。

        stream_id：启动采集的登录用户所属数据流；命中记录与动作模板都归属该流。
        """
        with self._lock:
            if self._status["running"]:
                self._do_stop()

        self._app = app
        self._stream_id = stream_id
        self._stop.clear()
        self._latest_jpeg = b""
        self._latest_ts = 0.0

        with self._lock:
            self._status.update({
                "running": False,
                "source": source,
                "error": "",
                "fps": max(1, min(30, int(fps))),
                "frames": 0,
                "width": 0,
                "height": 0,
                "started_at": "",
                "stream_id": stream_id,
                "detect": bool(detect),
                "snapshot": bool(snapshot),
                "record": bool(record),
                "hits": 0,
                "snapshots": 0,
                "videos": 0,
                "last_hit": None,
                "last_snapshot": "",
                "last_video": "",
                "min_area": int(min_area),
                "cooldown": float(cooldown),
                "min_confidence": float(min_confidence),
                "video_supported": video_supported(),
            })

        self._thread = threading.Thread(
            target=self._loop, args=(source, width), name="camera-service", daemon=True
        )
        self._thread.start()

        # 等线程把摄像头打开，最多等 2 秒，接口才能当场告诉用户成功还是失败
        deadline = time.time() + 2.0
        while time.time() < deadline:
            with self._lock:
                if self._status["running"] or self._status["error"]:
                    break
            time.sleep(0.1)

        with self._lock:
            if self._status["running"]:
                return True, "采集已启动"
            return False, self._status["error"] or "启动超时：摄像头没有响应"

    def stop(self):
        with self._lock:
            self._do_stop()
        return True, "采集已停止"

    def update_switches(self, detect=None, snapshot=None, record=None, min_area=None,
                        cooldown=None, min_confidence=None):
        """运行中切换开关，不用重启摄像头。"""
        with self._lock:
            if detect is not None:
                self._status["detect"] = bool(detect)
            if snapshot is not None:
                self._status["snapshot"] = bool(snapshot)
            if record is not None:
                self._status["record"] = bool(record)
            if min_area is not None:
                self._status["min_area"] = max(1, int(min_area))
            if cooldown is not None:
                self._status["cooldown"] = max(0.5, float(cooldown))
            if min_confidence is not None:
                self._status["min_confidence"] = max(0.0, min(0.99, float(min_confidence)))
            return dict(self._status)

    # ---------------- 内部实现 ----------------

    def _do_stop(self):
        self._stop.set()
        t = self._thread
        if t is not None and t.is_alive() and t is not threading.current_thread():
            t.join(timeout=3)
        self._thread = None
        with self._lock:
            self._status["running"] = False
            self._latest_jpeg = b""

    def _loop(self, source, width):
        cap, desc = open_capture(source)
        if cap is None:
            with self._lock:
                self._status["error"] = desc
            return

        ok, first = cap.read()
        if not ok or first is None:
            cap.release()
            with self._lock:
                self._status["error"] = "%s 打开了但拿不到画面" % desc
            return

        with self._lock:
            self._status["running"] = True
            self._status["source"] = desc
            self._status["started_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            self._status["width"] = int(first.shape[1])
            self._status["height"] = int(first.shape[0])

        # 帧缓冲：录像时用来回溯命中前那几秒
        buffer = collections.deque(maxlen=24)
        video_job = None
        last_hit_ts = 0.0
        fail_count = 0

        try:
            while not self._stop.is_set():
                ok, frame = cap.read()
                if not ok or frame is None:
                    fail_count += 1
                    if fail_count > 30:
                        with self._lock:
                            self._status["error"] = "连续读帧失败，摄像头可能被拔掉或断开了"
                        break
                    time.sleep(0.1)
                    continue
                fail_count = 0

                # 统一缩到固定宽度，保证缓冲和录像是同一尺寸
                if width and frame.shape[1] > width:
                    ratio = width / float(frame.shape[1])
                    frame = cv2.resize(frame, (width, int(frame.shape[0] * ratio)))

                with self._lock:
                    fps = self._status["fps"]
                    detect_on = self._status["detect"]
                    snapshot_on = self._status["snapshot"]
                    record_on = self._status["record"]
                    min_area = self._status["min_area"]
                    cooldown = self._status["cooldown"]
                    min_conf = self._status["min_confidence"]

                # 1) 内存里的最新帧——前端 MJPEG 直接读它，不写盘
                ok_jpg, buf = cv2.imencode(".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), 80])
                if ok_jpg:
                    with self._lock:
                        self._latest_jpeg = buf.tobytes()
                        self._latest_ts = time.time()
                        self._status["frames"] += 1
                        self._status["width"] = int(frame.shape[1])
                        self._status["height"] = int(frame.shape[0])

                # 2) 录像缓冲只在真的要录的时候才占内存
                if record_on:
                    buffer.append(frame)
                elif buffer:
                    buffer.clear()

                # 3) 识别 + 命中处理
                if detect_on:
                    det = detect_fruit(frame, min_area)
                    now = time.time()
                    # 置信度太低的不算命中：室内画面里人脸、木纹、暖色墙面
                    # 很容易被判成 apple/peach，不设门槛就会把库里灌满垃圾记录
                    if det and det[2] >= min_conf and (now - last_hit_ts) >= cooldown:
                        last_hit_ts = now
                        job = self._on_hit(frame, det, snapshot_on, record_on, buffer,
                                           video_job is not None)
                        if job is not None and video_job is None:
                            video_job = job

                # 4) 正在录的那一段，继续把后续帧写进去
                if video_job is not None:
                    video_job["writer"].write(frame)
                    video_job["left"] -= 1
                    if video_job["left"] <= 0:
                        video_job["writer"].release()
                        with self._lock:
                            self._status["videos"] += 1
                            self._status["last_video"] = video_job["rel_path"]
                        video_job = None

                time.sleep(max(0.0, 1.0 / max(1, fps)))
        finally:
            try:
                cap.release()
            except Exception:
                pass
            if video_job is not None:
                try:
                    video_job["writer"].release()
                except Exception:
                    pass
            with self._lock:
                self._status["running"] = False

    def _on_hit(self, frame, det, do_snapshot, do_record, buffer, video_busy=False):
        """
        检测到果实：按开关决定存图 / 写记录 / 录像。
        返回录像任务（交给主循环继续写帧），没录像时返回 None。
        """
        fruit, area, conf = det[0], det[1], det[2]
        with self._lock:
            self._status["hits"] += 1
            self._status["last_hit"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        if do_snapshot:
            try:
                _, img_rel = self._save_snapshot(frame, det)
                with self._lock:
                    self._status["snapshots"] += 1
                    self._status["last_snapshot"] = img_rel
                self._write_record(fruit, area, conf, img_rel)
            except Exception as e:
                with self._lock:
                    self._status["error"] = "截图失败：%s" % str(e)[:100]

        # 上一段还没录完就不叠着开，避免两个 VideoWriter 抢同一个文件
        if do_record and not video_busy:
            return self._start_video(frame, det, buffer)
        return None

    def _save_snapshot(self, frame, det):
        """命中才写盘：一张标注过的证据图。"""
        folder = os.path.join(Config.UPLOAD_FOLDER, "records")
        os.makedirs(folder, exist_ok=True)
        name = datetime.now().strftime("%Y%m%d%H%M%S%f")[:18] + "_cam.jpg"
        abs_path = os.path.join(folder, name)
        cv2.imwrite(abs_path, annotate(frame, det), [int(cv2.IMWRITE_JPEG_QUALITY), 90])
        return abs_path, "records/" + name

    def _write_record(self, fruit, area, conf, img_rel):
        """写一条分拣记录并推给看板。后台线程要自己带 app 上下文。

        记录归属启动采集时登记的数据流；归属流未知时不写库、不推看板，
        不产生无主匿名记录。
        """
        try:
            with self._app.app_context():
                stream_id = self._stream_id
                if not stream_id:
                    with self._lock:
                        self._status["error"] = "采集未绑定数据流，本次命中未写库"
                    return

                rec = SortRecord(
                    fruit_type=fruit,
                    result="good" if conf >= 0.6 else "bad",
                    confidence=float(conf),
                    area=int(area),
                    img_path=img_rel,
                    stream_id=stream_id,
                )
                db.session.add(rec)
                db.session.commit()

                payload = rec.to_dict()
                payload["img_url"] = "/uploads/" + img_rel
                # 按流房间推送，不跨流广播
                from utils.realtime import broadcast_record

                broadcast_record(payload, rec.stream_id)

                # 识别结果已定：优先套本流动作模板，否则走默认动作组，串口下发
                _trigger_arm(fruit, rec.result, rec.stream_id)
        except Exception as e:
            with self._lock:
                self._status["error"] = "写记录失败：%s" % str(e)[:100]

    def _start_video(self, frame, det, buffer):
        """开始录一段：命中前缓冲的帧 + 之后 2 秒。返回任务字典给主循环续写。"""
        try:
            folder = os.path.join(Config.UPLOAD_FOLDER, VIDEO_DIR_NAME)
            os.makedirs(folder, exist_ok=True)
            name = datetime.now().strftime("%Y%m%d%H%M%S") + "_cam.mp4"
            abs_path = os.path.join(folder, name)

            h, w = frame.shape[0], frame.shape[1]
            with self._lock:
                fps = max(1, int(self._status["fps"]))
            writer = cv2.VideoWriter(abs_path, cv2.VideoWriter_fourcc(*"mp4v"), fps, (w, h))
            if not writer.isOpened():
                writer.release()
                with self._lock:
                    self._status["error"] = "当前 opencv 写不了 mp4，录像功能不可用"
                    self._status["video_supported"] = False
                return None

            # 先把命中前缓冲的帧补进去，画面才不会从果实正中间才开始
            for f in buffer:
                writer.write(f)

            return {
                "writer": writer,
                "left": fps * 2,  # 命中后再录 2 秒
                "rel_path": "videos/" + name,
            }
        except Exception as e:
            with self._lock:
                self._status["error"] = "录像失败：%s" % str(e)[:100]
            return None


camera_service = CameraService()

# 按数据流各开一个实例：总管理员切到哪个流，看到的就是哪个流的采集状态。
# 原来全局只有一个实例，A 流启动采集后 B 流再点启动会直接把它顶掉，
# 两边的画面和命中记录就串在一起了。
_services = {}


def get_camera_service(stream_id=None):
    """
    取某个数据流的采集实例。

    stream_id 为空（总管理员未选流）时返回全局默认实例，接口层会再拒绝
    「没选流就启动采集」的请求，避免记录落进无主的流。
    """
    if stream_id in (None, "", 0):
        return camera_service
    key = int(stream_id)
    service = _services.get(key)
    if service is None:
        service = CameraService()
        _services[key] = service
    return service


# ---------------------------------------------------------------- 跨 worker 归属（M2）
#
# 采集是「独占硬件」的操作：一个摄像头同一时刻只能被一个进程打开。
# 多 worker 之后每个 worker 都有各自的 CameraService 实例，如果不加归属锁，
# A worker 和 B worker 可能同时去开同一个摄像头，后开的必然失败，
# 前端表现为「点了启动，状态闪一下又变回未运行」。
#
# 规则：
#   启动前 SET NX 抢锁（带 TTL，靠后台线程续期）；
#   抢不到就说明别的实例在采，直接告诉前端「已在采集中」；
#   停止时如果自己不是 owner，写一个 stop 标记，由 owner 的续期线程发现后自停。

_SYNC_INTERVAL = 15   # 续期/状态同步间隔（秒）
_LOCK_TTL = 60        # 锁 TTL：实例崩溃后最多 60 秒自动释放


def _worker_id():
    """进程唯一标识，用于判断锁是不是自己的。"""
    return "%s:%s" % (socket.gethostname(), os.getpid())


def _lock_key(stream_id):
    return kv.key("cam", stream_id, "lock")


def _state_key(stream_id):
    return kv.key("cam", stream_id, "state")


def _stop_key(stream_id):
    return kv.key("cam", stream_id, "stop")


def claim_stream_lock(stream_id):
    """
    启动采集前抢占归属权。返回 True 表示可以启动。

    没有 Redis 时永远返回 True，保持单进程原有行为。
    """
    client = kv.get_client()
    if client is None:
        return True
    try:
        key = _lock_key(stream_id)
        if client.set(key, _worker_id(), nx=True, ex=_LOCK_TTL):
            return True
        # 锁是自己的但过期了（比如上一轮续期失败），重新续上继续用
        if client.get(key) == _worker_id():
            client.expire(key, _LOCK_TTL)
            return True
        return False
    except Exception as exc:
        kv.mark_failed(exc)
        return True


def release_stream_lock(stream_id):
    """停止采集后释放锁与状态快照。只删自己的锁，避免误删别人的。"""
    client = kv.get_client()
    if client is None:
        return
    try:
        key = _lock_key(stream_id)
        if client.get(key) == _worker_id():
            client.delete(key)
        client.delete(_state_key(stream_id))
    except Exception as exc:
        kv.mark_failed(exc)


def _write_state(stream_id, status):
    """把本地状态快照写到 Redis，供别的 worker 的 status 请求读到。"""
    client = kv.get_client()
    if client is None:
        return
    try:
        client.set(
            _state_key(stream_id),
            json.dumps(status, ensure_ascii=False, default=str),
            ex=_LOCK_TTL * 4,
        )
    except Exception as exc:
        kv.mark_failed(exc)


def _read_state(stream_id):
    client = kv.get_client()
    if client is None:
        return None
    try:
        raw = client.get(_state_key(stream_id))
        return json.loads(raw) if raw else None
    except Exception:
        return None


def request_remote_stop(stream_id):
    """给持有采集权的实例发停止请求。返回 True 表示信号已写入。"""
    client = kv.get_client()
    if client is None:
        return False
    try:
        client.set(_stop_key(stream_id), _worker_id(), ex=_LOCK_TTL)
        return True
    except Exception as exc:
        kv.mark_failed(exc)
        return False


def start_lock_sync(service, stream_id):
    """
    启动后台同步线程：锁续期 + 状态快照 + 检查远程停止请求。

    线程在采集停止（或发现停止请求）后自行退出，不会泄漏。
    """
    client = kv.get_client()
    if client is None:
        return None

    def _loop():
        while True:
            time.sleep(_SYNC_INTERVAL)
            try:
                status = service.status()
                if not status.get("running"):
                    break
                if client.get(_stop_key(stream_id)):
                    client.delete(_stop_key(stream_id))
                    service.stop()
                    break
                if client.get(_lock_key(stream_id)) == _worker_id():
                    client.expire(_lock_key(stream_id), _LOCK_TTL)
                    _write_state(stream_id, status)
            except Exception as exc:
                kv.mark_failed(exc)
                break
        release_stream_lock(stream_id)

    thread = threading.Thread(
        target=_loop, name="camera-lock-sync-%s" % stream_id, daemon=True
    )
    thread.start()
    return thread


def stream_status(stream_id):
    """
    按当前接入流给出采集状态。

    本地实例在采集就直接返回本地的；否则读别的 worker 写的快照——
    否则多 worker 下「每次刷新状态都可能落到不同的 worker」，
    前端会看到状态在自己闪。
    """
    local = get_camera_service(stream_id).status()
    if local.get("running"):
        return local
    remote = _read_state(stream_id)
    if remote and remote.get("running"):
        remote["remote"] = True
        return remote
    return local

