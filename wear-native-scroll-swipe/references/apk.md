# 从独立 APK 接入

在单独的工作目录操作。`SKILL` 是此 Skill 所在路径。准备 JDK 17 或更新版、Python 3.9+、Android SDK Build Tools（含 `aapt2`、`d8`、`zipalign`、`apksigner`）以及兼容目标 DEX 的 baksmali/smali。以下命令用 Bash，工具路径按本机确定。原文件始终只读。

## 确认输入

```bash
aapt2 dump badging input.apk
aapt2 dump xmltree --file AndroidManifest.xml input.apk
apksigner verify --print-certs input.apk
unzip -Z1 input.apk | grep -E '^classes[0-9]*\.dex$'
```

检查包名、启动 Activity、父类、主题、最低 API、目标 ABI 和现有签名。输入须已经能在目标手表运行。`build_apk.py` 面向最低 API 24 及以上的独立 APK，不处理缺失分片、缺库、降级 Android 版本或应用鉴权。不要拿独立的 base 分片直接重签。已装本组件的版本要从上次接入前的干净输入重新构建。

## 定位

把所有顶层 DEX 解到空的工作目录，每个 DEX 分开反汇编，保持编号对应。`SMALI_CP` 指向带运行依赖的 smali 2.x JAR 类路径，`DEX_API` 按输入 DEX 选择。同一轮反汇编和回编使用相容版本。

```bash
mkdir -p dex decoded rebuilt
unzip -j input.apk 'classes*.dex' -d dex
for file in dex/classes*.dex; do
  name=$(basename "$file" .dex)
  java -cp "$SMALI_CP" org.jf.baksmali.Main d --api "$DEX_API" "$file" -o "decoded/$name"
done
python3 "$SKILL/scripts/locate.py" decoded --activity "$ACTIVITY" --limit 24
```

将 `ACTIVITY` 设为完整类名，入口若是别名就跟到 `targetActivity`。工具会沿继承链列出 `onCreate`，并只读查找候选位置。无匹配时从实际页面和调用关系追踪，不要用搜索结果批量替换。

- **窗口**。追到真正实现 `onCreate` 的父类，排除对话框、授权页、非目标 Activity。确认有无 `requestWindowFeature`、ActionBar、已有的滑动退出布局。只在确认支持时加窗口请求。找到所有正常内容创建分支的汇合点，在初次布局前挂载桥接 View。
- **列表**。查找 Wear 列表状态、滚动指示器及其绘制闭包。混淆后可从“同一个浮点参数绘制函数被多次调用”入手。追溯到读取位置、大小的两处状态，核对与布局方向及滑块起点的计算。旧版指示器可能只绘制两段，也可能没有公共绘制函数。单纯匹配 `drawArc` 不能确认用途。
- **内页**。从 `SwipeToDismissScene`、`SwipeDismissableNavHost` 或自有路由找到活动返回栈的来源，在当前页面已确定时更新状态。不要把多个 Compose 转场中每个候选场景的临时栈都当成当前栈。无法确定根页时不启用整窗退出。

## 调用契约

下列指令展示方法签名，每段都要换成**该方法当前实际可用的寄存器**。应用的 Activity 可能在某条分支上已经移到另一个寄存器。使用前检查所有分支、活跃数据和返回类型。避免拆开原本的 invoke 和 move-result。增加 locals 时留意参数寄存器别名和宽值配对，超过普通调用的寄存器范围需先搬移或使用连续的 `/range`。

```smali
# 在窗口内容创建前，p0 必须仍为当前 Activity。
invoke-static {p0}, Llocal/wear/NativeWearUi;->requestSwipe(Landroid/app/Activity;)Z

# 在内容创建后。v0 为 Activity，v1 为是否显示系统条，v2 为内页是否优先。
invoke-static {v0, v1, v2}, Llocal/wear/NativeWearUi;->attach(Landroid/app/Activity;ZZ)Llocal/wear/NativeWearUi;

# 单窗口的指示器分支中，v0 是 position，v1 是 fraction。
invoke-static {v0, v1}, Llocal/wear/NativeWearUi;->updateFocused(FF)Z
move-result v2
if-eqz v2, :draw_original_indicator
# 成功路径跳到原指示器结束点，保留剩余绘制、清理和正确返回值。
goto :after_indicator
:draw_original_indicator
# 此处保留原指示器逻辑
:after_indicator

# 页面状态提交时，v0 为应用应接管右滑的布尔值。
invoke-static {v0}, Llocal/wear/NativeWearUi;->setFocusedChildBack(Z)V
```

以上是不同方法中的独立片段，不可整块插入。仅用于滚动条时省略窗口请求和内页状态调用。仅用于右滑且需要内页保护时，仍挂载组件，令 `scroll=false`。多窗口用 `attach` 返回实例及 `update(FF)Z`、`setChildBack(Z)V`，实例为空则保留原交互。

## 构建与验收

只回编有变动的目录。以下以主 DEX 为例。若还改动其他 DEX，分别回编并重复传入 `--replace classes2.dex=rebuilt/classes2.dex` 等。每次用新的产物路径。

```bash
java -cp "$SMALI_CP" org.jf.smali.Main a --api "$DEX_API" decoded/classes -o rebuilt/classes.dex
python3 "$SKILL/scripts/build_apk.py" input.apk aligned.apk \
  --android-jar "$ANDROID_HOME/platforms/android-30/android.jar" \
  --replace classes.dex=rebuilt/classes.dex
```

构建脚本使用 `javac` 和 D8 编译组件，按现有 DEX 编号追加一个新 DEX，保留未改文件的内容和压缩方式，去掉旧签名材料并对齐。它不会自行插入调用、签名、安装或修改设备。对照原包核实 Manifest、资源、原生库和未重编的 DEX 内容。对齐后只使用用户授权的签名密钥。通过本机安全方式提供密码，不写进仓库、聊天或命令行参数。

```bash
apksigner sign --ks "$KEYSTORE" --ks-key-alias "$ALIAS" --out signed.apk aligned.apk
apksigner verify --verbose --print-certs signed.apk
zipalign -c -P 16 4 signed.apk
aapt2 dump badging signed.apk
sha256sum signed.apk
```

有安装授权时核对当前应用签名和可回退版本，兼容才执行 `adb -s "$WATCH" install -r signed.apk`。修改后的 APK 只有本地签名。不要发布原应用代码、系统框架、用户密钥或设备凭据。按 [验收清单](../SKILL.md#验收与交付) 检查手势，特别是根页和二级页面的区别。
