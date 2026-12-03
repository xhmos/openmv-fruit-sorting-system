// -*- coding: utf-8 -*-
/// 机械臂 / 主控串口协议（纯 Dart 移植自 openmv_script/arm_link.py）。
///
/// 本模块只负责「组帧 + 发送 + 节流」，不直接依赖任何串口插件：
/// 通过 [SerialWriter] 抽象把字节写出去，具体串口适配（Win32 / libserialport）
/// 在适配层实现，核心协议可独立单元测试。
///
/// 两套下行通道：
///   1. BINARY 二进制定长帧（发给 STM32 主控）
///      帧结构：帧头 0xAA 0x55 + 命令字(1B) + 数据长度(1B) + 数据区(0~16B)
///              + CRC8(1B, 多项式 0x07, 初值 0x00) + 帧尾 0x0D 0x0A
///      命令字：0x01 颜色 / 0x04 坐标 / 0x20 心跳 / 0x7F 错误
///   2. TEXT CLASS 回放指令（发给机械臂脚本口）：CLASS01~CLASS04 + \r\n
library;

import 'dart:typed_data';

/// 串口写入抽象：适配层把 [write] 接到真实串口即可
abstract class SerialWriter {
  /// 写入一段字节，返回是否成功；失败不抛异常
  bool write(Uint8List data);
}

// ----------------------------------------------------------------------------
// 协议常量（与报告表6、命令格式文件保持一致，不要随意改动取值）
// ----------------------------------------------------------------------------
const List<int> frameHead = [0xAA, 0x55];
const List<int> frameTail = [0x0D, 0x0A];

/// 命令字
const int cmdColor = 0x01; // 颜色识别结果
const int cmdCoord = 0x04; // 坐标
const int cmdHeartbeat = 0x20; // 心跳
const int cmdError = 0x7F; // 错误上报

/// 类别编号（数据区颜色结果用）
const Map<String, int> colorCode = {
  'apple': 1,
  'banana': 2,
  'orange': 3,
  'red': 1,
  'blue': 2,
  'green': 3,
};

/// 判定结果编号：1 合格 good，2 不合格 bad
const Map<String, int> resultCode = {'good': 1, 'bad': 2};

/// 品种 / 结果 -> 机械臂脚本（CLASS01 东向 / CLASS02 西向）
const Map<String, String> classMap = {
  'apple': 'CLASS01',
  'orange': 'CLASS01',
  'banana': 'CLASS02',
  'good': 'CLASS01', // 兜底：合格走东向
  'bad': 'CLASS02', // 兜底：不合格走西向（次品槽）
};

/// 计算 CRC8（多项式 0x07，初值 0x00，与报告 4.9 节一致）
int crc8(List<int> data, {int poly = 0x07, int init = 0x00}) {
  var crc = init;
  for (final byte in data) {
    crc ^= byte;
    for (var i = 0; i < 8; i++) {
      if (crc & 0x80 != 0) {
        crc = ((crc << 1) ^ poly) & 0xFF;
      } else {
        crc = (crc << 1) & 0xFF;
      }
    }
  }
  return crc;
}

/// 把非负整数压成小端两字节（坐标 int16 用）
List<int> _packUint16Le(int value) {
  final v = value.clamp(0, 65535);
  return [v & 0xFF, (v >> 8) & 0xFF];
}

/// 按表6 组一帧：帧头(2) + 命令字(1) + 长度(1) + 数据区(n) + CRC8(1) + 帧尾(2)
/// CRC8 覆盖：命令字 + 长度 + 数据区（不含帧头帧尾）
Uint8List buildFrame(int cmd, List<int> payload) {
  final body = <int>[cmd, payload.length];
  body.addAll(payload.take(16)); // 数据区上限 16B，超了截断保护
  final checksum = crc8(body);
  final frame = <int>[...frameHead, ...body, checksum, ...frameTail];
  return Uint8List.fromList(frame);
}

/// 颜色识别结果帧（命令字 0x01）。
/// 数据区（小端，共 8B）：类别码(1) + 结果码(1) + 置信度(1,0~100) + 保留(1) + X(int16,2) + Y(int16,2)
Uint8List buildColorFrame(String fruitType, String result,
    {double confidence = 0.0, int x = 0, int y = 0}) {
  final code = colorCode[fruitType] ?? 0;
  final rCode = resultCode[result] ?? 0;
  final confByte = (confidence * 100).round().clamp(0, 100);
  final payload = <int>[
    code,
    rCode,
    confByte,
    0x00,
    ..._packUint16Le(x),
    ..._packUint16Le(y),
  ];
  return buildFrame(cmdColor, payload);
}

/// 坐标帧（命令字 0x04），数据区 int16 X + int16 Y，共 4B
Uint8List buildCoordFrame(int x, int y) =>
    buildFrame(cmdCoord, [..._packUint16Le(x), ..._packUint16Le(y)]);

/// 心跳帧（命令字 0x20），无数据区
Uint8List buildHeartbeatFrame() => buildFrame(cmdHeartbeat, const []);

/// 错误上报帧（命令字 0x7F），数据区 1B 错误码
Uint8List buildErrorFrame([int code = 0x01]) =>
    buildFrame(cmdError, [code & 0xFF]);

/// 模式5 文本回放指令：返回 `CLASS0x\r\n`；非法类别返回 null
String? buildClassText(String className) {
  const valid = {'CLASS01', 'CLASS02', 'CLASS03', 'CLASS04'};
  if (!valid.contains(className)) return null;
  return '$className\r\n';
}

/// 机械臂链路：管理一路下行通道，负责组帧、节流、冷却去重。
class ArmLink {
  ArmLink({
    required this.writer,
    this.useBinary = true,
    this.useText = true,
    this.cooldownMs = 3000,
    this.heartbeatIntervalMs = 10000,
  });

  /// 底层写入适配（串口实现）；为 null 时所有发送静默降级
  final SerialWriter? writer;

  /// 是否启用二进制帧通道（发给 STM32 主控）
  final bool useBinary;

  /// 是否启用 CLASS 文本回放通道（发给机械臂脚本口）
  final bool useText;

  /// 同一类动作的最小下发间隔，避免重复抓取抖动
  final int cooldownMs;

  /// 心跳下发间隔（毫秒）
  final int heartbeatIntervalMs;

  int _lastActionMs = 0;
  String _lastClass = '';
  int _lastHbMs = 0;

  bool get ready => writer != null;

  bool _write(List<int> data) {
    final w = writer;
    if (w == null) return false;
    try {
      return w.write(Uint8List.fromList(data));
    } catch (_) {
      return false;
    }
  }

  /// 发送颜色结果二进制帧（0x01）
  bool sendColorResult(String fruitType, String result,
      {double confidence = 0.0, int x = 0, int y = 0}) {
    if (!useBinary) return false;
    return _write(buildColorFrame(fruitType, result,
        confidence: confidence, x: x, y: y));
  }

  /// 发送坐标帧（0x04）
  bool sendCoord(int x, int y) =>
      useBinary ? _write(buildCoordFrame(x, y)) : false;

  /// 定时发心跳（0x20），force=true 时忽略间隔立即发
  bool sendHeartbeat({bool force = false}) {
    if (!useBinary) return false;
    final now = DateTime.now().millisecondsSinceEpoch;
    if (!force && now - _lastHbMs < heartbeatIntervalMs) return false;
    _lastHbMs = now;
    return _write(buildHeartbeatFrame());
  }

  /// 错误上报（0x7F），不受心跳/冷却节流限制
  bool sendError([int code = 0x01]) => _write(buildErrorFrame(code));

  /// 分拣触发入口：识别出一颗果实后调用。
  /// 流程：二进制结果帧 + 坐标帧 -> 按 CLASS_MAP 选脚本号发文本回放 ->
  /// 冷却时间内或与上次同类指令相同时不重复下发。
  /// 返回实际下发的 CLASS 名（没有触发返回空串）。
  String triggerArm(String fruitType, String result,
      {double confidence = 0.0, int x = 0, int y = 0}) {
    sendColorResult(fruitType, result, confidence: confidence, x: x, y: y);
    if (x != 0 || y != 0) sendCoord(x, y);

    if (!useText) return '';

    final className = classMap[fruitType] ?? classMap[result] ?? '';
    if (className.isEmpty) return '';

    final now = DateTime.now().millisecondsSinceEpoch;
    final cooled = now - _lastActionMs >= cooldownMs;
    final sameAsLast = className == _lastClass;

    // 冷却未到 或 与上一次相同：不重复触发机械臂
    if (!cooled || sameAsLast) return '';

    final text = buildClassText(className);
    if (text == null) return '';

    if (_write(text.codeUnits)) {
      _lastActionMs = now;
      _lastClass = className;
      return className;
    }
    return '';
  }
}
