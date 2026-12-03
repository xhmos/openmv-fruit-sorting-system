// -*- coding: utf-8 -*-
/// 桌面端登录页（看板模式入口）。
///
/// 用法：
///   - 填写服务器地址、账号、密码后登录，成功进入主框架的「实时看板」；
///   - 点「跳过」可免登录进入「设备采集」模式（设备端用令牌直连，不需要账号）。
library;

import 'package:flutter/material.dart';

import '../core/auth_client.dart';
import '../core/session.dart';
import '../core/theme.dart';

class LoginPage extends StatefulWidget {
  const LoginPage({super.key, required this.session, this.onSkip});

  final Session session;

  /// 跳过登录，直接进入设备采集模式
  final VoidCallback? onSkip;

  @override
  State<LoginPage> createState() => _LoginPageState();
}

class _LoginPageState extends State<LoginPage> {
  final _formKey = GlobalKey<FormState>();
  final _serverCtrl = TextEditingController();
  final _userCtrl = TextEditingController();
  final _pwdCtrl = TextEditingController();

  bool _loading = false;
  bool _obscure = true;
  String? _error;

  @override
  void initState() {
    super.initState();
    _serverCtrl.text = widget.session.baseUrl;
  }

  @override
  void dispose() {
    _serverCtrl.dispose();
    _userCtrl.dispose();
    _pwdCtrl.dispose();
    super.dispose();
  }

  Future<void> _login() async {
    FocusScope.of(context).unfocus();
    if (!(_formKey.currentState?.validate() ?? false)) return;

    // 先保存服务器地址，再登录
    await widget.session.setBaseUrl(_serverCtrl.text);

    setState(() {
      _loading = true;
      _error = null;
    });
    try {
      await widget.session.login(_userCtrl.text, _pwdCtrl.text);
      if (mounted) toast(context, '登录成功，欢迎回来');
    } on ApiException catch (e) {
      if (mounted) setState(() => _error = e.message);
    } catch (_) {
      if (mounted) setState(() => _error = '登录失败，请稍后重试');
    } finally {
      if (mounted) setState(() => _loading = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      body: Container(
        decoration: const BoxDecoration(gradient: AppColors.headerGradient),
        child: SafeArea(
          child: Center(
            child: SingleChildScrollView(
              padding: const EdgeInsets.all(24),
              child: ConstrainedBox(
                constraints: const BoxConstraints(maxWidth: 420),
                child: Column(
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    // 品牌图标
                    Container(
                      width: 74,
                      height: 74,
                      decoration: BoxDecoration(
                        color: Colors.white.withValues(alpha: 0.18),
                        shape: BoxShape.circle,
                        border: Border.all(color: Colors.white.withValues(alpha: 0.35), width: 1.2),
                      ),
                      child: const Icon(Icons.eco_rounded, color: Colors.white, size: 40),
                    ),
                    const SizedBox(height: 16),
                    const Text(
                      '果实分拣系统',
                      textAlign: TextAlign.center,
                      style: TextStyle(
                        color: Colors.white,
                        fontSize: 26,
                        fontWeight: FontWeight.w700,
                        letterSpacing: 2,
                      ),
                    ),
                    const SizedBox(height: 6),
                    Text(
                      '桌面端 · 实时看板 · 设备采集',
                      textAlign: TextAlign.center,
                      style: TextStyle(
                        color: Colors.white.withValues(alpha: 0.82),
                        fontSize: 13,
                        letterSpacing: 1,
                      ),
                    ),
                    const SizedBox(height: 28),
                    // 登录卡片
                    Container(
                      padding: const EdgeInsets.fromLTRB(22, 24, 22, 20),
                      decoration: BoxDecoration(
                        color: Colors.white,
                        borderRadius: BorderRadius.circular(22),
                        boxShadow: [
                          BoxShadow(
                            color: const Color(0xFF0B1B4D).withValues(alpha: 0.18),
                            blurRadius: 30,
                            offset: const Offset(0, 12),
                          ),
                        ],
                      ),
                      child: Form(
                        key: _formKey,
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.stretch,
                          children: [
                            const Text(
                              '账号登录',
                              style: TextStyle(fontSize: 18, fontWeight: FontWeight.w700, color: AppColors.ink),
                            ),
                            const SizedBox(height: 4),
                            const Text(
                              '使用网页端同一个账号，登录后可查看看板与记录',
                              style: TextStyle(fontSize: 12, color: AppColors.subtle),
                            ),
                            const SizedBox(height: 20),
                            TextFormField(
                              controller: _serverCtrl,
                              decoration: const InputDecoration(
                                labelText: '服务器地址',
                                hintText: 'http://1.15.240.71',
                                prefixIcon: Icon(Icons.dns_outlined),
                              ),
                              validator: (v) {
                                final text = (v ?? '').trim();
                                if (text.isEmpty) return '请输入服务器地址';
                                if (!text.startsWith('http://') && !text.startsWith('https://')) {
                                  return '地址需以 http:// 或 https:// 开头';
                                }
                                return null;
                              },
                            ),
                            const SizedBox(height: 14),
                            TextFormField(
                              controller: _userCtrl,
                              textInputAction: TextInputAction.next,
                              autocorrect: false,
                              decoration: const InputDecoration(
                                labelText: '用户名',
                                hintText: '3~20 位字母、数字或下划线',
                                prefixIcon: Icon(Icons.person_outline),
                              ),
                              validator: (v) {
                                final text = (v ?? '').trim();
                                if (text.isEmpty) return '请输入用户名';
                                if (!RegExp(r'^[A-Za-z0-9_]{3,20}$').hasMatch(text)) {
                                  return '用户名格式不正确';
                                }
                                return null;
                              },
                            ),
                            const SizedBox(height: 14),
                            TextFormField(
                              controller: _pwdCtrl,
                              obscureText: _obscure,
                              textInputAction: TextInputAction.done,
                              onFieldSubmitted: (_) => _login(),
                              decoration: InputDecoration(
                                labelText: '密码',
                                hintText: '6~64 位',
                                prefixIcon: const Icon(Icons.lock_outline),
                                suffixIcon: IconButton(
                                  onPressed: () => setState(() => _obscure = !_obscure),
                                  icon: Icon(_obscure
                                      ? Icons.visibility_off_outlined
                                      : Icons.visibility_outlined),
                                ),
                              ),
                              validator: (v) {
                                final text = v ?? '';
                                if (text.isEmpty) return '请输入密码';
                                if (text.length < 6) return '密码至少 6 位';
                                return null;
                              },
                            ),
                            if (_error != null) ...[
                              const SizedBox(height: 14),
                              Container(
                                padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 10),
                                decoration: BoxDecoration(
                                  color: const Color(0xFFFEF2F2),
                                  borderRadius: BorderRadius.circular(10),
                                  border: Border.all(color: const Color(0xFFFECACA)),
                                ),
                                child: Row(
                                  children: [
                                    const Icon(Icons.error_outline, color: AppColors.bad, size: 18),
                                    const SizedBox(width: 8),
                                    Expanded(
                                      child: Text(
                                        _error!,
                                        style: const TextStyle(color: AppColors.bad, fontSize: 12.5, height: 1.4),
                                      ),
                                    ),
                                  ],
                                ),
                              ),
                            ],
                            const SizedBox(height: 22),
                            FilledButton(
                              onPressed: _loading ? null : _login,
                              child: _loading
                                  ? const SizedBox(
                                      width: 20,
                                      height: 20,
                                      child: CircularProgressIndicator(strokeWidth: 2, color: Colors.white),
                                    )
                                  : const Text('登 录'),
                            ),
                            if (widget.onSkip != null) ...[
                              const SizedBox(height: 10),
                              TextButton(
                                onPressed: _loading ? null : widget.onSkip,
                                child: const Text('跳过，直接进入设备采集'),
                              ),
                            ],
                          ],
                        ),
                      ),
                    ),
                  ],
                ),
              ),
            ),
          ),
        ),
      ),
    );
  }
}
