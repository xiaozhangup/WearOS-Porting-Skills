---
name: wear-spotify-oppo
description: 将 Spotify Wear OS 手表版移植到 OPPO ColorOS Watch。适用于缺少 Wear 共享库、点“这只手表”闪退、切换蓝牙耳机、右滑返回、系统圆弧滚动条和分页圆点过渡。可重建 9.2.10.3028，其他版本需重新定位。普通 Spotify 播放和手机端操作不适用。
---

# Spotify 手表版 OPPO 适配

先确认用户需要构建、安装、迁移新版还是分析某个问题。已实测的目标为 OPPO Watch X2 国行 OWW251，Android 11 / API 30，466 × 466，320 dpi，ARMv7。完整构建包含启动兼容、系统耳机页、窗口右滑、原生滚动条和分页过渡。只处理单项问题时先读[改动与迁移](references/port.md)，保留用户其他改动。

## 核对输入

- 使用用户已有的 Spotify Wear OS 原始分片 ZIP。需要下载时可用同仓库 `wear-apk-install` 的下载和导出步骤，取到原包即停。手机和手表的包名都是 `com.spotify.music`，必须核对 watch 特性。
- 自动补丁针对 `9.2.10.3028`，版本码 `149705424`，输入是 Aurora 平铺 ZIP，内含 `base.apk`、匹配手表的单一 ARM 架构、密度及所需语言分片。保留原包，不把已改包叠加处理。版本或代码摘要不符时按[迁移说明](references/port.md)复核，禁止强套旧偏移。
- 需要真机时用 `adb devices -l` 选定目标，后续全部指定 `-s "$WATCH"`。按手表 ABI 和 API 选包，不按手机或处理器商品名猜测。下列命令还可确认共享库及耳机页。

```bash
adb -s "$WATCH" shell 'getprop ro.product.model; getprop ro.build.version.sdk; getprop ro.product.cpu.abilist; wm size; wm density; pm list libraries | grep wearable'
adb -s "$WATCH" shell cmd package resolve-activity --brief -a android.settings.bluetooth.HEADSET -p com.android.settings
```

## 重建

使用 Python 3.10+、JDK 17+、Android SDK 平台 30 和支持 `zipalign -P 16` 的 Build Tools。将 `java`、`javac`、`aapt2`、`d8`、`zipalign`、`apksigner` 加入 PATH。以技能根目录为 `SKILL`，原包路径为 `EXPORT`，独立构建目录为 `JOB`。

```bash
mkdir -p "$JOB"
python3 "$SKILL/scripts/build.py" "$EXPORT" "$JOB/spotify-unsigned.apk" \
  --android-jar "$ANDROID_HOME/platforms/android-30/android.jar" \
  --tools "$JOB/tools" --fetch-tools
```

`--fetch-tools` 只补齐[清单](assets/tools.sha256)中缺少的构建工具并验证 SHA-256。离线时按 URL 末段文件名把 JAR 放进工具目录，省略该选项。构建在临时目录完成，输出必须是新路径。脚本校验 Spotify 签名、原始 DEX、8 个类修改前后的摘要、原生库、可选共享库和 ZIP 对齐。它不包含账号、签名密钥或 Spotify 安装包。

## 签名与安装

使用本地私有密钥。更新已适配版本时沿用原签名，先比对现有 APK 的证书。首次签名没有密钥时可用 `keytool -genkeypair` 在私有目录创建并妥善保管。由用户在本机输入口令或使用已有的受保护口令文件，避免把口令写入命令历史、对话和仓库。

```bash
apksigner sign --ks "$KEYSTORE" --ks-key-alias "$ALIAS" \
  --out "$JOB/spotify.apk" "$JOB/spotify-unsigned.apk"
apksigner verify --verbose --print-certs "$JOB/spotify.apk"
zipalign -c -P 16 4 "$JOB/spotify.apk"
aapt2 dump badging "$JOB/spotify.apk"
```

仅当用户已要求安装且目标匹配时执行。签名冲突时保留旧应用及数据，不自动卸载。不要在同一包上再运行通用滚动条补丁。

```bash
adb -s "$WATCH" install --no-incremental -r "$JOB/spotify.apk"
adb -s "$WATCH" shell am start -W -n com.spotify.music/com.spotify.wear.main.MainActivity
sha256sum "$JOB/spotify.apk"
adb -s "$WATCH" shell 'pm path com.spotify.music | cut -d: -f2 | xargs sha256sum'
```

## 验收

1. 核对哈希和冷启动。首次登录请用户本人完成，期间停止录屏及日志采集。仅能到登录页时说明尚未验证内部界面。
2. 在设备选择器分别点“这只手表”和“连接设备”，确认 OPPO 耳机选择页出现、取消后原进程正常。未经要求不连接耳机或切换播放设备。
3. 播放页与库页双向快滑、慢拖、中途反向。逐帧对照右边缘，检查圆点展开、轨道交接、列表滚动及返回时的宽度和位置。进入详情页后右滑应先返回上一级，根页面才退出。
4. 分别报告原包版本和架构、签名与安装结果、实测项目及未验证项。保留本地签名和原包，公开分享时只提交技能文件。
