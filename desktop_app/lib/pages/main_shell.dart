// -*- coding: utf-8 -*-
/// 主框架：左侧导航 + 右侧内容区。
///
/// 两个模式：
///   - 实时看板（0）：登录后查看统计、实时画面、品种分布、最近记录；
///   - 设备采集（1）：免登录，配置本地摄像头 / 串口并拉起采集脚本上报。
///
/// 底部用户栏：已登录显示用户名与角色，可退出；未登录提供登录入口。
library;

import 'package:flutter/material.dart';

import '../core/session.dart';
import '../core/theme.dart';
import 'dashboard_page.dart';
import 'device_page.dart';

class MainShell extends StatefulWidget {
  const MainShell({super.key, required this.session, this.initialIndex = 0});

  final Session session;

  /// 初始显示的页：0 看板，1 设备采集
  final int initialIndex;

  @override
  State<MainShell> createState() => _MainShellState();
}

class _MainShellState extends State<MainShell> {
  late int _index = widget.initialIndex;

  static const _titles = ['实时看板', '设备采集'];
  static const _icons = [Icons.dashboard_outlined, Icons.videocam_outlined];

  Future<void> _logout() async {
    await widget.session.logout();
    if (mounted) toast(context, '已退出登录');
  }

  @override
  Widget build(BuildContext context) {
    final user = widget.session.user;
    final loggedIn = widget.session.hasSession;

    return Scaffold(
      body: Row(
        children: [
          // 左侧导航栏
          Container(
            width: 220,
            decoration: const BoxDecoration(
              gradient: AppColors.headerGradient,
              borderRadius: BorderRadius.only(
                topRight: Radius.circular(20),
                bottomRight: Radius.circular(20),
              ),
            ),
            child: Column(
              children: [
                // 品牌区
                Padding(
                  padding: const EdgeInsets.fromLTRB(20, 24, 20, 20),
                  child: Row(
                    children: [
                      Container(
                        width: 40,
                        height: 40,
                        decoration: BoxDecoration(
                          color: Colors.white.withValues(alpha: 0.18),
                          shape: BoxShape.circle,
                        ),
                        child: const Icon(Icons.eco_rounded, color: Colors.white, size: 22),
                      ),
                      const SizedBox(width: 12),
                      const Expanded(
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Text('果实分拣', style: TextStyle(color: Colors.white, fontSize: 16, fontWeight: FontWeight.w700)),
                            Text('桌面客户端', style: TextStyle(color: Colors.white70, fontSize: 11)),
                          ],
                        ),
                      ),
                    ],
                  ),
                ),
                // 导航项
                Expanded(
                  child: Column(
                    children: List.generate(_titles.length, (i) {
                      final active = _index == i;
                      return Padding(
                        padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 4),
                        child: InkWell(
                          borderRadius: BorderRadius.circular(12),
                          onTap: () => setState(() => _index = i),
                          child: Container(
                            padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 13),
                            decoration: BoxDecoration(
                              color: active ? Colors.white.withValues(alpha: 0.2) : Colors.transparent,
                              borderRadius: BorderRadius.circular(12),
                            ),
                            child: Row(
                              children: [
                                Icon(_icons[i], color: Colors.white, size: 20),
                                const SizedBox(width: 12),
                                Text(
                                  _titles[i],
                                  style: TextStyle(
                                    color: Colors.white,
                                    fontSize: 14,
                                    fontWeight: active ? FontWeight.w700 : FontWeight.w500,
                                  ),
                                ),
                              ],
                            ),
                          ),
                        ),
                      );
                    }),
                  ),
                ),
                // 底部用户栏
                Padding(
                  padding: const EdgeInsets.all(14),
                  child: loggedIn && user != null
                      ? Column(
                          crossAxisAlignment: CrossAxisAlignment.stretch,
                          children: [
                            Row(
                              children: [
                                CircleAvatar(
                                  radius: 18,
                                  backgroundColor: Colors.white.withValues(alpha: 0.25),
                                  child: Text(
                                    user.username.isNotEmpty ? user.username[0].toUpperCase() : '?',
                                    style: const TextStyle(color: Colors.white, fontWeight: FontWeight.w700),
                                  ),
                                ),
                                const SizedBox(width: 10),
                                Expanded(
                                  child: Column(
                                    crossAxisAlignment: CrossAxisAlignment.start,
                                    children: [
                                      Text(user.username,
                                          maxLines: 1,
                                          overflow: TextOverflow.ellipsis,
                                          style: const TextStyle(color: Colors.white, fontSize: 13, fontWeight: FontWeight.w600)),
                                      Text(user.roleText, style: const TextStyle(color: Colors.white70, fontSize: 11)),
                                    ],
                                  ),
                                ),
                              ],
                            ),
                            const SizedBox(height: 10),
                            OutlinedButton.icon(
                              onPressed: _logout,
                              icon: const Icon(Icons.logout, size: 16),
                              label: const Text('退出登录'),
                              style: OutlinedButton.styleFrom(
                                foregroundColor: Colors.white,
                                side: BorderSide(color: Colors.white.withValues(alpha: 0.4)),
                              ),
                            ),
                          ],
                        )
                      : Container(
                          padding: const EdgeInsets.all(12),
                          decoration: BoxDecoration(
                            color: Colors.white.withValues(alpha: 0.12),
                            borderRadius: BorderRadius.circular(12),
                          ),
                          child: const Row(
                            children: [
                              Icon(Icons.person_outline, color: Colors.white70, size: 18),
                              SizedBox(width: 10),
                              Expanded(
                                child: Text('未登录 · 看板不可用',
                                    style: TextStyle(color: Colors.white70, fontSize: 12)),
                              ),
                            ],
                          ),
                        ),
                ),
              ],
            ),
          ),
          // 右侧内容区
          Expanded(
            child: IndexedStack(
              index: _index,
              children: [
                DashboardPage(
                  session: widget.session,
                  onGoLogin: () => widget.session.clearSession(),
                ),
                DevicePage(session: widget.session),
              ],
            ),
          ),
        ],
      ),
    );
  }
}
