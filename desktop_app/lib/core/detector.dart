// -*- coding: utf-8 -*-
/// 本地识别核心（纯 Dart 移植自 pc_camera_device.py 的 HSV 阈值找色块）。
///
/// 不依赖 OpenCV 原生库：摄像头帧转成统一的 [FrameImage]（RGB 紧凑排布）后，
/// 在 Dart 里做 RGB→HSV、阈值掩码、色块统计与 good/bad 判定。
///
/// 识别口径与原 Python 脚本保持一致：
///   - 每个品种一段或多段 HSV 阈值（红色在 H 上跨 0，所以拆两段）；
///   - 取命中像素最多、且面积不低于 minArea 的色块；
///   - 置信度用「填充率」近似：命中像素数 / 外接矩形面积，越接近 1 形状越规整；
///   - 置信度 >= 0.6 判合格 good，否则判不合格 bad。
library;

import 'dart:typed_data';

/// 一帧统一图像：RGB 紧凑排布（每像素 3 字节 R,G,B）
class FrameImage {
  FrameImage({required this.width, required this.height, required this.rgb});

  final int width;
  final int height;

  /// 长度 = width * height * 3，顺序 R,G,B
  final Uint8List rgb;

  /// 取某像素的 R/G/B（越界返回 0）
  int _r(int x, int y) {
    if (x < 0 || y < 0 || x >= width || y >= height) return 0;
    return rgb[(y * width + x) * 3];
  }

  int _g(int x, int y) {
    if (x < 0 || y < 0 || x >= width || y >= height) return 0;
    return rgb[(y * width + x) * 3 + 1];
  }

  int _b(int x, int y) {
    if (x < 0 || y < 0 || x >= width || y >= height) return 0;
    return rgb[(y * width + x) * 3 + 2];
  }
}

/// HSV 一段阈值：H 0~179，S/V 0~255
class HsvRange {
  const HsvRange(this.lo, this.hi);
  final List<int> lo; // [hMin, sMin, vMin]
  final List<int> hi; // [hMax, sMax, vMax]
}

/// 单个品种的阈值配置
class FruitThreshold {
  const FruitThreshold({required this.name, required this.ranges, this.label});
  final String name;
  final List<HsvRange> ranges;
  final String? label;
}

/// 识别结果
class Detection {
  const Detection({
    required this.fruit,
    required this.area,
    required this.x,
    required this.y,
    required this.w,
    required this.h,
    required this.cx,
    required this.cy,
    required this.confidence,
    required this.result,
  });

  final String fruit;
  final int area;
  final int x;
  final int y;
  final int w;
  final int h;
  final int cx;
  final int cy;
  final double confidence;
  final String result; // good / bad

  String get fruitLabel =>
      _fruitLabels[fruit] ?? fruit;

  static const _fruitLabels = {
    'apple': '苹果',
    'lemon': '柠檬',
    'mango': '芒果',
    'peach': '桃子',
    'pear': '梨',
  };
}

/// RGB(0~255) 转 HSV；返回 H 0~179、S/V 0~255
List<int> rgbToHsv(int r, int g, int b) {
  final rf = r / 255.0, gf = g / 255.0, bf = b / 255.0;
  final maxV = [rf, gf, bf].reduce((a, b) => a > b ? a : b);
  final minV = [rf, gf, bf].reduce((a, b) => a < b ? a : b);
  final delta = maxV - minV;

  double h;
  if (delta == 0) {
    h = 0;
  } else if (maxV == rf) {
    h = 60 * (((gf - bf) / delta) % 6);
  } else if (maxV == gf) {
    h = 60 * ((bf - rf) / delta + 2);
  } else {
    h = 60 * ((rf - gf) / delta + 4);
  }
  if (h < 0) h += 360;

  final s = maxV == 0 ? 0 : (delta / maxV * 255).round();
  final v = (maxV * 255).round();
  return [h ~/ 2, s, v]; // H 归一到 0~179
}

bool _inRange(List<int> hsv, HsvRange range) {
  final h = hsv[0], s = hsv[1], v = hsv[2];
  return h >= range.lo[0] && h <= range.hi[0] &&
      s >= range.lo[1] && s <= range.hi[1] &&
      v >= range.lo[2] && v <= range.hi[2];
}

/// 阈值预设（演示经验值，实拍需按光照微调；与 pc_camera_device.py 一致）
const List<FruitThreshold> defaultFruits = [
  FruitThreshold(
    name: 'apple',
    label: '苹果',
    ranges: [
      HsvRange([0, 80, 60], [10, 255, 255]),
      HsvRange([160, 80, 60], [179, 255, 255]),
    ],
  ),
  FruitThreshold(
    name: 'lemon',
    label: '柠檬',
    ranges: [HsvRange([20, 100, 80], [35, 255, 255])],
  ),
  FruitThreshold(
    name: 'mango',
    label: '芒果',
    ranges: [HsvRange([15, 90, 80], [30, 255, 255])],
  ),
  FruitThreshold(
    name: 'peach',
    label: '桃子',
    ranges: [HsvRange([10, 80, 60], [20, 255, 255])],
  ),
  FruitThreshold(
    name: 'pear',
    label: '梨',
    ranges: [HsvRange([35, 40, 80], [85, 255, 255])],
  ),
];

class Detector {
  Detector({this.fruits = defaultFruits, this.minArea = 300, this.goodAt = 0.6});

  /// 品种阈值表
  final List<FruitThreshold> fruits;

  /// 最小色块面积（像素），低于它当作噪声
  final int minArea;

  /// 置信度达到该值判合格
  final double goodAt;

  /// 在一帧里找面积最大的命中色块；没有达标色块返回 null
  Detection? detect(FrameImage image) {
    Detection? best;

    for (final fruit in fruits) {
      var count = 0;
      var sumX = 0, sumY = 0;
      var minX = image.width, maxX = -1;
      var minY = image.height, maxY = -1;

      for (var y = 0; y < image.height; y++) {
        for (var x = 0; x < image.width; x++) {
          final hsv = rgbToHsv(image._r(x, y), image._g(x, y), image._b(x, y));
          final hit = fruit.ranges.any((r) => _inRange(hsv, r));
          if (!hit) continue;
          count++;
          sumX += x;
          sumY += y;
          if (x < minX) minX = x;
          if (x > maxX) maxX = x;
          if (y < minY) minY = y;
          if (y > maxY) maxY = y;
        }
      }

      if (count < minArea) continue;

      final w = maxX - minX + 1;
      final h = maxY - minY + 1;
      final boxArea = w * h;
      final fill = boxArea == 0 ? 0.0 : count / boxArea;
      final confidence = fill.clamp(0.05, 0.99).toDouble();
      final cx = (sumX / count).round();
      final cy = (sumY / count).round();

      if (best == null || count > best.area) {
        best = Detection(
          fruit: fruit.name,
          area: count,
          x: minX,
          y: minY,
          w: w,
          h: h,
          cx: cx,
          cy: cy,
          confidence: confidence,
          result: confidence >= goodAt ? 'good' : 'bad',
        );
      }
    }
    return best;
  }
}
