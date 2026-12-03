// -*- coding: utf-8 -*-
/// 设备采集页面（本地原生直连：摄像头 → 本地识别 → 触发机械臂 → 上报服务器）。
///
/// 架构（瘦客户端，服务器不再直连设备）：
///   - 摄像头在本地 App 打开，帧由 [LiteCameraSource] 取出；
///   - 识别在本地由 [Detector] 完成（纯 Dart HSV 阈值）；
///   - 机械臂由 [WinSerialWriter] 经 [ArmLink] 组帧下行；
///   - 识别结果与画面经 [ServerClient] 上报到云端做统计；
///   - 页面只装配引擎、展示状态 / 画面 / 结果 / 日志，不含识别与协议细节。
///
/// 说明：采集上报使用设备令牌（X-Device-Token）；页面顶部回显当前登录用户，
/// 看板读取才需要账号 JWT。
library;

import 'dart:async';
import 'dart:typed_data';

import 'package:flutter/material.dart';

import '../adapters/lite_camera_source.dart';
import '../adapters/win_serial_writer.dart';
import '../core/app_config.dart';
import '../core/arm_link.dart';
import '../core/capture_engine.dart';
import '../core/detector.dart';
import '../core/server_client.dart';
import '../core/session.dart';
import '../core/theme.dart';

class DevicePage extends StatefulWidget {
  const DevicePage({super.key, this.session});

  /// 全局登录态（用于回显是否已登录；采集上报本身用设备令牌）
  final Session? session;

  @override
  State<DevicePage> createState() => _DevicePageState();
}

class _DevicePageState extends State<DevicePage> {
  late AppConfig _config;

  // 适配层与引擎（启动时装配）
  final LiteCameraSource _source = LiteCameraSource();
  WinSerialWriter? _writer;
  ArmLink? _arm;
  ServerClient? _client;
  CaptureEngine? _engine;

  // 表单控制器
  final _serverUrl = TextEditingController();
  final _deviceToken = TextEditingController();
  final _cameraIndex = TextEditingController();
  final _armPort = TextEditingController();
  final _interval = TextEditingController();
  final _minArea = TextEditingController();
  bool _dryRun = false;

  // 扫描到的候选设备
  List<String> _cameraDevices = [];
  List<String> _serialPorts = [];

  bool _starting = false;
  String? _scanMessage;

  bool get _running => _engine?.status == EngineStatus.running;

  @override
  void initState() {
    super.initState();
    _init();
  }

  Future<void> _init() async {
    _config = await AppConfig.load();
    _serverUrl.text = _config.serverUrl;
    _deviceToken.text = _config.deviceToken;
    _cameraIndex.text = _config.cameraIndex;
    _armPort.text = _config.armPort;
    _interval.text = _config.interval.toString();
    _minArea.text = _config.minArea.toString();
    _dryRun = _config.dryRun;
    if (mounted) setState(() {});
  }

  @override
  void dispose() {
    _engine?.removeListener(_refresh);
    _stopEngine();
    for (final c in [
      _serverUrl, _deviceToken, _cameraIndex, _armPort,
      _interval, _minArea,
    ]) {
      c.dispose();
    }
    super.dispose();
  }

  void _refresh() {
    if (mounted) setState(() {});
  }

  /// 从表单读回配置并持久化
  void _applyConfig() {
    _config.serverUrl = _serverUrl.text.trim();
    _config.deviceToken = _deviceToken.text.trim();
    _config.cameraIndex =
        _cameraIndex.text.trim().isEmpty ? '0' : _cameraIndex.text.trim();
    _config.armPort = _armPort.text.trim();
    _config.interval = double.tryParse(_interval.text.trim()) ?? 0.5;
    _config.minArea = int.tryParse(_minArea.text.trim()) ?? 300;
    _config.dryRun = _dryRun;
    unawaited(_config.save());
  }

  /// 扫描本机摄像头列表
  Future<void> _scanCameras() async {
    try {
      final list = await _source.listDevices();
      if (!mounted) return;
      setState(() {
        _cameraDevices = list;
        _scanMessage = list.isEmpty ? '未发现摄像头' : '发现 ${list.length} 个摄像头';
      });
    } catch (e) {
      if (mounted) setState(() => _scanMessage = '摄像头扫描失败：$e');
    }
  }

  /// 扫描本机串口列表
  void _scanPorts() {
    try {
      final list = WinSerialWriter.listPorts();
      if (!mounted) return;
      setState(() {
        _serialPorts = list;
        _scanMessage = list.isEmpty ? '未发现串口' : '发现 ${list.length} 个串口';
      });
    } catch (e) {
      if (mounted) setState(() => _scanMessage = '串口扫描失败：$e');
    }
  }

  /// 启动采集：装配串口 / 识别器 / 客户端 / 引擎，然后开摄像头循环
  Future<bool> _start() async {
    _applyConfig();
    setState(() => _starting = true);

    // 1) 上报客户端（设备令牌鉴权）
    _client = ServerClient(
      baseUrl: _config.serverUrl,
      deviceToken: _config.deviceToken,
    );

    // 2) 机械臂串口（端口留空则不接臂，链路静默降级）
    _writer?.close();
    _writer = WinSerialWriter();
    final port = _config.armPort;
    if (port.isNotEmpty) {
      final opened = await _writer!.open(port, baudRate: 115200);
      if (!opened) _addLog('串口 $port 打开失败，本次不接机械臂');
    }
    _arm = ArmLink(writer: _writer, cooldownMs: 3000);

    // 3) 本地识别器
    final detector = Detector(minArea: _config.minArea);

    // 4) 采集配置
    final captureConfig = CaptureConfig(
      intervalMs: (_config.interval * 1000).round().clamp(200, 5000),
      uploadEveryN: 3,
      reportCooldownMs: 2500,
      armEnabled: port.isNotEmpty,
      uploadFrameEnabled: true,
      reportOnHit: true,
      dryRun: _config.dryRun,
    );

    // 5) 引擎并启动
    final engine = CaptureEngine(
      source: _source,
      detector: detector,
      arm: _arm!,
      client: _client!,
      config: captureConfig,
    );
    engine.addListener(_refresh);
    _engine = engine;

    final ok = await engine.start(_config.cameraIndex);
    if (mounted) setState(() => _starting = false);
    return ok;
  }

  /// 停止引擎并释放串口 / 摄像头
  Future<void> _stopEngine() async {
    final engine = _engine;
    if (engine != null) {
      engine.removeListener(_refresh);
      await engine.stop();
    }
    _writer?.close();
    await _source.close();
  }

  Future<void> _toggleRun() async {
    if (_running) {
      await _stopEngine();
      if (mounted) setState(() {});
      return;
    }
    await _start();
    if (mounted) setState(() {});
  }

  void _addLog(String line) {
    _engine?.addLog(line);
    if (mounted) setState(() {});
  }

  @override
  Widget build(BuildContext context) {
    final engine = _engine;
    final detection = engine?.latestDetection;
    final image = engine?.latestImage;
    final loggedIn = widget.session?.hasSession ?? false;
    final user = widget.session?.user;

    return Padding(
      padding: const EdgeInsets.all(20),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          // 左栏：配置与控制
          SizedBox(
            width: 380,
            child: SingleChildScrollView(
              child: _buildConfigPanel(engine, loggedIn, user?.username),
            ),
          ),
          const SizedBox(width: 16),
          // 右栏：画面 + 识别结果 + 日志
          Expanded(child: _buildMonitorPanel(engine, detection, image)),
        ],
      ),
    );
  }

  Widget _buildConfigPanel(CaptureEngine? engine, bool loggedIn, String? username) {
    return AppCard(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          const SectionTitle(title: '服务器与设备'),
          _field(_serverUrl, '后端地址', 'http://1.15.240.71'),
          _field(_deviceToken, '设备令牌（X-Device-Token）', '与后端 .env 的 DEVICE_TOKEN 一致'),
          Row(
            children: [
              Expanded(child: _field(_cameraIndex, '摄像头序号', '0 内置，1 外接')),
              const SizedBox(width: 8),
              IconButton(
                tooltip: '扫描摄像头',
                onPressed: _running ? null : _scanCameras,
                icon: const Icon(Icons.video_camera_front_outlined),
              ),
            ],
          ),
          if (_cameraDevices.isNotEmpty)
            Padding(
              padding: const EdgeInsets.only(bottom: 8),
              child: Wrap(
                spacing: 6,
                children: _cameraDevices
                    .take(4)
                    .map((d) => Chip(label: Text(d, style: const TextStyle(fontSize: 11))))
                    .toList(),
              ),
            ),
          Row(
            children: [
              Expanded(child: _field(_armPort, '机械臂串口（可选）', '如 COM7；留空不接臂')),
              const SizedBox(width: 8),
              IconButton(
                tooltip: '扫描串口',
                onPressed: _running ? null : _scanPorts,
                icon: const Icon(Icons.usb_outlined),
              ),
            ],
          ),
          if (_serialPorts.isNotEmpty)
            Padding(
              padding: const EdgeInsets.only(bottom: 8),
              child: Wrap(
                spacing: 6,
                children: _serialPorts
                    .map((p) => ActionChip(
                          label: Text(p, style: const TextStyle(fontSize: 11)),
                          onPressed: _running ? null : () => setState(() => _armPort.text = p),
                        ))
                    .toList(),
              ),
            ),
          const SizedBox(height: 12),
          const SectionTitle(title: '识别与节奏'),
          _field(_interval, '帧间隔（秒）', '0.5，不要低于 0.3'),
          _field(_minArea, '最小色块面积', '300'),
          SwitchListTile(
            title: const Text('演练模式（不联网上报）'),
            value: _dryRun,
            onChanged: _running ? null : (v) => setState(() => _dryRun = v),
            contentPadding: EdgeInsets.zero,
          ),
          const SizedBox(height: 8),
          Row(
            children: [
              Expanded(
                child: FilledButton.icon(
                  onPressed: _starting ? null : _toggleRun,
                  icon: Icon(_running ? Icons.stop : Icons.play_arrow),
                  label: Text(_running ? '停止采集' : '启动采集'),
                ),
              ),
            ],
          ),
          const SizedBox(height: 12),
          _buildStatusLine(engine, loggedIn, username),
        ],
      ),
    );
  }

  Widget _buildStatusLine(CaptureEngine? engine, bool loggedIn, String? username) {
    String stateText;
    Color stateColor;
    switch (engine?.status ?? EngineStatus.idle) {
      case EngineStatus.running:
        stateText = '采集中';
        stateColor = AppColors.good;
        break;
      case EngineStatus.error:
        stateText = '异常';
        stateColor = AppColors.bad;
        break;
      case EngineStatus.idle:
        stateText = '已停止';
        stateColor = AppColors.subtle;
        break;
    }
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Row(children: [
          Icon(Icons.circle, size: 12, color: stateColor),
          const SizedBox(width: 6),
          Text('状态：$stateText'),
          const Spacer(),
          Text('上报 ${engine?.reported ?? 0} · 推帧 ${engine?.uploaded ?? 0}'),
        ]),
        const SizedBox(height: 6),
        Text(
          loggedIn ? '已登录：${username ?? ""}' : '未登录（采集用设备令牌，看板读取需账号）',
          style: TextStyle(
            color: loggedIn ? AppColors.good : AppColors.subtle,
            fontSize: 12,
          ),
        ),
        if (_scanMessage != null) ...[
          const SizedBox(height: 4),
          Text(_scanMessage!, style: const TextStyle(color: AppColors.subtle, fontSize: 12)),
        ],
      ],
    );
  }

  Widget _buildMonitorPanel(CaptureEngine? engine, Detection? detection, Uint8List? image) {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Expanded(
          flex: 3,
          child: AppCard(
            child: Stack(
              alignment: Alignment.center,
              children: [
                image == null
                    ? const Center(child: EmptyHint(text: '暂无画面，启动采集后显示本地摄像头画面'))
                    : Image.memory(image, fit: BoxFit.contain),
                if (detection != null)
                  Positioned(
                    left: 12,
                    top: 12,
                    child: _DetectionBadge(detection: detection),
                  ),
              ],
            ),
          ),
        ),
        const SizedBox(height: 16),
        Expanded(
          flex: 2,
          child: AppCard(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                SectionTitle(
                  title: '采集日志',
                  trailing: engine == null
                      ? null
                      : TextButton.icon(
                          onPressed: engine.clearLogs,
                          icon: const Icon(Icons.cleaning_services_outlined, size: 16),
                          label: const Text('清空'),
                        ),
                ),
                Expanded(
                  child: Container(
                    decoration: BoxDecoration(
                      color: const Color(0xFF1E1E1E),
                      borderRadius: BorderRadius.circular(10),
                    ),
                    padding: const EdgeInsets.all(8),
                    child: ListView.builder(
                      itemCount: engine?.logs.length ?? 0,
                      itemBuilder: (context, i) => Text(
                        engine!.logs[i],
                        style: const TextStyle(
                          color: Color(0xFFD4D4D4),
                          fontFamily: 'Consolas',
                          fontSize: 12,
                        ),
                      ),
                    ),
                  ),
                ),
              ],
            ),
          ),
        ),
      ],
    );
  }

  Widget _field(TextEditingController controller, String label, String hint) {
    return Padding(
      padding: const EdgeInsets.only(bottom: 10),
      child: TextField(
        controller: controller,
        decoration: InputDecoration(
          labelText: label,
          hintText: hint,
          isDense: true,
        ),
      ),
    );
  }
}

/// 画面左上角的识别结果徽章：品种 + 合格/剔除 + 置信度
class _DetectionBadge extends StatelessWidget {
  const _DetectionBadge({required this.detection});

  final Detection detection;

  @override
  Widget build(BuildContext context) {
    final good = detection.result == 'good';
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
      decoration: BoxDecoration(
        color: Colors.black.withValues(alpha: 0.62),
        borderRadius: BorderRadius.circular(10),
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          Icon(
            good ? Icons.check_circle : Icons.cancel,
            color: good ? AppColors.good : AppColors.bad,
            size: 18,
          ),
          const SizedBox(width: 8),
          Text(
            detection.fruitLabel,
            style: const TextStyle(color: Colors.white, fontWeight: FontWeight.w700),
          ),
          const SizedBox(width: 8),
          Text(
            good ? '合格' : '剔除',
            style: TextStyle(color: good ? AppColors.good : AppColors.bad, fontSize: 12),
          ),
          const SizedBox(width: 8),
          Text(
            '${(detection.confidence * 100).round()}%',
            style: const TextStyle(color: Colors.white70, fontSize: 12),
          ),
        ],
      ),
    );
  }
}
