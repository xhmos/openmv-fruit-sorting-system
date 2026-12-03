// -*- coding: utf-8 -*-
/// 串口适配层：把 serial_port_win32 接到机械臂链路的 [SerialWriter] 抽象上。
///
/// - 仅 Windows（包本身就是纯 Win32 FFI，不额外部署 C 库）；
/// - 打开后由 [ArmLink] 组好的二进制帧 / CLASS 文本直接下发；
/// - 写操作在包内部是异步的，这里 fire-and-forget，失败按未打开处理。
library;

import 'dart:typed_data';

import 'package:serial_port_win32/serial_port_win32.dart';

import '../core/arm_link.dart';

class WinSerialWriter implements SerialWriter {
  SerialPort? _port;
  bool _opened = false;

  /// 是否已打开
  bool get isOpened => _opened;

  /// 列出本机串口（如 COM3、COM7）
  static List<String> listPorts() => SerialPort.getAvailablePorts();

  /// 打开指定串口；[baudRate] 波特率，默认 115200。端口名为空视为不接臂。
  Future<bool> open(String portName, {int baudRate = 115200}) async {
    close();
    final name = portName.trim();
    if (name.isEmpty) return false;
    try {
      final port = SerialPort(name, BaudRate: baudRate, openNow: true);
      _port = port;
      _opened = port.isOpened;
      return _opened;
    } catch (_) {
      _port = null;
      _opened = false;
      return false;
    }
  }

  @override
  bool write(Uint8List data) {
    final port = _port;
    if (port == null || !port.isOpened) return false;
    // 内部异步写；这里不 await，避免阻塞识别循环
    port.writeBytesFromUint8List(data);
    return true;
  }

  /// 关闭并释放串口
  void close() {
    try {
      _port?.close();
    } catch (_) {}
    _port = null;
    _opened = false;
  }
}
