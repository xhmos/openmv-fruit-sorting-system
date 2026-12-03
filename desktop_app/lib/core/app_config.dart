// -*- coding: utf-8 -*-
/// 桌面设备客户端的本地配置。
///
/// 作用：
///   1. 集中管理「服务器地址 / 设备令牌 / 摄像头 / 串口 / 采集节奏 / 本地脚本路径」等参数；
///   2. 用 shared_preferences 把配置落到本机，下次打开自动回填，不用重复填写。
///
/// 这些字段中的摄像头 / 串口 / 识别节奏参数，供本地采集引擎
/// （CaptureEngine + 摄像头 / 串口适配层）使用；
/// `pythonPath` / `scriptPath` 为旧版外部子进程模式遗留字段，保留兼容旧配置。
library;

import 'dart:convert';
import 'package:shared_preferences/shared_preferences.dart';

class AppConfig {
  AppConfig({
    required this.serverUrl,
    required this.deviceToken,
    required this.cameraIndex,
    required this.armPort,
    required this.interval,
    required this.reportEvery,
    required this.minArea,
    required this.pythonPath,
    required this.scriptPath,
    required this.dryRun,
  });

  /// 后端服务地址，例如 http://127.0.0.1:5000 或 http://1.15.240.71
  String serverUrl;

  /// 设备上报令牌（请求头 X-Device-Token），必须和 backend/.env 的 DEVICE_TOKEN 一致
  String deviceToken;

  /// 摄像头序号：0 内置、1 外接；也可填网络流 MJPEG 地址
  String cameraIndex;

  /// 机械臂/主控串口号，如 COM7；留空表示不接机械臂
  String armPort;

  /// 帧间隔秒（不要低于 0.3，避免撞后端限流）
  double interval;

  /// 每多少帧尝试上报一条分拣记录
  int reportEvery;

  /// 最小色块面积（像素），低于它当作噪声
  int minArea;

  /// 本地 Python 解释器路径（后端 venv 的 python.exe），留空则用系统 python
  String pythonPath;

  /// 采集脚本路径，指向根目录 pc_camera_device.py
  String scriptPath;

  /// 演练模式：true 时只本地检测、不联网上报（调试用）
  bool dryRun;

  /// 配置在 shared_preferences 里的键名
  static const _storageKey = 'desktop_client_config_v1';

  /// 一份默认配置（首次打开时用）。
  /// 默认指向云端服务器公网入口（80 端口经 Nginx 反代到后端）；
  /// 本地联调时在界面把地址改回 http://127.0.0.1:5000 即可。
  factory AppConfig.defaults() => AppConfig(
        serverUrl: 'http://1.15.240.71',
        deviceToken: 'ha6iFSCuM02CxHb1dzoDw6pW1Tno_HkDIYi4HVGDzsk',
        cameraIndex: '0',
        armPort: '',
        interval: 0.5,
        reportEvery: 5,
        minArea: 300,
        pythonPath: '',
        scriptPath: '',
        dryRun: false,
      );

  Map<String, dynamic> toMap() => {
        'serverUrl': serverUrl,
        'deviceToken': deviceToken,
        'cameraIndex': cameraIndex,
        'armPort': armPort,
        'interval': interval,
        'reportEvery': reportEvery,
        'minArea': minArea,
        'pythonPath': pythonPath,
        'scriptPath': scriptPath,
        'dryRun': dryRun,
      };

  factory AppConfig.fromMap(Map<String, dynamic> m) => AppConfig(
        serverUrl: '${m['serverUrl'] ?? 'http://127.0.0.1:5000'}',
        deviceToken: '${m['deviceToken'] ?? 'openmv-device-2026'}',
        cameraIndex: '${m['cameraIndex'] ?? '0'}',
        armPort: '${m['armPort'] ?? ''}',
        interval: (m['interval'] as num?)?.toDouble() ?? 0.5,
        reportEvery: (m['reportEvery'] as num?)?.toInt() ?? 5,
        minArea: (m['minArea'] as num?)?.toInt() ?? 300,
        pythonPath: '${m['pythonPath'] ?? ''}',
        scriptPath: '${m['scriptPath'] ?? ''}',
        dryRun: m['dryRun'] == true,
      );

  /// 从本机读取已保存的配置；没有则返回默认配置。
  static Future<AppConfig> load() async {
    final prefs = await SharedPreferences.getInstance();
    final raw = prefs.getString(_storageKey);
    if (raw == null || raw.isEmpty) return AppConfig.defaults();
    try {
      return AppConfig.fromMap(jsonDecode(raw) as Map<String, dynamic>);
    } catch (_) {
      return AppConfig.defaults();
    }
  }

  /// 把当前配置写回本机。
  Future<void> save() async {
    final prefs = await SharedPreferences.getInstance();
    await prefs.setString(_storageKey, jsonEncode(toMap()));
  }
}
