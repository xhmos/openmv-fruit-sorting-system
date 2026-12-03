// -*- coding: utf-8 -*-
/// 与后端网页服务通信的轻量客户端。
///
/// 桌面客户端本身是「设备接入方」，不走用户登录 JWT；这里只做两件不需要登录的事：
///   1. 健康检查：GET /api/health，判断后端是否在线；
///   2. 拉取最新一帧：GET /uploads/live/latest.jpg，用于在界面里回显看板当前画面。
///
/// 真正的识别结果与实时帧上报，由本地采集子进程（pc_camera_device.py）完成，
/// 它在请求头里带 X-Device-Token，协议见后端 backend/routes/device.py。
library;

import 'dart:convert';
import 'dart:typed_data';
import 'package:http/http.dart' as http;

class ServerClient {
  ServerClient({required this.baseUrl, this.deviceToken});

  /// 后端地址，例如 http://127.0.0.1:5000
  final String baseUrl;

  /// 设备令牌：上报 /report、/frame 时放在 X-Device-Token 请求头
  final String? deviceToken;

  String _root() => baseUrl.trim().replaceAll(RegExp(r'/+$'), '');

  /// 设备令牌请求头（没有令牌时返回空表，便于直接展开）
  Map<String, String> get _deviceHeaders =>
      deviceToken == null || deviceToken!.isEmpty
          ? const {}
          : {'X-Device-Token': deviceToken!};

  /// 解析后端统一响应 {"code":0,"msg":"..."}，code==0 视为成功
  (bool, String) _parseResp(http.Response resp) {
    try {
      final body = jsonDecode(utf8.decode(resp.bodyBytes)) as Map<String, dynamic>;
      final ok = body['code'] == 0 || resp.statusCode == 201;
      final msg = (body['msg'] ?? 'HTTP ${resp.statusCode}').toString();
      return (ok, msg);
    } catch (_) {
      return (resp.statusCode >= 200 && resp.statusCode < 300,
          'HTTP ${resp.statusCode}');
    }
  }
  /// 健康检查。返回 (是否在线, 提示信息)。
  Future<(bool, String)> checkHealth() async {
    final uri = Uri.parse('${_root()}/api/health');
    try {
      final resp = await http.get(uri).timeout(const Duration(seconds: 5));
      if (resp.statusCode == 200) {
        return (true, '后端在线（HTTP 200）');
      }
      return (false, '后端返回 HTTP ${resp.statusCode}');
    } on http.ClientException {
      return (false, '无法连接，请检查地址与后端是否启动');
    } catch (_) {
      return (false, '连接超时或网络异常');
    }
  }

  /// 拉取看板最新一帧 JPEG。没有画面或请求失败时返回 null。
  Future<Uint8List?> fetchLatestFrame() async {
    final uri = Uri.parse('${_root()}/uploads/live/latest.jpg');
    try {
      final resp = await http.get(uri).timeout(const Duration(seconds: 5));
      if (resp.statusCode == 200 && resp.bodyBytes.isNotEmpty) {
        return resp.bodyBytes;
      }
      return null;
    } catch (_) {
      return null;
    }
  }

  /// 上报一条分拣记录（POST /api/device/report，设备令牌鉴权）。
  ///
  /// [imageBytes] 为可选的标记图 JPEG；[confidence] 0~1，[area] 像素数。
  /// 返回 (是否成功, 后端提示)。
  Future<(bool, String)> reportRecord({
    required String fruitType,
    required String result,
    double confidence = 0,
    int area = 0,
    Uint8List? imageBytes,
  }) async {
    final uri = Uri.parse('${_root()}/api/device/report');
    final req = http.MultipartRequest('POST', uri)
      ..headers.addAll(_deviceHeaders)
      ..fields['fruit_type'] = fruitType
      ..fields['result'] = result
      ..fields['confidence'] = confidence.toStringAsFixed(3)
      ..fields['area'] = '$area';
    if (imageBytes != null && imageBytes.isNotEmpty) {
      req.files.add(http.MultipartFile.fromBytes(
        'image',
        imageBytes,
        filename: 'report.png',
        contentType: http.MediaType('image', 'png'),
      ));
    }
    try {
      final streamed =
          await req.send().timeout(const Duration(seconds: 8));
      final resp = await http.Response.fromStream(streamed);
      return _parseResp(resp);
    } on http.ClientException {
      return (false, '无法连接服务器');
    } catch (_) {
      return (false, '上报超时或网络异常');
    }
  }

  /// 上传当前画面帧（POST /api/device/frame，设备令牌鉴权），覆盖 latest.jpg。
  Future<(bool, String)> uploadFrame(Uint8List imageBytes) async {
    if (imageBytes.isEmpty) return (false, '画面为空');
    final uri = Uri.parse('${_root()}/api/device/frame');
    final req = http.MultipartRequest('POST', uri)
      ..headers.addAll(_deviceHeaders)
      ..files.add(http.MultipartFile.fromBytes(
        'image',
        imageBytes,
        filename: 'frame.png',
        contentType: http.MediaType('image', 'png'),
      ));
    try {
      final streamed =
          await req.send().timeout(const Duration(seconds: 8));
      final resp = await http.Response.fromStream(streamed);
      return _parseResp(resp);
    } on http.ClientException {
      return (false, '无法连接服务器');
    } catch (_) {
      return (false, '推帧超时或网络异常');
    }
  }
}
