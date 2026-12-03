# -*- coding: utf-8 -*-
"""
实时推送（SocketIO）按数据流隔离。

连接建立时，按登录用户所属数据流加入对应房间：
    · 总管理员加入 super 房间，可收到全部数据流的新记录；
    · 一级 / 二级操作员加入自己所属流的房间，只能收到本流新记录；
    · 未加入任何流房间的连接，不会收到按房间推送的业务事件。

注意：物理摄像头实时画面（live_frame / MJPEG 流）是全局硬件通道，
本轮不按流隔离，仍走全局广播；这里只隔离「分拣记录」这类业务事件。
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
