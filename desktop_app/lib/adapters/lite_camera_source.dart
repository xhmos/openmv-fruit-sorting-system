// -*- coding: utf-8 -*-
/// 摄像头适配层：把 flutter_lite_camera 插件接到采集引擎的 [FrameSource] 抽象上。
///
/// 插件固定输出 640x480 RGB888（紧凑 R,G,B）：
///   - nextFrame() 取一帧并包装成识别用的 [FrameImage]；
///   - 同时把 RGB888 扩成 RGBA，用 dart:ui 异步编码成 PNG，供界面预览与上报配图；
///   - 引擎只依赖抽象，替换插件时不动核心逻辑。
library;

import 'dart:async';
import 'dart:typed_data';
import 'dart:ui' as ui;

import 'package:flutter_lite_camera/flutter_lite_camera.dart';

import '../core/capture_engine.dart';
import '../core/detector.dart';

class LiteCameraSource implements FrameSource {
  final FlutterLiteCamera _cam = FlutterLiteCamera();

  FrameImage? _latest;
  Uint8List? _latestImage;
  bool _opened = false;

  /// 列出本机可用摄像头（设备名列表，下标即 open 用的序号）
  Future<List<String>> listDevices() => _cam.getDeviceList();

  @override
  Future<bool> open(String source) async {
    final index = int.tryParse(source.trim()) ?? 0;
    try {
      _opened = await _cam.open(index);
    } catch (_) {
      _opened = false;
    }
    return _opened;
  }

  @override
  Future<FrameImage?> nextFrame() async {
    if (!_opened) return null;

    final Map<String, dynamic> frame;
    try {
      frame = await _cam.captureFrame();
    } catch (_) {
      return null;
    }

    final width = (frame['width'] as num?)?.toInt() ?? 640;
    final height = (frame['height'] as num?)?.toInt() ?? 480;
    final raw = frame['data'];
    if (raw == null) return null;

    // 通道回传通常是 Uint8List，这里兼容 List<int>
    final Uint8List rgb = raw is Uint8List ? raw : Uint8List.fromList(raw as List<int>);
    if (rgb.length < width * height * 3) return null;

    _latest = FrameImage(width: width, height: height, rgb: rgb);
    _encodePng(_latest!); // 异步更新预览 / 上报图，不阻塞取帧
    return _latest;
  }

  @override
  Uint8List? currentImageBytes() => _latestImage;

  /// RGB888 -> RGBA -> decodeImageFromPixels -> PNG 字节
  Future<void> _encodePng(FrameImage image) async {
    try {
      final rgba = Uint8List(image.width * image.height * 4);
      final rgb = image.rgb;
      for (var i = 0, j = 0; i + 2 < rgb.length; i += 3, j += 4) {
        rgba[j] = rgb[i];
        rgba[j + 1] = rgb[i + 1];
        rgba[j + 2] = rgb[i + 2];
        rgba[j + 3] = 255; // alpha 不透明
      }

      final completer = Completer<ui.Image>();
      ui.decodeImageFromPixels(
        rgba,
        image.width,
        image.height,
        ui.PixelFormat.rgba8888,
        (ui.Image decoded) => completer.complete(decoded),
      );
      final decoded = await completer.future;
      final bytes = await decoded.toByteData(format: ui.ImageByteFormat.png);
      decoded.dispose();
      if (bytes != null) _latestImage = bytes.buffer.asUint8List();
    } catch (_) {
      // 编码失败不影响取帧与识别，预览图留空即可
    }
  }

  @override
  Future<void> close() async {
    _opened = false;
    try {
      await _cam.release();
    } catch (_) {}
  }
}
