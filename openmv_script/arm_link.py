# -*- coding: utf-8 -*-
"""
================================================================================
机械臂 / 主控 串口通信模块（OpenMV 板端，MicroPython）
================================================================================
配套资料：
    《六自由度机械臂使用指南》课件五种模式、《实验六 智能机械臂温控分拣综合实训报告》
    4.9 节视觉识别与串口通信协议、《机械臂命令格式.txt》命令样例。

本模块封装两套可独立开关的下行通道：
    1. BINARY 二进制定长帧（对应报告 4.9 节 / 表6，发给 STM32 主控）
       帧结构：帧头 0xAA 0x55 + 命令字(1B) + 数据长度(1B) + 数据区(0~16B)
               + CRC8(1B，多项式 0x07，初值 0x00) + 帧尾 0x0D 0x0A
       命令字：0x01 颜色 / 0x02 二维码 / 0x03 数字 / 0x04 坐标 /
               0x10 模式 / 0x20 心跳 / 0x7F 错误
       数据区小端序，坐标为 int16（单位 mm）。

    2. TEXT CLASS 回放指令（对应命令格式文件 模式5，发给机械臂脚本回放口）
       触发指令：CLASS01 ~ CLASS04，机械臂收到后从 Flash 读取预存动作逐帧执行。
       类别 -> 脚本映射见 CLASS_MAP：
           CLASS01 东向抓取（动作帧 000-003）
           CLASS02 西向抓取（动作帧 004-007）

接线提示：
    OpenMV 的 TX/RX 与主控/机械臂串口交叉相连，两端必须共地；
    波特率默认 115200 8N1（报告里 OpenMV 到主控的 USART2 即为此配置）。

注意：
    - 本模块只负责「组帧 + 发送 + 节流」，识别判定仍在 main.py 里完成；
    - 板上没有 UART 时（如 IDE 仿真）所有发送都会被静默跳过，不影响识别与上报；
    - 同一颗果实重复触发机械臂有冷却时间，避免夹爪来回抖动、重复抓取。
================================================================================
"""

import time

try:
    from machine import UART
except ImportError:  # PC 仿真 / 无 machine 模块时兜底
    UART = None


# ----------------------------------------------------------------------------
# 计时兼容：板子上用 MicroPython 的 ticks_ms/ticks_diff，PC 仿真回退到 time.time
# ----------------------------------------------------------------------------
def _ticks_ms():
    if hasattr(time, "ticks_ms"):
        return time.ticks_ms()
    return int(time.time() * 1000)


def _ticks_diff(start, end):
    if hasattr(time, "ticks_diff"):
        return time.ticks_diff(end, start)
    return end - start


# ----------------------------------------------------------------------------
# 一、协议常量（与报告表6、命令格式文件保持一致，不要随意改动取值）
# ----------------------------------------------------------------------------
FRAME_HEAD = (0xAA, 0x55)          # 帧头两字节
FRAME_TAIL = (0x0D, 0x0A)          # 帧尾两字节

# 命令字（表6）
CMD_COLOR = 0x01                   # 颜色识别结果
CMD_QR = 0x02                      # 二维码结果
CMD_NUMBER = 0x03                   # 数字识别结果
CMD_COORD = 0x04                   # 坐标
CMD_MODE = 0x10                     # 模式切换
CMD_HEARTBEAT = 0x20                # 心跳
CMD_ERROR = 0x7F                    # 错误上报

# 类别编号（数据区颜色结果用，和训练集顺序对应：apple / banana / orange）
COLOR_CODE = {
    "apple": 1,
    "banana": 2,
    "orange": 3,
    "red": 1,
    "blue": 2,
    "green": 3,
}

# 判定结果编号：1 = 合格 good，2 = 不合格 bad
RESULT_CODE = {"good": 1, "bad": 2}

# ----------------------------------------------------------------------------
# 二、类别 -> 机械臂脚本（模式5 CLASS 回放）
#    命令格式文件：<K001:000-003> -> CLASS01 东向抓取
#                 <K002:004-007> -> CLASS02 西向抓取
#    键用板端识别出的 fruit_type，值为要下发的 CLASS 文本。
#    想把某个品种送到另一侧，只改这里的映射即可，不用动发送逻辑。
# ----------------------------------------------------------------------------
CLASS_MAP = {
    "apple": "CLASS01",             # 苹果 -> 东向抓取
    "orange": "CLASS01",           # 橙子 -> 东向抓取
    "banana": "CLASS02",           # 香蕉 -> 西向抓取
    "good": "CLASS01",              # 兜底：合格走东向
    "bad": "CLASS02",              # 兜底：不合格走西向（次品槽）
}

# 最大支持脚本数（课件约定最多 4 套：CLASS01 ~ CLASS04）
CLASS_LIMIT = 4


# ----------------------------------------------------------------------------
# 三、CRC8（多项式 0x07，初值 0x00，与报告 4.9 节一致）
# ----------------------------------------------------------------------------
def crc8(data, poly=0x07, init=0x00):
    """计算一段字节的 CRC8，返回 0~255 的整数。"""
    crc = init
    for byte in data:
        crc ^= byte
        for _ in range(8):
            if crc & 0x80:
                crc = ((crc << 1) ^ poly) & 0xFF
            else:
                crc = (crc << 1) & 0xFF
    return crc


# ----------------------------------------------------------------------------
# 四、二进制帧组帧
# ----------------------------------------------------------------------------
def _pack_uint16_le(value):
    """把非负整数压成小端两字节 int16 的无符号段（坐标用）。"""
    value = max(0, min(65535, int(value)))
    return bytes((value & 0xFF, (value >> 8) & 0xFF))


def build_frame(cmd, payload=b""):
    """
    按表6 组一帧二进制数据，返回 bytes。
    帧 = 帧头(2) + 命令字(1) + 长度(1) + 数据区(n) + CRC8(1) + 帧尾(2)
    CRC8 覆盖：命令字 + 长度 + 数据区（不含帧头帧尾）。
    """
    payload = bytes(payload)
    if len(payload) > 16:                       # 数据区上限 16B，超了截断保护
        payload = payload[:16]

    body = bytes((cmd, len(payload))) + payload
    checksum = crc8(body)
    frame = (
        bytes(FRAME_HEAD)
        + body
        + bytes((checksum,))
        + bytes(FRAME_TAIL)
    )
    return frame


def build_color_frame(fruit_type, result, confidence=0.0, x=0, y=0):
    """
    颜色识别结果帧（命令字 0x01）。
    数据区（小端，共 8B）：
        类别码(1B) + 结果码(1B) + 置信度(1B, 0~100) + 保留(1B)
        + X(int16, 2B) + Y(int16, 2B)
    """
    color_code = COLOR_CODE.get(fruit_type, 0)
    result_code = RESULT_CODE.get(result, 0)
    conf_byte = max(0, min(100, int(round(confidence * 100))))
    payload = (
        bytes((color_code, result_code, conf_byte, 0x00))
        + _pack_uint16_le(x)
        + _pack_uint16_le(y)
    )
    return build_frame(CMD_COLOR, payload)


def build_coord_frame(x, y):
    """坐标帧（命令字 0x04），数据区 int16 X + int16 Y，共 4B。"""
    return build_frame(CMD_COORD, _pack_uint16_le(x) + _pack_uint16_le(y))


def build_heartbeat_frame():
    """心跳帧（命令字 0x20），无数据区，供主控判断板子在线。"""
    return build_frame(CMD_HEARTBEAT, b"")


def build_error_frame(code=0x01):
    """错误上报帧（命令字 0x7F），数据区 1B 错误码。"""
    return build_frame(CMD_ERROR, bytes((code & 0xFF,)))


def build_class_text(class_name):
    """
    模式5 文本回放指令：返回 'CLASS0x\\r\\n'。
    命令格式文件里 CLASS01~CLASS04 直接作为一行指令发给机械臂。
    """
    if class_name not in ("CLASS01", "CLASS02", "CLASS03", "CLASS04"):
        return None
    return class_name + "\r\n"


# ----------------------------------------------------------------------------
# 五、串口链路封装
# ----------------------------------------------------------------------------
class ArmLink(object):
    """
    管理一路到主控 / 机械臂的串口。

    参数：
        uart_id      OpenMV 串口号（H7 常用 UART3，接扩展板 TX/RX）
        baud         波特率，默认 115200 8N1
        use_binary   是否启用二进制定长帧通道（发给 STM32 主控）
        use_text     是否启用 CLASS 文本回放通道（发给机械臂脚本口）
        cooldown_ms  同一类动作的最小下发间隔，防止重复抓取抖动
    """

    def __init__(self, uart_id=3, baud=115200, use_binary=True, use_text=True,
                 cooldown_ms=3000):
        self.uart_id = uart_id
        self.baud = baud
        self.use_binary = use_binary
        self.use_text = use_text
        self.cooldown_ms = cooldown_ms

        self._uart = None
        self._ready = False
        self._last_action_ms = 0
        self._last_class = ""
        self._last_hb_ms = 0
        self.hb_interval_ms = 10000            # 心跳下发间隔

    # ---------------- 初始化 ----------------
    def init(self):
        """打开串口；板子上没有 machine.UART 或初始化失败时静默降级。"""
        if UART is None:
            self._ready = False
            return False
        try:
            self._uart = UART(self.uart_id, self.baud)
            self._ready = True
            return True
        except Exception as exc:
            print("[arm] 串口 UART%d 初始化失败：%s" % (self.uart_id, exc))
            self._ready = False
            return False

    def deinit(self):
        """释放串口资源（复位 / 切模式时调用）。"""
        try:
            if self._uart is not None and hasattr(self._uart, "deinit"):
                self._uart.deinit()
        except Exception:
            pass
        self._uart = None
        self._ready = False

    @property
    def ready(self):
        return self._ready and self._uart is not None

    # ---------------- 底层发送 ----------------
    def _write(self, data):
        """原始字节写入，失败不抛出，返回是否写成功。"""
        if not self.ready:
            return False
        try:
            if isinstance(data, str):
                data = data.encode("utf-8")
            self._uart.write(data)
            return True
        except Exception as exc:
            print("[arm] 串口发送失败：%s" % exc)
            return False

    # ---------------- 高层动作 ----------------
    def send_color_result(self, fruit_type, result, confidence=0.0, x=0, y=0):
        """把颜色识别结果通过二进制帧发给主控（0x01）。"""
        if not self.use_binary:
            return False
        frame = build_color_frame(fruit_type, result, confidence, x, y)
        return self._write(frame)

    def send_coord(self, x, y):
        """把目标中心坐标发给主控（0x04）。"""
        if not self.use_binary:
            return False
        return self._write(build_coord_frame(x, y))

    def send_heartbeat(self, force=False):
        """定时发心跳（0x20），force=True 时忽略间隔立即发。"""
        if not self.use_binary:
            return False
        now = _ticks_ms()
        if not force and _ticks_diff(self._last_hb_ms, now) < self.hb_interval_ms:
            return False
        self._last_hb_ms = now
        return self._write(build_heartbeat_frame())

    def send_error(self, code=0x01):
        """错误上报（0x7F），不受心跳/冷却节流限制。"""
        if not self.use_binary:
            return False
        return self._write(build_error_frame(code))

    def trigger_arm(self, fruit_type, result="good", confidence=0.0, x=0, y=0):
        """
        分拣触发入口：识别出一颗果实后调用。

        流程：
            1. 二进制结果帧 + 坐标帧发给主控（若启用）；
            2. 按 CLASS_MAP 选出脚本号，发 CLASS 文本回放指令（若启用）；
            3. 冷却时间内、或与上一次同类指令相同时，不重复下发机械臂。

        返回：实际下发的 CLASS 名（没有触发返回 ""）。
        """
        # 先把识别结果上报主控（通道1），坐标一起带上
        self.send_color_result(fruit_type, result, confidence, x, y)
        if x or y:
            self.send_coord(x, y)

        if not self.use_text:
            return ""

        # 类别优先按 fruit_type 映射，映射不到再按合格/不合格兜底
        class_name = CLASS_MAP.get(fruit_type) or CLASS_MAP.get(result, "")
        if not class_name:
            return ""

        now = _ticks_ms()
        cooled = _ticks_diff(self._last_action_ms, now) >= self.cooldown_ms
        same_as_last = class_name == self._last_class

        # 冷却未到 或 与上一次相同：不重复触发机械臂，避免来回抓同一颗
        if not cooled or same_as_last:
            return ""

        text = build_class_text(class_name)
        if text is None:
            return ""

        if self._write(text):
            self._last_action_ms = now
            self._last_class = class_name
            print("[arm] 触发回放：%s（%s/%s）" % (class_name, fruit_type, result))
            return class_name

        return ""
