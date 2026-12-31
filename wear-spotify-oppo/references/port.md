# Spotify Wear 适配点与跨版本迁移

自动重建基线为 `com.spotify.music` 的 Wear OS 版本 `9.2.10.3028`。ARMv7 和 ARM64 导出的原始 DEX 相同，原生库按各自架构保留。OWW251 实测使用 ARMv7。安装和重新签名不会给手表补上 Google 服务。

## 先看哪个位置

| 现象 | 当前定位 | 迁移时保留的行为 |
| --- | --- | --- |
| 安装提示缺少共享库 | 二进制清单 `uses-library` | 仅将 `com.google.android.wearable` 的 `required` 设为 false。保留 watch 特性、包名、SDK 和权限。 |
| 初始化查询手机节点失败 | `classes/te5`，搜索 `Lwxd;` 与 `Lxxd;` | 检查系统共享库。缺库时给本次能力查询返回原能力名和空节点列表。保留其他设备的正常查询。 |
| 进入环境模式时缺少控制器 | `classes2/androidx/wear/ambient/AmbientDelegate.c()` | 在访问 `WearableControllerProvider` 前检查 `SharedLibraryVersion$PresenceHolder`。缺库时跳过控制器创建。 |
| 点“这只手表”闪退 | `classes/iy0.p(Context, boolean)`，由 `yad` 两个分支及 `mr0` 调用 | OPPO 的 `MediaOutputSlice` 没有导出。把共用 Intent 转到 `com.android.settings` 的 `android.settings.bluetooth.HEADSET`，过滤未导出的组件，找不到时保留原蓝牙设置回退。 |
| 右滑直接退出详情页 | `classes/sdd.onCreate` 和 `classes/c47` | 设置内容前请求窗口特性 `0xb`，内容就绪后挂载视图。每次导航栈更新时传入实际页面列表。栈深大于一时保留 Compose 返回。 |
| 滚动条跨页面残留 | `classes/owa.invoke` | 在原图层提取 Canvas、绘制区域、方向归一后的进度、可见比例和滑块颜色的透明度。系统绘制成功才跳过原指示器。 |
| 圆点变成弧线时变粗或横移 | `classes/yt` 和 `classes/g29` | 同时更新圆点尺寸、轨道长度、展开进度和交接透明度。仅改列表滚动条会留下两套不同的尺寸。 |

## 绘制细节

[SystemScrollBar.java](../assets/SystemScrollBar.java) 使用已挂载的全屏 View 获得系统圆形渲染器。它不接管列表滚动或惯性。视图前景保持空白，只在 Compose 画布上调用 `onDrawScrollBars`。每次绘制前保存画布，结束后还原，避免影响同帧其他内容。

- OWW251 对应的 `RoundScrollbarRenderer` 使用屏宽的 1.8% 作为线宽。466 像素屏幕得到 8.388 像素。圆点半径是线宽的一半，系统遮罩厚度取 `android:dimen/circular_display_mask_thickness`，这块表上是 2 像素。
- 圆弧中心线半径等于半屏宽减去遮罩和半线宽。完整轨道从 −15° 到 +15°，长度为半径乘 π/6。圆角由画笔绘制，弧线从零长度展开。展开到 85% 时轨道已就位，余下 15% 让系统滑块渐显，过渡弧线按叠加透明度淡出。反向拖动共用同一进度。
- 实机检查用静止圆点、切页中间帧和完整滚动条三个阶段。OWW251 的 466 × 466 原始录屏中，右侧指示器在水平中线处覆盖约 x=455…463。其他表要重新测量尺寸及遮罩，不能照搬绝对坐标。

## 迁移新版

1. 校验签名、包名、版本、手表特性和各分片。确认目标 API、原生库及 DEX 数量。使用独立工作目录合并分片，保留未修改的合并包。按 DEX 分目录反编译，避免同名类覆盖。
2. 先查稳定字符串和类型。检查 `com.android.settings.panel.action.MEDIA_OUTPUT` 的全部来源及调用者。分清启动面板和 `MediaRouter2` 的路由监听，保留监听。再查 `com.spotify.wear.main.MainActivity` 的父类、设置内容的位置、导航栈和环境控制器。
3. 从圆弧绘制处向前跟踪进度、占比、颜色及页面偏移，确认寄存器生命周期、长整型占用的双寄存器和分支目标。新版本可能更换混淆名、DEX 或 Compose 绘制方式。先在副本中重做需要的修改。
4. [补丁数据](../assets/9.2.10.3028.json)按 DEX 和相对路径分组。`before`、`after` 是完整 smali 文本的 SHA-256，UTF-8、LF 换行。`at` 从零起算，`remove` 是删除行数，`insert` 是新增行。所有位置基于原文件，从后往前应用。仅在新调用链已确认后为该版本生成独立数据并同步脚本中的包、DEX 校验和输出布局。保留旧基线，避免只换摘要继续套用旧行号。
5. 重新构建并检查未改动的 DEX、资源、原生库。若 APK 摘要不同，对比各 ZIP 条目和反编译后的类。用实机分别确认启动、设备选择、右滑、分页和滚动。`Wearable.API` 在无 GMS 设备上的后台警告仍可能存在，判断闪退要看对应进程、异常栈和退出原因。
