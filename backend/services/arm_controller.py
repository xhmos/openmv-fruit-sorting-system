# -*- coding: utf-8 -*-
"""
================================================================================
电脑端机械臂控制器（Yeahbot / YH-24 总线舵机臂）
================================================================================
对应你 D:\\4.上位机软件 里的 Yeahbot V2.0.5.exe：
    上位机通过串口 115200 文本指令控制机械臂。本模块把「识别结果」翻译成
    机械臂能执行的动作组回放指令，由电脑（后端 / 本地脚本）直接串口下发，
    不需要再手动点上位机按钮。

从 exe 里解析到的串口指令模板（! 结尾）：
    动作组回放：K<组号>(<起始帧>-<结束帧>,<速度>)
               例：K1(1-10,1000)  —— 播放 1 号动作组 第1~10帧，速度 1000ms/帧
    单帧执行：  G<组号>-<帧号>
    舵机点动：  #<舵机号>PSCK+<值>!  /  #<舵机号>PSCK<值>!
    夹爪松/紧： #<舵机号>PULK! / #<舵机号>PULR!
    复位：      #<舵机号>PRAD!

你 ini 里已经录好的动作组（机械臂 Flash 里的编号，以下映射可在 ARMS_MAP 改）：
    组1 抓取下放     —— 通用抓取+放下
    组2 左抓前放     —— 左侧抓取、前方放置
    组3 左抓右放     —— 左侧抓取、右侧放置（合格品槽）
    组4 左抓左放     —— 左侧抓取、左侧放置（次品槽）
    组5 超声波定距   —— 定距动作，分拣一般不用

分拣决策：
    识别出 fruit_type（品种）+ result（good/bad）后：
        good  -> 放合格品槽（默认组3 左抓右放）
        bad   -> 放次品槽（默认组4 左抓左放）
    想按品种分槽，改下面的 CLASS/品种 -> 动作组映射即可，不用动发送逻辑。

降级保护：
    - 没装 pyserial 或串口打不开时，不报错崩溃，只在控制台打印本该下发的指令；
    - 同一颗果实有冷却时间，动作没播完不会重复触发；
    - 动作组编号、起止帧、速度都做成配置，现场对着机械臂 Flash 改。
================================================================================
"""

import time

try:
    import serial  # pyserial，没装时 _SERIAL_OK=False，自动降级为打印
except ImportError:
    serial = None

MAX_DELAY_MS = 10000  # 单步间隔上限 10 秒，防止模板里的大延迟把请求卡死

_SERIAL_OK = serial is not None


# ----------------------------------------------------------------------------
# 一、动作组配置（编号必须和机械臂 Flash 里存的动作组一致）
# ----------------------------------------------------------------------------
# 每条：组号, 起始帧, 结束帧, 每帧时长(ms), 中文名
ACTION_GROUPS = {
    "pick_drop":   {"group": 1, "begin": 1,  "end": 10, "speed": 1000, "name": "抓取下放"},
    "left_front":  {"group": 2, "begin": 1,  "end": 9,  "speed": 1000, "name": "左抓前放"},
    "left_right":  {"group": 3, "begin": 10, "end": 19, "speed": 1000, "name": "左抓右放"},
    "left_left":   {"group": 4, "begin": 20, "end": 29, "speed": 1000, "name": "左抓左放"},
    "sonar":       {"group": 5, "begin": 30, "end": 38, "speed": 1000, "name": "超声波定距"},
}

# 分拣决策映射：result（合格/不合格）-> 动作组键
RESULT_TO_GROUP = {
    "good": "left_right",     # 合格品 -> 右槽
    "bad":  "left_left",      # 次品   -> 左槽
}

# 品种 -> 动作组键（优先级高于 result；留空表示不按品种分，只按 good/bad 分）
# 例：apple/ orange 走合格槽，banana 走另一侧，可现场改。
FRUIT_TO_GROUP = {
    # "apple": "left_right",
    # "banana": "left_left",
}

# 默认兜底动作组（识别结果都映射不到时）
DEFAULT_GROUP = "pick_drop"


def build_action_group_cmd(action_key):
    """
    生成动作组回放指令：K<组>(<起>-<止>,<速度>)
    返回 (指令字符串, 动作组字典)；键不存在返回 (None, None)。
    """
    act = ACTION_GROUPS.get(action_key)
    if act is None:
        return None, None
    cmd = "K%d(%d-%d,%d)" % (act["group"], act["begin"], act["end"], act["speed"])
    return cmd, act


def build_single_frame_cmd(group, frame):
    """单帧指令：G<组>-<帧>。"""
    return "G%d-%d" % (group, frame)


def build_servo_cmd(servo_id, value=None, action="PSCK"):
    """
    舵机指令：#<号><动作>[+值]!
    action: PSCK(位置) / PULK(夹紧) / PULR(松开) / PRAD(复位)
    """
    if value is None:
        return "#%d%s!" % (servo_id, action)
    sign = "+" if value >= 0 else ""
    return "#%d%s%s%d!" % (servo_id, action, sign, value)


# ----------------------------------------------------------------------------
# 二、机械臂串口控制器
# ----------------------------------------------------------------------------
class ArmController(object):
    """
    管理电脑到 YH-24 机械臂的串口连接与动作触发。

    参数：
        port        串口号，如 "COM7"；为空则不打开串口（只打印指令，便于调试）
        baud        波特率，默认 115200
        cooldown_ms 两次动作触发的最小间隔（动作播放完前不重复下发）
        dry_run     True 时即使串口打开也只打印不发送（演练用）
    """

    def __init__(self, port="", baud=115200, cooldown_ms=4000, dry_run=False):
        self.port = port
        self.baud = baud
        self.cooldown_ms = cooldown_ms
        self.dry_run = dry_run

        self._ser = None
        self._opened = False
        self._last_action_ms = 0
        self._last_group_key = ""

    # ---------------- 连接管理 ----------------
    def open(self):
        """打开串口；无 pyserial、无端口或打开失败时降级为打印模式。"""
        if not self.port:
            print("[arm] 未指定串口号，进入演练模式（只打印指令）")
            return False
        if not _SERIAL_OK:
            print("[arm] 未安装 pyserial，进入演练模式（pip install pyserial）")
            return False
        try:
            self._ser = serial.Serial(self.port, self.baud, timeout=0.2)
            self._opened = True
            print("[arm] 机械臂串口已打开 %s @%d" % (self.port, self.baud))
            return True
        except Exception as exc:
            print("[arm] 串口打开失败：%s（降级为演练模式）" % exc)
            self._ser = None
            self._opened = False
            return False

    def close(self):
        """关闭串口。"""
        try:
            if self._ser is not None:
                self._ser.close()
        except Exception:
            pass
        self._ser = None
        self._opened = False

    @property
    def connected(self):
        return self._opened and self._ser is not None and not self.dry_run

    # ---------------- 底层发送 ----------------
    def _write(self, text):
        """写一行指令；连接断开/演练模式下只打印。"""
        line = text + "\r\n"
        if self.dry_run:
            print("[arm][演练] %s" % text)
            return True
        if not self.connected:
            print("[arm][未连接] %s" % text)
            return False
        try:
            self._ser.write(line.encode("utf-8"))
            self._ser.flush()
            return True
        except Exception as exc:
            print("[arm] 发送失败：%s" % exc)
            return False

    # ---------------- 决策 ----------------
    def _resolve_group(self, fruit_type, result):
        """
        按 品种 -> 合格/不合格 -> 默认 的优先级选动作组键。
        返回动作组键字符串。
        """
        if fruit_type in FRUIT_TO_GROUP:
            return FRUIT_TO_GROUP[fruit_type]
        if result in RESULT_TO_GROUP:
            return RESULT_TO_GROUP[result]
        return DEFAULT_GROUP

    # ---------------- 高层触发 ----------------
    def trigger(self, fruit_type, result="good"):
        """
        分拣触发入口：识别出一颗果实后调用。

        返回：实际下发的动作组字典（没触发返回 None）。
            1. 按 fruit_type/result 选出动作组；
            2. 冷却时间内、或与上一次同组时不重复触发；
            3. 组帧下发 K 指令。
        """
        group_key = self._resolve_group(fruit_type, result)
        cmd, act = build_action_group_cmd(group_key)
        if cmd is None:
            print("[arm] 未知动作组：%s" % group_key)
            return None

        now = int(time.time() * 1000)
        cooled = (now - self._last_action_ms) >= self.cooldown_ms
        same = group_key == self._last_group_key

        if not cooled or same:
            return None

        if self._write(cmd):
            self._last_action_ms = now
            self._last_group_key = group_key
            print("[arm] 触发动作：%s（%s / %s -> %s）"
                  % (act["name"], fruit_type, result, cmd))
            return act
        return None

    def run_group(self, action_key):
        """直接播放指定动作组（调试/手动用），不走冷却去重。"""
        cmd, act = build_action_group_cmd(action_key)
        if cmd is None:
            return False
        return self._write(cmd)

    def reset_all(self):
        """所有舵机回中位/复位。"""
        for sid in range(1, 7):
            self._write(build_servo_cmd(sid, action="PRAD"))
        return True

    def run_steps(self, steps):
        """
        按模板步骤逐条下发指令。steps: [{cmd, delay}, ...]
        delay 为该步之后的间隔毫秒；返回成功下发条数。
        注意：这里逐条写串口，间隔用 time.sleep；在 Flask 请求线程里调用时，
        步骤多/延迟长会占住请求，演示模板步数少（十几步内）一般没问题。
        """
        sent = 0
        for step in steps or []:
            cmd = (step.get("cmd") or "").strip()
            if not cmd:
                continue
            if self._write(cmd):
                sent += 1
            delay = step.get("delay") or 0
            if delay > 0:
                time.sleep(min(delay, MAX_DELAY_MS) / 1000.0)
        return sent


# ----------------------------------------------------------------------------
# 三、命令行自测：python arm_controller.py --port COM7 --demo
# ----------------------------------------------------------------------------
if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="电脑端 YH-24 机械臂控制器")
    parser.add_argument("--port", default="", help="串口号，如 COM7；留空为演练模式")
    parser.add_argument("--baud", type=int, default=115200, help="波特率")
    parser.add_argument("--cooldown", type=int, default=4000, help="冷却毫秒")
    parser.add_argument("--dry-run", action="store_true", help="只打印不发送")
    parser.add_argument("--demo", action="store_true", help="跑一遍 good/bad 演示")
    parser.add_argument("--group", default="", help="手动播放动作组键")
    args = parser.parse_args()

    arm = ArmController(port=args.port, baud=args.baud,
                         cooldown_ms=args.cooldown, dry_run=args.dry_run)
    arm.open()

    if args.group:
        arm.run_group(args.group)
    elif args.demo:
        print("=== 演示：合格苹果 ===")
        arm.trigger("apple", "good")
        time.sleep(args.cooldown / 1000)
        print("=== 演示：次品香蕉 ===")
        arm.trigger("banana", "bad")
        time.sleep(1)
    else:
        print("可用动作组：", {k: v["name"] for k, v in ACTION_GROUPS.items()})
        print("示例：python arm_controller.py --port COM7 --demo")

    arm.close()
