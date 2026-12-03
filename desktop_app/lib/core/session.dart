// -*- coding: utf-8 -*-
/// 全局登录态：服务器地址、JWT 令牌、当前用户。
///
/// 用 [ChangeNotifier] 暴露给界面：登录成功 / 退出 / 401 失效后通知刷新。
/// 配置落到本机 shared_preferences，下次打开自动回填。
library;

import 'dart:convert';

import 'package:flutter/foundation.dart';
import 'package:shared_preferences/shared_preferences.dart';

import 'auth_client.dart';
import 'models.dart';

class Session extends ChangeNotifier {
  /// 首次打开预填的服务器公网入口（80 端口经 Nginx 反代到后端）
  static const defaultBaseUrl = 'http://1.15.240.71';

  static const _keyBaseUrl = 'desktop.session.base_url';
  static const _keyToken = 'desktop.session.token';
  static const _keyUser = 'desktop.session.user';

  late AuthClient api;

  String baseUrl = defaultBaseUrl;
  String? token;
  UserInfo? user;

  bool get hasSession => (token ?? '').isNotEmpty;

  Future<void> init() async {
    final prefs = await SharedPreferences.getInstance();
    baseUrl = (prefs.getString(_keyBaseUrl) ?? '').trim();
    if (baseUrl.isEmpty) baseUrl = defaultBaseUrl;
    token = prefs.getString(_keyToken);
    user = _decodeUser(prefs.getString(_keyUser));

    api = AuthClient(
      baseUrl: baseUrl,
      token: token,
      onUnauthorized: _handleUnauthorized,
    );
    notifyListeners();

    // 有本地令牌时，顺手拉一次当前用户；网络不通或令牌失效再清会话
    if (hasSession) {
      try {
        user = await api.me();
        await _saveUser(user);
      } on ApiException catch (e) {
        if (e.statusCode == 401) await clearSession();
      } catch (_) {}
      notifyListeners();
    }
  }

  UserInfo? _decodeUser(String? raw) {
    if (raw == null || raw.isEmpty) return null;
    try {
      final json = jsonDecode(raw);
      if (json is Map) return UserInfo.fromJson(Map<String, dynamic>.from(json));
    } catch (_) {}
    return null;
  }

  Future<void> _saveUser(UserInfo? value) async {
    final prefs = await SharedPreferences.getInstance();
    if (value == null) {
      await prefs.remove(_keyUser);
    } else {
      await prefs.setString(_keyUser, jsonEncode(value.toJson()));
    }
  }

  /// 切换服务器地址；换地址后旧令牌作废，需要重新登录
  Future<void> setBaseUrl(String value) async {
    var url = value.trim();
    if (url.isEmpty) return;
    if (!url.startsWith('http://') && !url.startsWith('https://')) {
      url = 'http://$url';
    }
    url = url.replaceAll(RegExp(r'/+$'), '');

    final changed = url != baseUrl;
    baseUrl = url;
    api.baseUrl = url;

    final prefs = await SharedPreferences.getInstance();
    await prefs.setString(_keyBaseUrl, url);

    if (changed && hasSession) await clearSession(silent: true);
    notifyListeners();
  }

  /// 账号密码登录，成功后保存令牌与用户信息
  Future<void> login(String username, String password) async {
    final data = await api.login(username, password);
    final newToken = '${data['token'] ?? ''}';
    if (newToken.isEmpty) throw ApiException('登录失败：服务器未返回令牌');

    token = newToken;
    api.token = newToken;
    user = UserInfo.fromJson(asMap(data['user']));

    final prefs = await SharedPreferences.getInstance();
    await prefs.setString(_keyToken, newToken);
    await _saveUser(user);
    notifyListeners();
  }

  /// 清掉本地会话（令牌、用户缓存）
  Future<void> clearSession({bool silent = false}) async {
    token = null;
    user = null;
    api.token = null;

    final prefs = await SharedPreferences.getInstance();
    await prefs.remove(_keyToken);
    await prefs.remove(_keyUser);

    notifyListeners();
    if (!silent) onSessionEnd?.call();
  }

  /// 退出登录：先告知后端，再清本地
  Future<void> logout() async {
    await api.logout();
    await clearSession();
  }

  /// 外部可挂的会话结束回调（预留）
  void Function()? onSessionEnd;

  void _handleUnauthorized() {
    if (!hasSession) return;
    clearSession();
  }
}
