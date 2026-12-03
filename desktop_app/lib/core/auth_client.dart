// -*- coding: utf-8 -*-
/// 后端鉴权客户端（看板模式用）。
///
/// 与设备端 [ServerClient] 的区别：
///   - 设备端用 X-Device-Token 上报，不走用户登录；
///   - 这里用账号密码换取 JWT，之后所有业务接口都带 `Authorization: Bearer <token>`。
///
/// 已对齐的接口（见 backend/routes/auth.py、record.py、device.py）：
///   POST /api/auth/login      登录，返回 {token, user}
///   GET  /api/auth/me         当前用户
///   GET  /api/record/stats    今日汇总 + 趋势 + 品种分布
///   GET  /api/record/list     分页记录
///   GET  /api/device/latest   最新一条识别记录
///   GET  /uploads/live/latest.jpg  看板最新一帧静态图（无需登录）
library;

import 'dart:async';
import 'dart:convert';
import 'dart:typed_data';

import 'package:http/http.dart' as http;

import 'models.dart';

/// 后端业务错误，[message] 可直接展示给用户
class ApiException implements Exception {
  ApiException(this.message, {this.statusCode});

  final String message;
  final int? statusCode;

  @override
  String toString() => message;
}

class AuthClient {
  AuthClient({required this.baseUrl, this.token, this.onUnauthorized});

  /// 后端地址，例如 http://1.15.240.71
  String baseUrl;

  /// 登录令牌（JWT），为空时不带 Authorization 头
  String? token;

  /// 令牌失效（401）回调，用于界面回到登录页
  void Function()? onUnauthorized;

  final http.Client _http = http.Client();

  /// 把后端相对路径（如 /uploads/xxx.jpg）拼成完整地址
  String absolute(String path) {
    if (path.isEmpty) return '';
    if (path.startsWith('http://') || path.startsWith('https://')) return path;
    final root = baseUrl.trim().replaceAll(RegExp(r'/+$'), '');
    return path.startsWith('/') ? '$root$path' : '$root/$path';
  }

  Uri _uri(String path, [Map<String, dynamic>? query]) {
    final root = baseUrl.trim().replaceAll(RegExp(r'/+$'), '');
    final params = <String, String>{};
    query?.forEach((key, value) {
      if (value == null) return;
      final text = '$value'.trim();
      if (text.isEmpty) return;
      params[key] = text;
    });
    final uri = Uri.parse('$root$path');
    return params.isEmpty ? uri : uri.replace(queryParameters: params);
  }

  Map<String, String> _headers({bool json = false}) => {
        'Accept': 'application/json',
        if (json) 'Content-Type': 'application/json; charset=utf-8',
        if (token != null && token!.isNotEmpty) 'Authorization': 'Bearer $token',
      };

  Future<dynamic> _request(
    String method,
    String path, {
    Map<String, dynamic>? query,
    Object? body,
    Duration timeout = const Duration(seconds: 20),
  }) async {
    final uri = _uri(path, query);
    http.Response response;

    try {
      switch (method) {
        case 'GET':
          response = await _http.get(uri, headers: _headers()).timeout(timeout);
          break;
        case 'POST':
          response = await _http.post(uri,
              headers: _headers(json: true),
              body: body == null ? '{}' : jsonEncode(body));
          break;
        default:
          throw ApiException('不支持的请求方式：$method');
      }
    } on TimeoutException {
      throw ApiException('请求超时，请检查网络或后端是否在线');
    } catch (_) {
      throw ApiException('无法连接服务器，请确认地址正确、后端已启动');
    }

    return _decode(response);
  }

  dynamic _decode(http.Response response) {
    final status = response.statusCode;
    Map<String, dynamic>? payload;
    try {
      final decoded = jsonDecode(utf8.decode(response.bodyBytes));
      if (decoded is Map) payload = Map<String, dynamic>.from(decoded);
    } catch (_) {
      payload = null;
    }

    final msg = '${payload?['msg'] ?? ''}';

    if (status == 401) {
      onUnauthorized?.call();
      throw ApiException(msg.isEmpty ? '登录已过期，请重新登录' : msg, statusCode: status);
    }
    if (payload == null) {
      if (status >= 400) throw ApiException('服务器返回异常（HTTP $status）', statusCode: status);
      throw ApiException('服务器响应格式异常');
    }

    final code = payload['code'];
    if (code is num && code != 0) {
      throw ApiException(msg.isEmpty ? '操作失败' : msg, statusCode: status);
    }
    if (status >= 400) {
      throw ApiException(msg.isEmpty ? '请求失败（HTTP $status）' : msg, statusCode: status);
    }
    return payload['data'];
  }

  // ------------------------------------------------ 认证

  /// 账号密码登录。返回后端 data：{token, user}
  Future<Map<String, dynamic>> login(String username, String password) async {
    final data = await _request(
      'POST',
      '/api/auth/login',
      body: {'username': username.trim(), 'password': password},
      timeout: const Duration(seconds: 15),
    );
    return asMap(data);
  }

  /// 获取当前登录用户
  Future<UserInfo> me() async {
    final data = await _request('GET', '/api/auth/me');
    return UserInfo.fromJson(asMap(data));
  }

  /// 退出登录（JWT 无状态，后端预留黑名单接口；失败不影响本地清理）
  Future<void> logout() async {
    try {
      await _request('POST', '/api/auth/logout');
    } catch (_) {}
  }

  // ------------------------------------------------ 看板数据

  /// 统计汇总。days: 1（24 小时）/ 7 / 30
  Future<StatsData> stats({int days = 1}) async {
    final data = await _request('GET', '/api/record/stats', query: {'days': days});
    return StatsData.fromJson(asMap(data));
  }

  /// 分页记录列表，返回 {items, total, page, pages}
  Future<Map<String, dynamic>> records({int page = 1, int pageSize = 10}) async {
    final data = await _request('GET', '/api/record/list',
        query: {'page': page, 'page_size': pageSize});
    return asMap(data);
  }

  /// 最新一条识别记录；没有时返回 null
  Future<SortRecord?> latestRecord() async {
    final data = await _request('GET', '/api/device/latest');
    final map = asMap(data);
    if (map.isEmpty) return null;
    return SortRecord.fromJson(map);
  }

  /// 拉取看板最新一帧 JPEG；失败或无画面返回 null（静态资源，不带令牌）
  Future<Uint8List?> fetchLatestFrame() async {
    final uri = _uri('/uploads/live/latest.jpg');
    try {
      final resp = await _http.get(uri).timeout(const Duration(seconds: 5));
      if (resp.statusCode == 200 && resp.bodyBytes.isNotEmpty) {
        return resp.bodyBytes;
      }
      return null;
    } catch (_) {
      return null;
    }
  }
}
