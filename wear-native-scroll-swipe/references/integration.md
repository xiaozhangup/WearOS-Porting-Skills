# 接入滚动状态和窗口返回

## 原生 View

先看 `ScrollView`、`RecyclerView` 或自定义 View 是否已经实现 `computeVerticalScrollRange/Extent/Offset`。可用时直接打开 `isVerticalScrollBarEnabled` 和 `isScrollbarFadingEnabled`，停用原来重复绘制的装饰器。保留列表的触摸、惯性和回弹。部分 ROM 只为全屏 View 绘制圆形滚动条，检查实际范围和遮挡。能在宿主完成时无需额外 View。

## Compose 或自绘列表

把 `assets/NativeWearUi.java` 作为应用源码编译进 `local.wear`。桥接 View 不绘制自定义弧线，不消费点击，不持有 Activity 的静态强引用。它给系统提供纵向范围，并在位置变化时调用 `awakenScrollBars()`。

按以下顺序接入，取舍由应用结构决定。

1. 若需要系统右滑，按下文在创建窗口内容前请求。
2. 在 `setContentView` 或 `setContent` 之后调用 `NativeWearUi.attach(activity, scroll, childBack)`。第二个参数控制滚动条，第三个表示应用起初是否优先处理右滑。返回值可为空。只支持可叠放的 `FrameLayout` 内容根节点及其子类，不要把全屏 View 插到纵向排列的容器中。重新替换整个内容树后重新挂载。
3. 优先将返回实例传给当前页面。用 UI 线程上的真实滚动状态调用 `bridge.update(position, fraction)`。只对前台活动列表更新。列表离开时取消观察，并调用 `bridge.update(0f, 1f)` 隐藏旧滑块。需要原生回退时，让应用保留原来的绘制分支。
4. 仅在单前台窗口且绘制点拿不到 View 时使用 `updateFocused` 和 `setFocusedChildBack`。多 Activity、对话框、多窗或并行转场使用各宿主实例，重新获得焦点时同步当前状态。不要让后台列表更新前台窗口。

### 进度换算

- `position` 是已经滚过的距离占**可滚距离**的比例，顶部为 0，底部为 1。`fraction` 是可见内容占总内容的比例。两者都用 0 到 1 的浮点数。没有滚动范围用 `(0, 1)`。未测量、无效值或宿主未就绪时保留原绘制。
- 对普通 `ScrollState`，设 `s = value`、`m = maxValue`、`h = 可视高度`，单位均为像素。`m > 0` 时取 `position = s / m`、`fraction = h / (m + h)`，先转浮点数。跳过未测量的 `Int.MAX_VALUE`。反向列表只在原进度尚未翻转时使用 `1 - position`。
- Wear Material 的 [PositionIndicatorState](https://developer.android.com/reference/kotlin/androidx/wear/compose/material/PositionIndicatorState) 和 Wear Material 3 的 [ScrollIndicator](https://developer.android.com/reference/kotlin/androidx/wear/compose/material3/ScrollIndicator.composable) 有不同接口。对变高列表优先复用其可见比例和位置。读取滑块起始占比 `start` 时，若它已乘过 `1 - fraction`，先还原 `position = start / (1 - fraction)`。不要把角度、像素或物理轨道缩放后的值当原始比例。
- 确认当前指示器用于滚动。音量、进度、圆形按钮和水平分页也可能画弧，不能一起替换。

对于只负责绘制指示器的 Compose 节点，可用如下 Kotlin 扩展。把它加在自绘指示器外层，保留原有布局和滚动状态读取。参数 `metrics` 由调用方按当前版本提供，读不到有效状态时返回 `null`。

```kotlin
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.drawWithContent
import local.wear.NativeWearUi

fun Modifier.nativeWearIndicator(
    bridge: NativeWearUi?,
    metrics: () -> Pair<Float, Float>?
): Modifier = drawWithContent {
    val m = metrics()
    if (m == null || bridge?.update(m.first, m.second) != true) {
        drawContent()
    }
}
```

如果指示器和列表在同一个绘制函数中，只替换指示器的绘制分支。不要跳过列表内容、原本的 `drawContent()`、保存或恢复画布操作。若宿主主题或系统选项禁用滚动条，`update` 返回成功也不能证明已显示，须以实际画面决定是否保留接入。

## 右滑退出

仅在确认 ROM 有该能力、无 ActionBar 冲突且应用没有重复请求时，在首个 `getDecorView`、`setContentView` 或 `setContent` 前调用 `NativeWearUi.requestSwipe(activity)`。在源码中通常置于 `onCreate` 早期。检查主题继承和基类实际创建窗口的时间。请求成功仅表示窗口接受标志，不证明手势可用。

- 独立 Activity 逐页导航且系统已按预期关闭当前 Activity 时，可仅启用窗口特性。
- 单 Activity 需要在已提交的导航状态变化时调用 `bridge.setChildBack(enabled)`。`enabled` 表示内页、弹层、分页或其他应用手势需要优先处理。对扁平栈可用 `pages.size > 1`。嵌套图、底部标签、横向 Pager 和临时弹层须看可见页面与实际返回能力，不直接按所有条目计数。初始状态未知时让应用优先。
- 已验证的 OPPO 窗口会查询子 View 的 `canScrollHorizontally(-1)`。本组件在应用应接管时向窗口报告该状态，由既有导航继续处理，不主动调用 `finish()` 或重复触发返回。其他 ROM 必须独立确认这一行为。若系统不尊重子 View 或抢走翻页手势，撤掉窗口特性并保留应用原有返回逻辑。
- 如果删除或禁用整个 Wear 导航宿主，会破坏返回栈。保留 [SwipeDismissableNavHost](https://developer.android.com/reference/kotlin/androidx/wear/compose/navigation/SwipeDismissableNavHost.composable)、Navigation 3 或应用自有返回处理。只在确定重复响应的根页调整退出手势。
