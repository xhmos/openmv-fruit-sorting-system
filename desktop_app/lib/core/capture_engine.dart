// -*- coding: utf-8 -*-
/// 本地采集引擎：把「摄像头取帧 → 本地识别 → 触发机械臂 → 上传服务器统计」串成循环。
///
/// 架构定位（瘦客户端）：
///   - 摄像头、串口都在本地 App 侧连接和操作，服务器不再直连设备；
///   - 识别在本地完成，只把「分拣结果 + 当前画面」通过网络模块上报到服务器做统计；
///   - 引擎只依赖 [FrameSource]、[ArmLink]、[ServerClient] 三个抽象，
///     具体摄像头 / 串口插件在适配层注入，核心逻辑可独立测试。
library;

import 'package:flutter/foundation.dart';

import 'arm_link.dart';
import 'detector.dart';
import 'server_client.dart';

/// 摄像头帧源抽象：由摄像头插件适配层实现。
abstract class FrameSource {
  /// 打开设备，[source] 为摄像头序号（如 "0"）或流地址；成功返回 true
  Future<bool> open(String source);

  /// 取下一帧统一图像；没有可用帧返回 null（异步，等待原生侧出帧）
  Future<FrameImage?> nextFrame();

  /// 最新一帧的编码图片字节（PNG，用于预览 / 上报配图）；没有返回 null
  Uint8List? currentImageBytes();

  /// 关闭并释放摄像头
  Future<void> close();
}

/// 引擎运行状态
enum EngineStatus { idle, running, error }

/// 采集配置（在设备页可调节）
class CaptureConfig {
  const CaptureConfig({
    this.intervalMs = 500,
    this.uploadEveryN = 3,
    this.reportCooldownMs = 2500,
    this.armEnabled = true,
    this.uploadFrameEnabled = true,
    this.reportOnHit = true,
    this.dryRun = false,
  });

  /// 两帧之间的间隔（毫秒）
  final int intervalMs;

  /// 每多少帧推一次画面到服务器
  final int uploadEveryN;

  /// 同一颗果实的上报冷却（毫秒），避免反复上报同一目标
  final int reportCooldownMs;

  /// 是否触发机械臂
  final bool armEnabled;

  /// 是否持续上传实时画面
  final bool uploadFrameEnabled;

  /// 命中后是否写分拣记录
  final bool reportOnHit;

  /// 演练模式：只识别和记录日志，不真上报、不真下发串口
  final bool dryRun;
}

class CaptureEngine extends ChangeNotifier {
  CaptureEngine({
    required this.source,
    required this.detector,
    required this.arm,
    required this.client,
    this.config = const CaptureConfig(),
  });

  final FrameSource source;
  final Detector detector;
  final ArmLink arm;
  final ServerClient client;
  CaptureConfig config;

  EngineStatus _status = EngineStatus.idle;
  EngineStatus get status => _status;

  String _errorMessage = '';
  String get errorMessage => _errorMessage;

  FrameImage? _latestFrame;
  FrameImage? get latestFrame => _latestFrame;

  Uint8List? _latestImage;
  Uint8List? get latestImage => _latestImage;

  Detection? _latestDetection;
  Detection? get latestDetection => _latestDetection;

  // ---- 计数器 ----
  int frames = 0;
  int reported = 0;
  int uploaded = 0;
  int goodCount = 0;
  int badCount = 0;

  final List<String> _logs = [];
  List<String> get logs => List.unmodifiable(_logs);

  bool _running = false;
  int _frameCount = 0;
  int _lastReportMs = 0;

  void addLog(String line) {
    final ts = DateTime.now().toString().substring(11, 19);
    _logs.add('$ts  $line');
    if (_logs.length > 100) _logs.removeAt(0);
  }

  /// 启动采集：打开摄像头并进入循环。返回是否成功启动。
  Future<bool> start(String sourceName) async {
    if (_running) return true;
    _errorMessage = '';
    final opened = await source.open(sourceName);
    if (!opened) {
      _status = EngineStatus.error;
      _errorMessage = '摄像头打开失败（序号 $sourceName）';
      addLog(_errorMessage);
      notifyListeners();
      return false;
    }
    _running = true;
    _status = EngineStatus.running;
    addLog('采集已启动，设备：$sourceName');
    notifyListeners();
    _loop(); // 循环在后台跑，不阻塞 start 返回
    return true;
  }

  /// 停止采集并释放摄像头
  Future<void> stop() async {
    _running = false;
    _status = EngineStatus.idle;
    addLog('采集已停止');
    try {
      await source.close();
    } catch (_) {}
    notifyListeners();
  }

  /// 主循环：取帧 → 识别 → 控臂 / 上报 / 推帧
  Future<void> _loop() async {
    while (_running) {
      final FrameImage? frame;
      try {
        frame = await source.nextFrame();
      } catch (e) {
        _errorMessage = '取帧异常：$e';
        addLog(_errorMessage);
        _status = EngineStatus.error;
        notifyListeners();
        break;
      }

      if (frame == null) {
        await Future.delayed(Duration(milliseconds: config.intervalMs));
        continue;
      }

      _latestFrame = frame;
      _latestImage = source.currentImageBytes();
      _frameCount++;
      frames++;

      Detection? det;
      try {
        det = detector.detect(frame);
      } catch (e) {
        addLog('识别异常：$e');
      }
      _latestDetection = det;

      // 1) 周期推帧到服务器（供网页看板回显画面）
      if (config.uploadFrameEnabled &&
          _latestImage != null &&
          _frameCount % config.uploadEveryN == 0) {
        await _uploadFrame();
      }

      // 2) 命中目标：触发机械臂 + 写记录
      if (det != null) {
        if (config.armEnabled) {
          final cls = arm.triggerArm(
            det.fruit,
            det.result,
            confidence: det.confidence,
            x: det.cx,
            y: det.cy,
          );
          if (cls.isNotEmpty) addLog('机械臂动作：$cls');
        }
        await _reportHit(det);
      }

      notifyListeners();
      await Future.delayed(Duration(milliseconds: config.intervalMs));
    }
  }

  /// 推一帧画面到服务器
  Future<void> _uploadFrame() async {
    if (config.dryRun) return;
    final (ok, msg) = await client.uploadFrame(_latestImage!);
    if (ok) {
      uploaded++;
    } else {
      addLog('推帧失败：$msg');
    }
  }

  /// 命中后写一条分拣记录（带冷却节流）
  Future<void> _reportHit(Detection det) async {
    if (!config.reportOnHit) return;
    final now = DateTime.now().millisecondsSinceEpoch;
    if (now - _lastReportMs < config.reportCooldownMs) return;
    _lastReportMs = now;

    if (config.dryRun) {
      addLog('[演练] 识别 ${det.fruitLabel} / ${det.result} '
          '置信度 ${(det.confidence * 100).round()}%');
      return;
    }

    final (ok, msg) = await client.reportRecord(
      fruitType: det.fruit,
      result: det.result,
      confidence: det.confidence,
      area: det.area,
      imageBytes: _latestImage,
    );
    if (ok) {
      reported++;
      if (det.result == 'good') {
        goodCount++;
      } else {
        badCount++;
      }
      addLog('已上报 ${det.fruitLabel} / ${det.result} '
          '置信度 ${(det.confidence * 100).round()}%');
    } else {
      addLog('上报失败：$msg');
    }
  }

  /// 清空日志
  void clearLogs() {
    _logs.clear();
    notifyListeners();
  }
}
