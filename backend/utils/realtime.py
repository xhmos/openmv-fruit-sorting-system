# -*- coding: utf-8 -*-
"""
实时推送（SocketIO）按数据流隔离。

连接建立时，按登录用户所属数据流加入对应房间：
    · 总管理员加入 super 房间，可收到全部数据流的新记录；
    · 一级 / 二级操作员加入自己所属流的房间，只能收到本流新记录；
    · 未加入任何流房间的连接，不会收到按房间推送的业务事件。

注意：物理摄像头实时画面（live_frame）原先走全局广播，M3 之后同样收窄为
「本流房间 + 总管理员房间」，靠 message_queue 转发到其它 worker 上的连接。
"""

from extensions import socketio

# 总管理员专用房间：跨全部数据流
SUPER_ROOM = "super"


def _stream_room(stream_id):
    """某个数据流对应的房间名。"""
    return f"stream_{stream_id}"


def rooms_for_user(user):
    """返回该登录用户应加入的房间名列表（在 connect 处理器内配合 join_room 使用）。"""
    from models import SUPER_ADMIN

    if user is None:
        return []
    if user.role == SUPER_ADMIN:
        return [SUPER_ROOM]
    if user.stream_id:
        return [_stream_room(user.stream_id)]
    return []


def broadcast_record(payload, stream_id):
    """
    推送一条新分拣记录：只发给同流房间 + 总管理员房间。

    stream_id 为空（历史兜底）时只推总管理员，避免向所有连接广播。
    """
    if stream_id:
        socketio.emit("new_record", payload, room=_stream_room(stream_id))
    socketio.emit("new_record", payload, room=SUPER_ROOM)


def _subscribers(room):
    """
    房间里当前有多少个连接（M7）。

    flask-socketio 的 manager.rooms 结构是 {namespace: {room: [sid, ...]}}。
    取不到（版本差异、测试环境没起 socket 服务）时按 1 处理 ——
    宁可多发一帧，也不能让看板因为这一层优化黑屏。
    """
    try:
        rooms = socketio.server.manager.rooms or {}
        conns = rooms.get("/", {}).get(room)
        if conns is None:
            conns = rooms.get(None, {}).get(room)
        return len(conns or ())
    except Exception:
        return 1


def broadcast_frame(payload, stream_id):
    """
    推送一帧实时画面：只发给本流房间 + 总管理员房间。

    原来这里是全局广播，一个连接都不落。单机演示时看不出来，
    但每来一帧就发给所有人，上千个看板同时开着时会直接把上行带宽吃满。
    前端仍保留「只对当前接入流反应」的过滤，作为兜底。

    M7 再补一条：**房间空着就不发**。没人看的流每帧都在往 Redis 的
    message_queue 里 publish 一次，4 个 worker 下这是纯浪费；帧上传的吞吐
    主要就卡在这几次 publish 上。返回实际发出的消息数，方便压测时核对。
    """
    sent = 0
    if stream_id:
        room = _stream_room(stream_id)
        if _subscribers(room):
            socketio.emit("live_frame", payload, room=room)
            sent += 1
    if _subscribers(SUPER_ROOM):
        socketio.emit("live_frame", payload, room=SUPER_ROOM)
        sent += 1
    return sent
