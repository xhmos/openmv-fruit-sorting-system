// -*- coding: utf-8 -*-
/// 果实分拣系统桌面客户端 —— 应用入口。
///
/// 启动流程：
///   1. 初始化登录态（读取本机保存的服务器地址、令牌、用户）；
///   2. 已登录 → 进入主框架，默认「实时看板」；
///   3. 未登录 → 进入登录页；也可点「跳过」直接进「设备采集」模式（免登录）。
library;

import 'package:flutter/material.dart';

import 'core/session.dart';
import 'core/theme.dart';
import 'pages/login_page.dart';
import 'pages/main_shell.dart';

void main() {
  runApp(const FruitDesktopApp());
}

class FruitDesktopApp extends StatefulWidget {
  const FruitDesktopApp({super.key});

  @override
  State<FruitDesktopApp> createState() => _FruitDesktopAppState();
}

class _FruitDesktopAppState extends State<FruitDesktopApp> {
  final Session _session = Session();
  bool _ready = false;

  /// 用户在登录页点了「跳过」，免登录进入设备采集模式
  bool _skipToDevice = false;

  @override
  void initState() {
    super.initState();
    _session.addListener(_onSessionChanged);
    _session.init().then((_) {
      if (mounted) setState(() => _ready = true);
    });
  }

  @override
  void dispose() {
    _session.removeListener(_onSessionChanged);
    _session.dispose();
    super.dispose();
  }

  void _onSessionChanged() {
    // 令牌失效 / 退出后，回到登录页，不再保留「跳过」状态
    if (!_session.hasSession) _skipToDevice = false;
    if (mounted) setState(() {});
  }

  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      title: '果实分拣桌面客户端',
      debugShowCheckedModeBanner: false,
      theme: buildTheme(),
      home: _ready ? _buildHome() : _buildSplash(),
    );
  }

  Widget _buildSplash() {
    return const Scaffold(
      body: Center(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            CircularProgressIndicator(color: AppColors.primary),
            SizedBox(height: 16),
            Text('正在启动…', style: TextStyle(color: AppColors.subtle)),
          ],
        ),
      ),
    );
  }

  Widget _buildHome() {
    if (_session.hasSession) {
      return MainShell(session: _session, initialIndex: 0);
    }
    if (_skipToDevice) {
      return MainShell(session: _session, initialIndex: 1);
    }
    return LoginPage(
      session: _session,
      onSkip: () => setState(() => _skipToDevice = true),
    );
  }
}
