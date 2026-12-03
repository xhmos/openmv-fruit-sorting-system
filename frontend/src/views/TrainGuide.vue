<template>
  <div class="train-guide">
    <!-- 顶部说明：为什么服务器上不能直接训练 -->
    <el-alert
      type="warning"
      show-icon
      :closable="false"
      class="tip"
      title="模型训练需要在本机完成，云服务器容器内不直接训练"
    >
      <div class="tip-body">
        网页后端运行在云服务器的 Docker 容器里，镜像只包含 Web 服务依赖，<b>没有安装 TensorFlow</b>，
        也没有训练脚本、样本和模型目录；因此「参数配置」页里的上传样本、划分、训练、转 TFLite 按钮在服务器上不可用，这是正常现象。
        神经网络训练请在一台装好训练环境的本机（Windows）按下面步骤完成，训练好的 <code>.tflite</code> 再拷回 OpenMV 板端。
      </div>
    </el-alert>

    <!-- 链路总览 -->
    <el-card shadow="never" class="card">
      <template #header>
        <div class="head">
          <span class="head-title">训练链路总览</span>
          <span class="head-sub">采集样本 → 划分数据集 → 训练 CNN → PC 验证 → 转 TFLite 量化 → 部署板端</span>
        </div>
      </template>
      <div class="flow">
        <div v-for="(s, i) in steps" :key="i" class="flow-item">
          <span class="flow-no">{{ i + 1 }}</span>
          <span class="flow-name">{{ s }}</span>
        </div>
      </div>
      <div class="note">
        对应脚本都在项目 <code>train/</code> 目录；训练运行在独立的 <code>train_env</code> 虚拟环境里，
        与后端 <code>backend/venv</code> 互相独立，后端代码不会 import TensorFlow。
      </div>
    </el-card>

    <!-- 前置条件 -->
    <el-card shadow="never" class="card">
      <template #header>
        <div class="head">
          <span class="head-title">前置条件</span>
        </div>
      </template>
      <ul class="check-list">
        <li><b>Python 3.12</b>（与训练环境版本一致；TensorFlow 2.21 对 Python 版本有要求，3.13 可能装不上）。</li>
        <li>已创建独立虚拟环境 <code>train_env</code>，装好 TensorFlow 2.21、Keras、scikit-learn、Pillow、OpenCV、Matplotlib、numpy/scipy。</li>
        <li>样本至少 <b>2 个类别</b>，每类建议 <b>50 张以上</b>，总数建议 <b>≥ 200 张</b>；类别清单在 <code>train/classes.txt</code>。</li>
        <li>板端硬件：只有 <b>H7 Plus / RT1062（32MB SDRAM）</b> 能跑神经网络模型；标准 H7 仅 1MB SRAM，加载会报 <code>MemoryError</code>。</li>
      </ul>
    </el-card>

    <!-- 第一步：搭建训练环境 -->
    <el-card shadow="never" class="card">
      <div class="block-title">第一步 · 搭建训练环境（仅首次需要）</div>
      <p class="note">在项目根目录打开终端，创建 <code>train_env</code> 并安装训练依赖：</p>
      <pre class="code"><code>python -m venv train_env
train_env\Scripts\pip install tensorflow==2.21.0 scikit-learn pillow opencv-python matplotlib numpy scipy</code></pre>
      <p class="note">
        之后所有训练命令都用 <code>train_env\Scripts\python.exe</code> 这个解释器调用，不要用后端 <code>backend\venv</code> 的 Python。
      </p>
    </el-card>

    <!-- 第二步：配置类别 -->
    <el-card shadow="never" class="card">
      <div class="block-title">第二步 · 配置类别清单</div>
      <p class="note">
        打开 <code>train/classes.txt</code>，每行一个类别名（小写字母开头，字母/数字/下划线），顺序就是训练标签和板端 <code>labels.txt</code> 的顺序。
        默认三类：<code>apple</code>、<code>orange</code>、<code>banana</code>。要新增类别，先改这个文件再采集。
      </p>
      <pre class="code"><code>apple
orange
banana</code></pre>
    </el-card>

    <!-- 第三步：采集样本 -->
    <el-card shadow="never" class="card">
      <div class="block-title">第三步 · 采集训练样本</div>
      <p class="note">样本统一缩放到 <b>320×240</b> JPEG，落到 <code>dataset/raw/&lt;类别名&gt;/</code> 目录。两种采集方式：</p>

      <div class="sub-title">方式 A：本机摄像头采集</div>
      <pre class="code"><code># 摄像头 0，每类采集 60 张，320×240
train_env\Scripts\python.exe train\collect_dataset.py --camera 0 --per-class 60 --width 320 --height 240</code></pre>

      <div class="sub-title">方式 B：导入已有的图片文件夹</div>
      <pre class="code"><code># 源目录里按类别建子文件夹，子目录名就是类别名
train_env\Scripts\python.exe train\collect_dataset.py --source import --from D:\photos

# 如果源目录是平铺的图片，用 --class 指定归属类别
train_env\Scripts\python.exe train\collect_dataset.py --source import --from D:\photos --class apple</code></pre>

      <table class="param-table">
        <thead>
          <tr><th>参数</th><th>含义</th><th>默认 / 取值</th></tr>
        </thead>
        <tbody>
          <tr><td><code>--source</code></td><td>采集来源</td><td><code>pc</code> 摄像头 / <code>import</code> 导入文件夹</td></tr>
          <tr><td><code>--camera</code></td><td>摄像头编号</td><td>默认 0；打不开就换 1、2 逐个试</td></tr>
          <tr><td><code>--width</code> / <code>--height</code></td><td>保存尺寸</td><td>默认 320 × 240</td></tr>
          <tr><td><code>--per-class</code></td><td>每类目标张数</td><td>默认 50</td></tr>
          <tr><td><code>--from</code></td><td>导入模式的源目录</td><td>仅 <code>import</code> 时使用</td></tr>
          <tr><td><code>--class</code></td><td>平铺图片的归属类别</td><td>必须是 classes.txt 里已有的类别</td></tr>
        </tbody>
      </table>

      <p class="note">采集要点：多角度、多光照、背景尽量贴近现场分拣环境；剔除模糊、反光严重和混入其它类别的图片；各类别数量尽量均衡。</p>
    </el-card>

    <!-- 第四步：划分数据集 -->
    <el-card shadow="never" class="card">
      <div class="block-title">第四步 · 划分数据集（7 : 2 : 1）</div>
      <pre class="code"><code>train_env\Scripts\python.exe train\split_dataset.py --clean --seed 42</code></pre>
      <p class="note">
        按 <b>训练 70% / 验证 20% / 测试 10%</b> 划分，输出到 <code>dataset/split/train|val|test/&lt;类别&gt;/</code>，
        并写一份 <code>manifest.json</code>。固定随机种子 <code>42</code> 保证每次重划结果一致，准确率才可比。
      </p>
      <table class="param-table">
        <thead>
          <tr><th>参数</th><th>含义</th><th>默认 / 取值</th></tr>
        </thead>
        <tbody>
          <tr><td><code>--train</code> / <code>--val</code> / <code>--test</code></td><td>划分比例</td><td>默认 0.7 / 0.2 / 0.1，三者和必须为 1</td></tr>
          <tr><td><code>--seed</code></td><td>随机种子</td><td>默认 42</td></tr>
          <tr><td><code>--clean</code></td><td>划分前清空旧的 split 目录</td><td>加了该参数即生效</td></tr>
        </tbody>
      </table>
    </el-card>

    <!-- 第五步：训练 -->
    <el-card shadow="never" class="card">
      <div class="block-title">第五步 · 训练 CNN 模型</div>
      <pre class="code"><code>train_env\Scripts\python.exe train\train_cnn.py --epochs 30 --img-size 96 --batch 32 --lr 1e-3 --arch simple</code></pre>
      <table class="param-table">
        <thead>
          <tr><th>参数</th><th>含义</th><th>默认 / 取值范围</th></tr>
        </thead>
        <tbody>
          <tr><td><code>--epochs</code></td><td>训练轮数</td><td>默认 30，范围 1 ~ 200</td></tr>
          <tr><td><code>--img-size</code></td><td>模型输入边长（正方形）</td><td>默认 96，可选 32/48/64/96/128/160</td></tr>
          <tr><td><code>--batch</code></td><td>批大小</td><td>默认 32，范围 1 ~ 128</td></tr>
          <tr><td><code>--lr</code></td><td>学习率</td><td>默认 1e-3</td></tr>
          <tr><td><code>--arch</code></td><td>网络结构</td><td><code>simple</code> 自建轻量 CNN（小）/ <code>mobilenet</code></td></tr>
          <tr><td><code>--dropout</code> / <code>--l2</code></td><td>正则化系数</td><td>默认 0.3 / 1e-4，防过拟合</td></tr>
        </tbody>
      </table>
      <p class="note">
        产物：<code>models/fruit_cnn.keras</code>（训练好的模型）、<code>models/metrics.json</code>（测试集准确率、混淆矩阵、每类指标、单张推理耗时）。
        准确率偏低时：增加 <code>--epochs</code> 到 50、把 <code>--lr</code> 降到 0.0005，并补样本、清理混类图片。
      </p>
    </el-card>

    <!-- 第六步：PC 验证 -->
    <el-card shadow="never" class="card">
      <div class="block-title">第六步 · PC 端验证识别效果</div>
      <pre class="code"><code># 单张图片验证
train_env\Scripts\python.exe train\pc_infer.py --image dataset\raw\apple\apple_0001.jpg

# 不传 --image 则直接打开摄像头实时验证
train_env\Scripts\python.exe train\pc_infer.py --camera 0</code></pre>
      <p class="note">
        常用参数：<code>--model</code> 指定模型、<code>--labels</code> 指定标签文件、<code>--topk</code> 显示前几个候选类别；
        加 <code>--report</code> 并配 <code>--server</code> 可把推理结果上报后端看板。先在 PC 上确认分类正确，再往下转换部署。
      </p>
    </el-card>

    <!-- 第七步：转 TFLite 量化 -->
    <el-card shadow="never" class="card">
      <div class="block-title">第七步 · 转换 TFLite 并 INT8 全整数量化</div>
      <pre class="code"><code>train_env\Scripts\python.exe train\convert_tflite.py --calib 100</code></pre>
      <p class="note">产物：</p>
      <ul class="check-list">
        <li><code>models/fruit_float.tflite</code>：浮点版，供 PC 对照精度；</li>
        <li><code>models/fruit_int8.tflite</code>：<b>全整数量化版，部署到板子用这个</b>；</li>
        <li>脚本会自动把 <code>fruit_int8.tflite</code> 和 <code>labels.txt</code> 同步一份到 <code>openmv_script/</code> 目录。</li>
      </ul>
      <el-alert
        type="error"
        show-icon
        :closable="false"
        class="tip-small"
        title="OpenMV 的 tf 模块只接受全整数量化模型"
      >
        <div class="tip-body">
          必须是输入 uint8、输出 int8、所有算子为 INT8；只做动态范围量化（float 权重 + int8 计算）会报
          <code>"Model is not fully quantized"</code>。转换脚本已强制使用 INT8 并拿真实图片做校准。
          板端模型体积要求 <b>≤ 5MB</b>；超了就把 <code>--img-size</code> 调小、改用 <code>--arch simple</code>，重新训练再转换。
        </div>
      </el-alert>
    </el-card>

    <!-- 第八步：部署到板端 -->
    <el-card shadow="never" class="card">
      <div class="block-title">第八步 · 部署到 OpenMV 板端</div>
      <ul class="check-list">
        <li>确认 <code>openmv_script/fruit_int8.tflite</code> 与 <code>openmv_script/labels.txt</code> 已就位，标签顺序与 <code>classes.txt</code> 一致；</li>
        <li>板端用 <code>openmv_script/nn_classify.py</code> 加载模型（仅 H7 Plus / RT1062 可跑）；</li>
        <li>板端联网配置（WiFi / ESP32、后端地址、设备令牌）按《本地部署与设备适配指南》核对一致；</li>
        <li>上电后先在 OpenMV IDE 里看识别效果，确认无误再接入机械臂和上报看板。</li>
      </ul>
    </el-card>

    <!-- 常见问题 -->
    <el-card shadow="never" class="card">
      <template #header>
        <div class="head">
          <span class="head-title">常见问题排查</span>
        </div>
      </template>
      <table class="param-table">
        <thead>
          <tr><th>现象</th><th>处理办法</th></tr>
        </thead>
        <tbody>
          <tr>
            <td>网页训练按钮置灰、红条提示找不到 train_env</td>
            <td>属正常：服务器容器不含 TensorFlow。按本页在本机 <code>train_env</code> 跑训练链路。</td>
          </tr>
          <tr>
            <td>提示样本不足 / 类别不够</td>
            <td>至少 2 类，每类补到 50 张以上，总数 ≥ 200；检查类别名是否在 <code>classes.txt</code> 里。</td>
          </tr>
          <tr>
            <td>转换后模型超过 5MB</td>
            <td>调小 <code>--img-size</code>、用 <code>--arch simple</code>，重新训练后再转换。</td>
          </tr>
          <tr>
            <td>测试集准确率低</td>
            <td>补样本、清理模糊和混类图片；<code>--epochs</code> 提到 50、<code>--lr</code> 降到 0.0005。</td>
          </tr>
          <tr>
            <td>板子报 "not fully quantized"</td>
            <td>必须走 <code>convert_tflite.py</code> 的 INT8 全整数量化，不能用动态范围量化产物。</td>
          </tr>
          <tr>
            <td>板端 MemoryError</td>
            <td>SRAM 不足，换 H7 Plus / RT1062，或进一步降低输入边长和模型规模。</td>
          </tr>
        </tbody>
      </table>
    </el-card>

    <!-- 目录与产物清单 -->
    <el-card shadow="never" class="card">
      <template #header>
        <div class="head">
          <span class="head-title">目录与产物清单</span>
        </div>
      </template>
      <pre class="code"><code>dataset/raw/&lt;class&gt;/*.jpg        原始采集样本
dataset/split/{train,val,test}/    划分后的数据集
models/fruit_cnn.keras             训练好的 Keras 模型
models/metrics.json                准确率 / 混淆矩阵 / 推理耗时
models/fruit_int8.tflite           板端全整数量化模型
openmv_script/fruit_int8.tflite    板端模型副本（自动同步）
openmv_script/labels.txt           类别标签，顺序与 classes.txt 一致</code></pre>
    </el-card>
  </div>
</template>

<script setup>
// 本页为纯静态操作手册，不调用后端接口；训练状态以本机 train_env 实际运行为准。
const steps = [
  '采集样本',
  '划分数据集',
  '训练 CNN',
  'PC 验证',
  'TFLite 量化',
  '部署板端',
]
</script>

<style scoped>
.train-guide {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.tip {
  margin-bottom: 2px;
}

.tip-body {
  font-size: 13px;
  line-height: 1.8;
  color: var(--app-text);
}

.tip-small {
  margin-top: 12px;
}

.card {
  border: 1px solid var(--app-border);
  border-radius: 12px;
}

.head {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.head-title {
  font-size: 15px;
  font-weight: 600;
  color: #1f2937;
}

.head-sub {
  font-size: 12px;
  color: var(--app-text-sub);
}

.flow {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px;
  margin-bottom: 12px;
}

.flow-item {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 6px 12px;
  border-radius: 8px;
  background: #f4f7fb;
  border: 1px solid var(--app-border);
  font-size: 13px;
  color: #33445c;
}

.flow-no {
  width: 20px;
  height: 20px;
  border-radius: 50%;
  background: var(--el-color-primary);
  color: #fff;
  font-size: 12px;
  font-weight: 700;
  display: inline-flex;
  align-items: center;
  justify-content: center;
}

.block-title {
  font-size: 14px;
  font-weight: 600;
  color: #33445c;
  margin-bottom: 10px;
  padding-left: 8px;
  border-left: 3px solid var(--el-color-primary);
  line-height: 18px;
}

.sub-title {
  font-size: 13px;
  font-weight: 600;
  color: #33445c;
  margin: 12px 0 6px;
}

.note {
  font-size: 12.5px;
  color: var(--app-text-sub);
  line-height: 1.8;
  margin: 6px 0;
}

.code {
  background: #0b1526;
  color: #c7d6ea;
  border-radius: 8px;
  padding: 12px 14px;
  font-family: Consolas, 'Courier New', monospace;
  font-size: 12.5px;
  line-height: 1.8;
  white-space: pre-wrap;
  word-break: break-all;
  margin: 8px 0;
}

.code code {
  font-family: inherit;
  color: inherit;
}

.check-list {
  margin: 6px 0;
  padding-left: 20px;
  display: flex;
  flex-direction: column;
  gap: 8px;
  font-size: 13px;
  line-height: 1.7;
  color: var(--app-text);
}

.param-table {
  width: 100%;
  border-collapse: collapse;
  margin: 10px 0;
  font-size: 12.5px;
}

.param-table th,
.param-table td {
  border: 1px solid var(--app-border);
  padding: 8px 10px;
  text-align: left;
  vertical-align: top;
  line-height: 1.6;
}

.param-table th {
  background: #f4f7fb;
  color: #33445c;
  font-weight: 600;
  white-space: nowrap;
}

.param-table code {
  color: var(--el-color-primary-dark-2);
}

code {
  font-family: Consolas, 'Courier New', monospace;
  background: #eef4ff;
  padding: 1px 5px;
  border-radius: 4px;
  font-size: 12px;
}
</style>
