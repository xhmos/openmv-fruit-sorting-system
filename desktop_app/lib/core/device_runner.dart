// -*- coding: utf-8 -*-
/// 本地采集进程管理器。
///
/// 桌面 App 不直接抓摄像头画面，而是拉起项目根目录的 `pc_camera_device.py`
/// 子进程完成「取帧 → 识别 → 上报后端」，本类只负责：
///   1. 按配置拼命令行参数（对齐 pc_camera_device.py 的 argparse）；
///   2. 启动 / 停止子进程；
///   3. 把 stdout / stderr 逐行回显到界面日志；
///   4. 从日志里解析上报成功 / 失败条数。
///
/// 这样做的好处：摄像头被采集脚本独占，App 自身不占用设备，
/// 识别与上报逻辑直接复用已经在后端联调通过的 Python 脚本。
library;

import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'app_config.dart';

/// 采集进程状态
enum RunnerState {
  /// 未启动
  idle,

  /// 运行中
  running,

  /// 已正常停止
  stopped,

  /// 启动失败或进程异常退出
  error,
}

class DeviceRunner {
  DeviceRunner({required this.config, this.onLog, this.onExit, this.onCount});

  /// 当前采集配置（启动时读取其中参数）
  final AppConfig config;

  /// 每读到一行日志回调一次
  final void Function(String line)? onLog;

  /// 进程退出回调一次
  final void Function(int exitCode)? onExit;

  /// 上报计数变化回调：(成功条数, 失败条数)
  final void Function(int ok, int fail)? onCount;

  Process? _process;
  RunnerState _state = RunnerState.idle;
  int _okCount = 0;
  int _failCount = 0;

  RunnerState get state => _state;
  int get okCount => _okCount;
  int get failCount => _failCount;
  bool get isRunning => _state == RunnerState.running && _process != null;

  /// 拼出传给采集脚本的命令行参数（不含解释器与脚本本身）。
  List<String> _buildArguments() {
    final args = <String>[
      '--index', config.cameraIndex.trim(),
      '--server', config.serverUrl.trim(),
      '--device-token', config.deviceToken.trim(),
      '--interval', config.interval.toString(),
      '--report-every', config.reportEvery.toString(),
      '--min-area', config.minArea.toString(),
    ];
    if (config.armPort.trim().isNotEmpty) {
      args
        ..add('--arm-port')
        ..add(config.armPort.trim());
    }
    if (config.dryRun) {
      args.add('--dry-run');
    }
    return args;
  }

  /// 启动采集子进程。失败时返回 false，并把原因写进日志回调。
  Future<bool> start() async {
    if (isRunning) return true;

    final script = config.scriptPath.trim();
    if (script.isEmpty) {
      _emitLog('[错误] 还没填写采集脚本路径（pc_camera_device.py）');
      _state = RunnerState.error;
      return false;
    }
    if (!File(script).existsSync()) {
      _emitLog('[错误] 脚本不存在：$script');
      _state = RunnerState.error;
      return false;
    }

    final python = config.pythonPath.trim().isEmpty
        ? 'python'
        : config.pythonPath.trim();

    _okCount = 0;
    _failCount = 0;
    onCount?.call(_okCount, _failCount);

    try {
      _emitLog('启动采集：$python "$script" ${_buildArguments().join(' ')}');
      _process = await Process.start(
        python,
        [script, ..._buildArguments()],
        workingDirectory: _parentDir(script),
      );
      _state = RunnerState.running;

      // 标准输出：逐行解码后回显，并解析上报计数
      _process!.stdout
          .transform(utf8.decoder)
          .transform(const LineSplitter())
          .listen(_handleLine);

      // 标准错误：一并回显，方便看 Python  traceback
      _process!.stderr
          .transform(utf8.decoder)
          .transform(const LineSplitter())
          .listen((line) => _emitLog('[stderr] $line'));

      _process!.exitCode.then((code) {
        final wasRunning = _state == RunnerState.running;
        _state = code == 0 ? RunnerState.stopped : RunnerState.error;
        _emitLog('进程退出，退出码 $code');
        _process = null;
        if (wasRunning) onExit?.call(code);
      });
      return true;
    } catch (e) {
      _emitLog('[错误] 启动失败：$e');
      _state = RunnerState.error;
      _process = null;
      return false;
    }
  }

  /// 停止采集子进程（先温柔终止，短暂无果再强杀）。
  Future<void> stop() async {
    final proc = _process;
    if (proc == null) return;
    _emitLog('正在停止采集进程…');
    proc.kill(ProcessSignal.sigterm);
    await proc.exitCode.timeout(
      const Duration(seconds: 2),
      onTimeout: () {
        proc.kill(ProcessSignal.sigkill);
        return -1;
      },
    );
    _process = null;
    if (_state == RunnerState.running) _state = RunnerState.stopped;
  }

  /// 解析一行日志：累计上报成功 / 失败条数。
  void _handleLine(String line) {
    _emitLog(line);

    // 成功：[上报 1] apple / good / 0.820 / area=1234 -> 201
    final okMatch = RegExp(r'\[上报\s*(\d+)\]').firstMatch(line);
    if (okMatch != null) {
      _okCount = int.tryParse(okMatch.group(1) ?? '') ?? (_okCount + 1);
      onCount?.call(_okCount, _failCount);
      return;
    }
    // 失败：[上报失败] ...
    if (line.contains('[上报失败]')) {
      _failCount += 1;
      onCount?.call(_okCount, _failCount);
    }
  }

  void _emitLog(String line) => onLog?.call(line);

  /// 取脚本所在目录，作为子进程工作目录（脚本内部按相对路径找 arm_link）。
  String _parentDir(String scriptPath) =>
      File(scriptPath).parent.absolute.path;
}
