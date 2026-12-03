// -*- coding: utf-8 -*-
/// 看板模式页面（登录后可见）。
///
/// 数据全部来自后端，定时轮询刷新：
///   - 顶部四张统计卡片：今日总数 / 合格 / 剔除 / 良品率（GET /api/record/stats）
///   - 左侧实时最新帧（GET /uploads/live/latest.jpg）+ 品种分布
///   - 右侧最近记录列表（GET /api/record/list）
///
/// 未登录时显示引导提示，不请求需要鉴权的接口。
library;

import 'dart:async';
import 'dart:typed_data';

import 'package:flutter/material.dart';

import '../core/auth_client.dart';
import '../core/models.dart';
import '../core/session.dart';
import '../core/theme.dart';

class DashboardPage extends StatefulWidget {
  const DashboardPage({super.key, required this.session, this.onGoLogin});

  final Session session;

  /// 未登录时引导回到登录页
  final VoidCallback? onGoLogin;

  @override
  State<DashboardPage> createState() => _DashboardPageState();
}

class _DashboardPageState extends State<DashboardPage> {
  StatsData? _stats;
  List<SortRecord> _records = [];
  Uint8List? _frame;
  String? _error;
  bool _loading = true;
  Timer? _timer;

  @override
  void initState() {
    super.initState();
    _refreshAll();
    // 每 5 秒静默刷新一次看板数据
    _timer = Timer.periodic(const Duration(seconds: 5), (_) => _refreshAll(silent: true));
  }

  @override
  void dispose() {
    _timer?.cancel();
    super.dispose();
  }

  Future<void> _refreshAll({bool silent = false}) async {
    if (!widget.session.hasSession) {
      if (mounted) setState(() => _loading = false);
      return;
    }
    if (!silent) setState(() => _loading = true);
    try {
      final results = await Future.wait([
        widget.session.api.stats(days: 1),
        widget.session.api.records(page: 1, pageSize: 10),
        widget.session.api.fetchLatestFrame(),
      ]);
      if (!mounted) return;
      final stats = results[0] as StatsData;
      final recordMap = results[1] as Map<String, dynamic>;
      final frame = results[2] as Uint8List?;
      setState(() {
        _stats = stats;
        _records = asMapList(recordMap['items']).map(SortRecord.fromJson).toList();
        _frame = frame;
        _error = null;
        _loading = false;
      });
    } on ApiException catch (e) {
      if (!mounted) return;
      setState(() {
        _error = silent ? _error : e.message;
        _loading = false;
      });
    } catch (_) {
      if (!mounted) return;
      setState(() {
        _error = silent ? _error : '获取看板数据失败';
        _loading = false;
      });
    }
  }

  @override
  Widget build(BuildContext context) {
    if (!widget.session.hasSession) {
      return _buildNeedLogin();
    }
    final stats = _stats;
    return Padding(
      padding: const EdgeInsets.all(20),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          _buildSummaryRow(stats),
          if (_error != null) ...[
            const SizedBox(height: 14),
            _buildErrorCard(),
          ],
          const SizedBox(height: 16),
          Expanded(
            child: Row(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                // 左栏：实时画面 + 品种分布
                Expanded(
                  flex: 3,
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.stretch,
                    children: [
                      Expanded(flex: 3, child: _buildLiveCard()),
                      const SizedBox(height: 16),
                      Expanded(flex: 2, child: _buildTypeCard(stats)),
                    ],
                  ),
                ),
                const SizedBox(width: 16),
                // 右栏：最近记录
                Expanded(flex: 2, child: _buildRecordsCard()),
              ],
            ),
          ),
        ],
      ),
    );
  }

  // ------------------------------------------------ 顶部统计卡片

  Widget _buildSummaryRow(StatsData? stats) {
    final total = stats?.todayTotal ?? 0;
    final good = stats?.todayGood ?? 0;
    final bad = stats?.todayBad ?? 0;
    final rate = stats?.goodRate ?? 0;

    return Row(
      children: [
        _SummaryCard(
          icon: Icons.inventory_2_outlined,
          label: '今日总数',
          value: '$total',
          unit: '颗',
          color: AppColors.primary,
        ),
        const SizedBox(width: 14),
        _SummaryCard(
          icon: Icons.check_circle_outline,
          label: '合格',
          value: '$good',
          unit: '颗',
          color: AppColors.good,
        ),
        const SizedBox(width: 14),
        _SummaryCard(
          icon: Icons.cancel_outlined,
          label: '剔除',
          value: '$bad',
          unit: '颗',
          color: AppColors.bad,
        ),
        const SizedBox(width: 14),
        _SummaryCard(
          icon: Icons.speed_outlined,
          label: '良品率',
          value: rate.toStringAsFixed(1),
          unit: '%',
          color: AppColors.accent,
        ),
      ],
    );
  }

  // ------------------------------------------------ 实时画面

  Widget _buildLiveCard() {
    return AppCard(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          SectionTitle(
            title: '实时画面',
            trailing: _loading
                ? const SizedBox(
                    width: 14,
                    height: 14,
                    child: CircularProgressIndicator(strokeWidth: 2, color: AppColors.primary),
                  )
                : IconButton(
                    onPressed: () => _refreshAll(),
                    icon: const Icon(Icons.refresh, size: 18),
                    tooltip: '刷新',
                  ),
          ),
          Expanded(
            child: ClipRRect(
              borderRadius: BorderRadius.circular(12),
              child: _frame == null
                  ? Container(
                      color: const Color(0xFFF1F5F9),
                      child: const EmptyHint(text: '暂无画面，等待设备上传最新一帧'),
                    )
                  : Image.memory(_frame!, fit: BoxFit.contain),
            ),
          ),
        ],
      ),
    );
  }

  // ------------------------------------------------ 品种分布

  Widget _buildTypeCard(StatsData? stats) {
    final items = stats?.byType ?? const <FruitTypeCount>[];
    var maxCount = 1;
    for (final item in items) {
      if (item.count > maxCount) maxCount = item.count;
    }

    return AppCard(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          const SectionTitle(title: '品种分布', subtitle: '今日累计'),
          if (items.isEmpty)
            const EmptyHint(text: '今天还没有分拣记录', icon: Icons.eco_outlined)
          else
            Expanded(
              child: ListView(
                children: items.map((item) {
                  return Padding(
                    padding: const EdgeInsets.only(bottom: 12),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Row(
                          children: [
                            Expanded(
                              child: Text(
                                item.name.isEmpty ? '未知品种' : item.name,
                                style: const TextStyle(fontSize: 13, fontWeight: FontWeight.w600, color: AppColors.ink),
                              ),
                            ),
                            Text('${item.count} 颗', style: const TextStyle(fontSize: 12, color: AppColors.subtle)),
                          ],
                        ),
                        const SizedBox(height: 6),
                        ClipRRect(
                          borderRadius: BorderRadius.circular(6),
                          child: LinearProgressIndicator(
                            value: item.count / maxCount,
                            minHeight: 6,
                            backgroundColor: const Color(0xFFEFF4FB),
                            valueColor: const AlwaysStoppedAnimation(AppColors.accent),
                          ),
                        ),
                      ],
                    ),
                  );
                }).toList(),
              ),
            ),
        ],
      ),
    );
  }

  // ------------------------------------------------ 最近记录

  Widget _buildRecordsCard() {
    return AppCard(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          const SectionTitle(title: '最近记录', subtitle: '最新 10 条'),
          Expanded(
            child: _records.isEmpty
                ? const EmptyHint(text: '还没有分拣记录', icon: Icons.receipt_long_outlined)
                : ListView.separated(
                    itemCount: _records.length,
                    separatorBuilder: (_, _) => const Divider(height: 16),
                    itemBuilder: (context, i) => _recordTile(_records[i]),
                  ),
          ),
        ],
      ),
    );
  }

  Widget _recordTile(SortRecord record) {
    final color = record.isGood ? AppColors.good : AppColors.bad;
    final imgUrl = widget.session.api.absolute(record.imgUrl);
    return Row(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        ClipRRect(
          borderRadius: BorderRadius.circular(10),
          child: SizedBox(
            width: 56,
            height: 56,
            child: imgUrl.isEmpty
                ? Container(
                    color: const Color(0xFFF1F5F9),
                    child: const Icon(Icons.image_outlined, color: AppColors.subtle, size: 22),
                  )
                : Image.network(
                    imgUrl,
                    fit: BoxFit.cover,
                    errorBuilder: (_, _, _) => Container(
                      color: const Color(0xFFF1F5F9),
                      child: const Icon(Icons.broken_image_outlined, color: AppColors.subtle, size: 22),
                    ),
                  ),
          ),
        ),
        const SizedBox(width: 12),
        Expanded(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Row(
                children: [
                  Expanded(
                    child: Text(
                      record.fruitType.isEmpty ? '未知品种' : record.fruitType,
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                      style: const TextStyle(fontSize: 14, fontWeight: FontWeight.w700, color: AppColors.ink),
                    ),
                  ),
                  Container(
                    padding: const EdgeInsets.symmetric(horizontal: 9, vertical: 3),
                    decoration: BoxDecoration(
                      color: color.withValues(alpha: 0.1),
                      borderRadius: BorderRadius.circular(20),
                    ),
                    child: Text(
                      record.resultText,
                      style: TextStyle(fontSize: 11, color: color, fontWeight: FontWeight.w600),
                    ),
                  ),
                ],
              ),
              const SizedBox(height: 5),
              Text(
                '置信度 ${record.confidencePercent}% · 面积 ${record.area} px',
                style: const TextStyle(fontSize: 11.5, color: AppColors.subtle),
              ),
              const SizedBox(height: 3),
              Text(
                record.createTime,
                style: const TextStyle(fontSize: 11, color: AppColors.subtle),
              ),
            ],
          ),
        ),
      ],
    );
  }

  // ------------------------------------------------ 错误 / 未登录

  Widget _buildErrorCard() {
    return Container(
      padding: const EdgeInsets.all(14),
      decoration: BoxDecoration(
        color: const Color(0xFFFEF2F2),
        borderRadius: BorderRadius.circular(14),
        border: Border.all(color: const Color(0xFFFECACA)),
      ),
      child: Row(
        children: [
          const Icon(Icons.cloud_off_outlined, color: AppColors.bad, size: 20),
          const SizedBox(width: 10),
          Expanded(child: Text(_error!, style: const TextStyle(color: AppColors.bad, fontSize: 12.5, height: 1.4))),
          TextButton(onPressed: () => _refreshAll(), child: const Text('重试')),
        ],
      ),
    );
  }

  Widget _buildNeedLogin() {
    return Center(
      child: AppCard(
        padding: const EdgeInsets.all(32),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            const Icon(Icons.lock_outline, size: 48, color: AppColors.subtle),
            const SizedBox(height: 14),
            const Text('看板需要登录后查看', style: TextStyle(fontSize: 16, fontWeight: FontWeight.w700, color: AppColors.ink)),
            const SizedBox(height: 6),
            const Text('使用网页端同一账号登录，即可查看统计、画面与记录', style: TextStyle(fontSize: 12.5, color: AppColors.subtle)),
            const SizedBox(height: 20),
            FilledButton(
              onPressed: widget.onGoLogin,
              child: const Text('去登录'),
            ),
          ],
        ),
      ),
    );
  }
}

/// 顶部单张统计卡片
class _SummaryCard extends StatelessWidget {
  const _SummaryCard({
    required this.icon,
    required this.label,
    required this.value,
    required this.unit,
    required this.color,
  });

  final IconData icon;
  final String label;
  final String value;
  final String unit;
  final Color color;

  @override
  Widget build(BuildContext context) {
    return Expanded(
      child: AppCard(
        child: Row(
          children: [
            Container(
              width: 44,
              height: 44,
              decoration: BoxDecoration(
                color: color.withValues(alpha: 0.1),
                borderRadius: BorderRadius.circular(12),
              ),
              child: Icon(icon, color: color, size: 22),
            ),
            const SizedBox(width: 14),
            Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(label, style: const TextStyle(fontSize: 12, color: AppColors.subtle)),
                const SizedBox(height: 4),
                Row(
                  crossAxisAlignment: CrossAxisAlignment.end,
                  children: [
                    Text(
                      value,
                      style: const TextStyle(fontSize: 24, fontWeight: FontWeight.w800, color: AppColors.ink, height: 1.0),
                    ),
                    const SizedBox(width: 4),
                    Padding(
                      padding: const EdgeInsets.only(bottom: 3),
                      child: Text(unit, style: const TextStyle(fontSize: 11, color: AppColors.subtle)),
                    ),
                  ],
                ),
              ],
            ),
          ],
        ),
      ),
    );
  }
}
