---
name: wear-apk-install
description: 用 Android 手机模拟器和 Aurora Store 从 Google Play 下载指定应用的 Wear OS 手表版，选择 ARMv7 或 ARM64 配置，导出并核验原始 APK，再按用户要求通过 ADB 安装到手表。适用于获取手表安装包、侧载、原包更新。仅处理原包，不做应用适配或系统修改。
---

# Wear OS 原包下载与安装

用一台带 Google Play 的**手机模拟器**完成下载。手表真机只用于读取设备参数和接收安装包。无需 Wear OS 模拟器、手机配对或复制账号。仅下载时，核验导出文件后结束。用户指定了应用名称但没给包名时，先核对其 Google Play 页面与开发者。

以下命令在 Bash 执行。`SKILL` 指向本目录，`JOB` 指向当前任务独立的工作目录。成品写入当前任务的交付目录。命令中的 `PKG`、`WATCH`、`PHONE` 分别代表应用包名、目标手表序列号和手机模拟器序列号。

## 1. 确认目标并启动手机

```bash
export ANDROID_HOME="${ANDROID_HOME:-${ANDROID_SDK_ROOT:-$HOME/Android/Sdk}}"
BT=$(find "$ANDROID_HOME/build-tools" -mindepth 1 -maxdepth 1 -type d | sort -V | tail -1)
export PATH="$ANDROID_HOME/platform-tools:$ANDROID_HOME/emulator:$ANDROID_HOME/cmdline-tools/latest/bin:$BT:$PATH"
adb devices -l
```

只对明确选中的设备执行 `adb -s`。多台真机时核对型号和手表特征。有可用手表时先读它的 Android ABI，不按芯片营销规格推断。

```bash
adb -s "$WATCH" shell 'getprop ro.product.model; getprop ro.product.cpu.abilist; getprop ro.build.version.sdk; wm density; wm size; pm list features | grep hardware.type.watch'
PHONE=$(bash "$SKILL/scripts/phone.sh")
adb -s "$PHONE" emu avd name
```

检查每步退出状态。启动脚本优先复用运行中的 `SpotifyCompanion`，在本机也会找原先保留的 `spotify-wear/work/wearavd`。其他位置可设置 `ANDROID_AVD_HOME` 和 `WEAR_PHONE_AVD`。脚本动态识别序列号，不固定端口。保留已有数据及登录状态，不重置 AVD。

**首次创建**。Linux x86_64 需要 KVM、可见桌面、JDK、Python 3.9+、Android SDK。已有 SDK 但没有命令行工具时，可用 Android Studio 的 SDK Manager 和 Device Manager 创建带 Play 标记的普通手机。使用命令行时先通过 SDK Manager 确认可用的稳定版系统镜像和 Build Tools，再按下例创建。已有同名 AVD 时跳过创建，许可条款交用户确认。

```bash
IMAGE='system-images;android-35;google_apis_playstore;x86_64'
sdkmanager --install platform-tools emulator 'build-tools;37.0.0' "$IMAGE"
export ANDROID_AVD_HOME="${ANDROID_AVD_HOME:-$HOME/.android/avd}"
mkdir -p "$ANDROID_AVD_HOME"
echo no | avdmanager create avd -n SpotifyCompanion -k "$IMAGE" --device pixel_6
```

安装工具后重新设置 PATH、运行启动脚本。如果图形驱动报错，按本机支持的 GPU 模式启动同一 AVD。若 ADB 为 unauthorized，让用户在对应设备上允许调试。

## 2. 准备 Aurora Store

先查 `adb -s "$PHONE" shell pm path com.aurora.store`。已安装时复用，尤其不要为版本号退回旧版。缺失时使用 [Aurora 官方发行页](https://gitlab.com/AuroraOSS/AuroraStore/-/releases) 的标准构建。下面是实测的 4.8.6 下载和验签方式。已安装时也可用 `adb pull` 拉取其 base APK 核验。证书变化先查项目公告，勿把不明签名的应用交给用户登录。

```bash
curl -fLSs --retry 2 'https://auroraoss.com/downloads/AuroraStore/Release/AuroraStore-4.8.6.apk' -o "$JOB/AuroraStore.apk"
apksigner verify --print-certs "$JOB/AuroraStore.apk" > "$JOB/aurora-cert.txt" &&
grep -qi 'certificate SHA-256 digest: 4c626157ad02bda3401a7263555f68a79663fc3e13a4d4369a12570941aa280f' "$JOB/aurora-cert.txt" &&
adb -s "$PHONE" install "$JOB/AuroraStore.apk"
```

将缺少的配置推到手机模拟器。已有同名文件先比对 SHA-256，内容不同时保留旧文件、改用新文件名。

| 手表 Android ABI | 文件 | 导入后显示 |
|---|---|---|
| `armeabi-v7a` | [Wear-ARMv7.properties](assets/Wear-ARMv7.properties) | Wear OS ARMv7 |
| `arm64-v8a` | [Wear-ARM64.properties](assets/Wear-ARM64.properties) | Wear OS ARM64 |

两份均为 API 35、320 dpi 的模拟手表配置，基于 Aurora gplayapi 4.0.1 的 px_9a 配置调整。它们控制 Google Play 分发，不代表真机的系统版本。若真机 API 较低或密度不同，可另存一份配置，按实测调整 `Build.VERSION.SDK_INT`、`Build.VERSION.RELEASE`、`Screen.Density`、屏幕尺寸，并设置不同的 `Build.PRODUCT` 和 `UserReadableName`。不要改动原模板。无真机且未指定架构时可分别下载两份。

```bash
adb -s "$PHONE" push "$SKILL/assets/Wear-ARMv7.properties" "$SKILL/assets/Wear-ARM64.properties" /sdcard/Download/
adb -s "$PHONE" shell monkey -p com.aurora.store 1
```

## 3. 选择手表配置并导出

1. 用 ADB 的 `uiautomator dump /dev/tty` 或模拟器画面确认当前界面，不依赖固定坐标。已有会话就沿用。需要登录时，说明 Aurora 是第三方客户端，请用户在手机模拟器内完成 Google 登录。登录期间停止截图和读取界面、日志，不索取或转存密码、验证码或令牌。匿名模式可能能查版本却在下载时报 403，此时可请用户登录后重试。
2. 在 Aurora 首页点右上角 **More → Spoof manager → 菜单 → Import**，选下载目录中的配置。已导入则直接选中。勾选目标后点 **Restart**，等新会话进入首页。若模板已存在却不更新，检查 `Build.PRODUCT` 是否重复。
3. 通过下方命令在 Aurora 打开详情，在确认框点 **Open**。核对开发者、版本码和设备类型。选 **Manual download**，使用当前版本码并确认 **Install**。如出现版本码格式错误，重新输入纯数字。若需要请求安装权限，只在专用手机模拟器暂时授予，记住原状态。不要改真机的未知来源设置。

```bash
adb -s "$PHONE" shell am start -a android.intent.action.VIEW -d "market://details?id=$PKG" -p com.aurora.store
```

4. 等下载完成。Android 弹出安装确认时点 **Cancel**，回到 Aurora 的 **Downloads → 对应记录 → Export**。即使记录显示 Waiting for confirmation，也可能已经能导出。保存到 Download，使用包含架构的独立文件名。不要清缓存或把手表 APK 装在手机模拟器上。
5. 拉取刚导出的文件，比对模拟器与本地 SHA-256。切换架构或语言前，先保留且核验这份导出，再清除本次同包名下载记录，避免复用旧分片。若仍缺目标语言，用目标语言重新请求完整导出。不要混装不同批次。恢复本次临时更改的权限和语言，保留手机模拟器及配置。

```bash
# FILE 为刚才在文件选择器中实际保存的文件名，例如 com.example.app-armv7.zip
adb -s "$PHONE" shell sha256sum "/sdcard/Download/$FILE"
adb -s "$PHONE" pull "/sdcard/Download/$FILE" "$JOB/$FILE"
sha256sum "$JOB/$FILE"
python3 "$SKILL/scripts/wear.py" "$JOB/$FILE" "$PKG"
```

## 4. 预检与安装

脚本支持单 APK 或 Aurora 平铺 ZIP。核对主包声明的 `android.hardware.type.watch`、包名、版本码、分片签名、实际 ABI、密度分片和语言。没有原生库时不强求 ABI 分片。检查来源签章和开发者签名，Google Play 来源签章与应用签名不同，来源未核实时不要声称已核实。与商店选中的版本或架构不符时，回到配置和导出环节。

```bash
python3 "$SKILL/scripts/wear.py" "$JOB/$FILE" "$PKG" --watch "$WATCH"
# 仅在用户要求安装、确认目标且预检通过时执行
python3 "$SKILL/scripts/wear.py" "$JOB/$FILE" "$PKG" --watch "$WATCH" --install
```

脚本单包使用 `adb install`，拆分包使用一次 `adb install-multiple`。同签名更新保留数据。遇到系统版本、库或签名冲突，保留原应用和已下载的原包，报告具体阻塞原因。若商店有符合条件的版本且用户允许，重新选择后核验。此流程不卸载旧版、不合包、不重签、不修改应用或系统。

安装后检查版本和设备端全部 APK 的哈希。汇报机型、版本、实际架构、原包路径和安装结果。安装成功不代表已完成登录或业务操作。到此结束。
