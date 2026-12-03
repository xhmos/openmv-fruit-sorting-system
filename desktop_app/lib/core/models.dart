/// 与后端接口一一对应的数据结构（桌面端精简版）。
///
/// 字段口径以后端 backend/models.py 与 backend/routes/record.py 为准：
///   - 用户：id / username / role / is_active / avatar / create_time
///   - 记录：id / fruit_type / result / confidence / area / img_url / create_time
///   - 统计：summary{today_total,today_good,today_bad,good_rate}
///           trend{labels,total,good,rate}
///           by_type[{name,count}]
library;

/// 把任意后端值安全转成 Map
Map<String, dynamic> asMap(dynamic value) {
  if (value is Map) return Map<String, dynamic>.from(value);
  return <String, dynamic>{};
}

/// 把任意后端值安全转成 Map 列表
List<Map<String, dynamic>> asMapList(dynamic value) {
  if (value is List) {
    return value.whereType<Map>().map((e) => Map<String, dynamic>.from(e)).toList();
  }
  return const [];
}

int asInt(dynamic v, [int fallback = 0]) {
  if (v is int) return v;
  if (v is num) return v.toInt();
  return int.tryParse('$v') ?? fallback;
}

double asDouble(dynamic v, [double fallback = 0]) {
  if (v is num) return v.toDouble();
  return double.tryParse('$v') ?? fallback;
}

/// 当前登录用户信息
class UserInfo {
  const UserInfo({
    required this.id,
    required this.username,
    required this.role,
    required this.isActive,
    required this.avatar,
    required this.createTime,
  });

  final int id;
  final String username;
  final String role;
  final bool isActive;
  final String avatar;
  final String createTime;

  bool get isAdmin => role == 'admin';
  String get roleText => isAdmin ? '管理员' : '操作员';

  factory UserInfo.fromJson(Map<String, dynamic> json) => UserInfo(
        id: asInt(json['id']),
        username: '${json['username'] ?? ''}',
        role: '${json['role'] ?? 'operator'}',
        isActive: json['is_active'] == true,
        avatar: '${json['avatar'] ?? ''}',
        createTime: '${json['create_time'] ?? ''}',
      );

  Map<String, dynamic> toJson() => {
        'id': id,
        'username': username,
        'role': role,
        'is_active': isActive,
        'avatar': avatar,
        'create_time': createTime,
      };
}

/// 单条分拣记录
class SortRecord {
  const SortRecord({
    required this.id,
    required this.fruitType,
    required this.result,
    required this.confidence,
    required this.area,
    required this.imgUrl,
    required this.createTime,
  });

  final int id;
  final String fruitType;
  final String result;
  final double confidence;
  final int area;
  final String imgUrl;
  final String createTime;

  bool get isGood => result == 'good';
  String get resultText => isGood ? '合格' : '剔除';
  int get confidencePercent => (confidence * 100).round();

  factory SortRecord.fromJson(Map<String, dynamic> json) => SortRecord(
        id: asInt(json['id']),
        fruitType: '${json['fruit_type'] ?? ''}',
        result: '${json['result'] ?? ''}',
        confidence: asDouble(json['confidence']),
        area: asInt(json['area']),
        imgUrl: '${json['img_url'] ?? ''}',
        createTime: '${json['create_time'] ?? ''}',
      );
}

/// 品种分布里的一项
class FruitTypeCount {
  const FruitTypeCount({required this.name, required this.count});
  final String name;
  final int count;

  factory FruitTypeCount.fromJson(Map<String, dynamic> json) =>
      FruitTypeCount(name: '${json['name'] ?? ''}', count: asInt(json['count']));
}

/// 看板统计数据（今日汇总 + 趋势 + 品种分布）
class StatsData {
  const StatsData({
    required this.todayTotal,
    required this.todayGood,
    required this.todayBad,
    required this.goodRate,
    required this.labels,
    required this.totalSeries,
    required this.goodSeries,
    required this.byType,
  });

  final int todayTotal;
  final int todayGood;
  final int todayBad;
  final double goodRate;
  final List<String> labels;
  final List<int> totalSeries;
  final List<int> goodSeries;
  final List<FruitTypeCount> byType;

  factory StatsData.fromJson(Map<String, dynamic> json) {
    final summary = asMap(json['summary']);
    final trend = asMap(json['trend']);
    final labels = (trend['labels'] is List)
        ? (trend['labels'] as List).map((e) => '$e').toList()
        : <String>[];
    final total = (trend['total'] is List)
        ? (trend['total'] as List).map((e) => asInt(e)).toList()
        : <int>[];
    final good = (trend['good'] is List)
        ? (trend['good'] as List).map((e) => asInt(e)).toList()
        : <int>[];
    return StatsData(
      todayTotal: asInt(summary['today_total']),
      todayGood: asInt(summary['today_good']),
      todayBad: asInt(summary['today_bad']),
      goodRate: asDouble(summary['good_rate']),
      labels: labels,
      totalSeries: total,
      goodSeries: good,
      byType: asMapList(json['by_type']).map(FruitTypeCount.fromJson).toList(),
    );
  }
}
