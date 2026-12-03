// -*- coding: utf-8 -*-
// 纯 Dart 核心逻辑单元测试：串口协议组帧 / CRC8 / CLASS 映射 / 本地识别。
// 不依赖摄像头、串口等原生插件，可在纯 Dart 环境直接跑。

import 'dart:typed_data';

import 'package:flutter_test/flutter_test.dart';
import 'package:fruit_desktop_client/core/arm_link.dart';
import 'package:fruit_desktop_client/core/detector.dart';

void main() {
  group('CRC8（多项式 0x07，初值 0x00）', () {
    test('空输入校验值为 0', () {
      expect(crc8(const []), 0);
    });

    test('相同输入得到相同结果，结果落在单字节范围', () {
      final data = [0x01, 0x01, 0x08, 0x01, 0x01, 0x50, 0x00, 0x0A, 0x00, 0x14, 0x00];
      final a = crc8(data);
      final b = crc8(data);
      expect(a, b);
      expect(a & 0xFF, a);
    });
  });

  group('二进制定长帧组帧', () {
    test('颜色结果帧：帧头 / 命令字 / 长度 / 帧尾位置正确', () {
      final frame = buildColorFrame('apple', 'good', confidence: 0.8, x: 10, y: 20);
      // 帧头 0xAA 0x55
      expect(frame[0], 0xAA);
      expect(frame[1], 0x55);
      // 命令字 0x01，数据区长度 8
      expect(frame[2], cmdColor);
      expect(frame[3], 8);
      // 帧尾 0x0D 0x0A
      expect(frame[frame.length - 2], 0x0D);
      expect(frame[frame.length - 1], 0x0A);
      // 总长：帧头2 + 命令1 + 长度1 + 数据8 + CRC1 + 帧尾2 = 15
      expect(frame.length, 15);
    });

    test('数据区：品种码 / 结果码 / 置信度 / 坐标小端', () {
      final frame = buildColorFrame('apple', 'good', confidence: 0.8, x: 258, y: 20);
      // 数据区从第 4 字节开始：code=1, result=1, conf=80, 保留=0
      expect(frame[4], colorCode['apple']);
      expect(frame[5], resultCode['good']);
      expect(frame[6], 80);
      expect(frame[7], 0);
      // X=258 -> 小端 [0x02, 0x01]；Y=20 -> [0x14, 0x00]
      expect(frame[8], 0x02);
      expect(frame[9], 0x01);
      expect(frame[10], 0x14);
      expect(frame[11], 0x00);
    });
  });

  group('CLASS 文本回放指令', () {
    test('品种 / 结果映射到动作脚本号', () {
      expect(classMap['apple'], 'CLASS01');
      expect(classMap['banana'], 'CLASS02');
      expect(classMap['good'], 'CLASS01');
      expect(classMap['bad'], 'CLASS02');
    });

    test('合法类别拼出 \\r\\n 结尾指令，非法类别返回 null', () {
      expect(buildClassText('CLASS01'), 'CLASS01\r\n');
      expect(buildClassText('CLASS04'), 'CLASS04\r\n');
      expect(buildClassText('CLASS09'), isNull);
      expect(buildClassText('UNKNOWN'), isNull);
    });
  });

  group('本地识别（纯 Dart HSV）', () {
    test('纯红帧应识别为苹果且判定合格', () {
      const w = 20, h = 20;
      final rgb = Uint8List(w * h * 3);
      for (var i = 0; i < w * h; i++) {
        rgb[i * 3] = 220; // R
        rgb[i * 3 + 1] = 30; // G
        rgb[i * 3 + 2] = 30; // B
      }
      final image = FrameImage(width: w, height: h, rgb: rgb);
      final detector = Detector(minArea: 100);
      final det = detector.detect(image);

      expect(det, isNotNull);
      expect(det!.fruit, 'apple');
      expect(det.result, 'good');
      expect(det.area, greaterThanOrEqualTo(100));
      expect(det.confidence, greaterThanOrEqualTo(0.6));
    });

    test('低于最小面积的色块判为噪声，返回 null', () {
      const w = 8, h = 8;
      final rgb = Uint8List(w * h * 3);
      for (var i = 0; i < w * h; i++) {
        rgb[i * 3] = 220;
        rgb[i * 3 + 1] = 30;
        rgb[i * 3 + 2] = 30;
      }
      final image = FrameImage(width: w, height: h, rgb: rgb);
      final detector = Detector(minArea: 1000);
      expect(detector.detect(image), isNull);
    });
  });
}
