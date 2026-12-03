// -*- coding: utf-8 -*-
// 轻量单元测试：校验配置模型的默认值与序列化 / 反序列化一致。
// 不依赖 shared_preferences 平台通道，可在纯 Dart 环境跑。

import 'package:flutter_test/flutter_test.dart';
import 'package:fruit_desktop_client/core/app_config.dart';

void main() {
  test('默认配置字段回退正确', () {
    final c = AppConfig.defaults();
    expect(c.serverUrl, 'http://1.15.240.71');
    expect(c.reportEvery, 5);
    expect(c.minArea, 300);
    expect(c.dryRun, false);
  });

  test('toMap / fromMap 往返一致', () {
    final c = AppConfig.defaults()
      ..serverUrl = 'http://1.2.3.4:5000'
      ..deviceToken = 'abc'
      ..cameraIndex = '1'
      ..armPort = 'COM7'
      ..interval = 0.8
      ..reportEvery = 3
      ..minArea = 400
      ..dryRun = true;

    final restored = AppConfig.fromMap(c.toMap());
    expect(restored.serverUrl, c.serverUrl);
    expect(restored.deviceToken, c.deviceToken);
    expect(restored.cameraIndex, c.cameraIndex);
    expect(restored.armPort, c.armPort);
    expect(restored.interval, c.interval);
    expect(restored.reportEvery, c.reportEvery);
    expect(restored.minArea, c.minArea);
    expect(restored.dryRun, c.dryRun);
  });
}
