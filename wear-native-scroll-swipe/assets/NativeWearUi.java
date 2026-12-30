package local.wear;

import android.app.Activity;
import android.view.View;
import android.view.ViewGroup;
import android.view.Window;
import android.widget.FrameLayout;
import java.lang.ref.WeakReference;

/** UI thread only. This overlay supplies metrics; Android owns drawing and fading. */
public final class NativeWearUi extends View {
    private static final int RANGE = 100000;
    private static WeakReference<NativeWearUi> focused = new WeakReference<>(null);
    private int extent = RANGE;
    private int offset;
    private boolean childOwnsBack;

    private NativeWearUi(Activity activity, boolean scroll, boolean childBack) {
        super(activity, null, android.R.attr.scrollViewStyle);
        setBackground(null);
        setFocusable(false);
        setClickable(false);
        setLongClickable(false);
        setImportantForAccessibility(IMPORTANT_FOR_ACCESSIBILITY_NO);
        setHorizontalScrollBarEnabled(false);
        setVerticalScrollBarEnabled(scroll);
        setScrollbarFadingEnabled(true);
        childOwnsBack = childBack;
    }

    // Call only on a verified OEM window, before the first decor/content access.
    @SuppressWarnings("deprecation")
    public static boolean requestSwipe(Activity activity) {
        Window w = activity.getWindow();
        if (!activity.getResources().getConfiguration().isScreenRound()
                || w.hasFeature(Window.FEATURE_ACTION_BAR)) return false;
        return w.hasFeature(Window.FEATURE_SWIPE_TO_DISMISS)
                || activity.requestWindowFeature(Window.FEATURE_SWIPE_TO_DISMISS);
    }

    // Invoke after setContentView. Require an overlay-friendly content container.
    public static NativeWearUi attach(Activity activity, boolean scroll, boolean childBack) {
        if (!activity.getResources().getConfiguration().isScreenRound()) return null;
        View content = activity.findViewById(android.R.id.content);
        if (!(content instanceof FrameLayout)) return null;
        FrameLayout host = (FrameLayout) content;
        NativeWearUi existing = find(host);
        if (existing != null) return existing;
        NativeWearUi bridge = new NativeWearUi(activity, scroll, childBack);
        host.addView(bridge, ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.MATCH_PARENT);
        if (focused.get() == null) focused = new WeakReference<>(bridge);
        return bridge;
    }

    // Prefer the instance when the caller knows its Activity. The shortcuts are
    // for a single foreground Compose host whose draw callback has no View.
    @Override protected void onAttachedToWindow() {
        super.onAttachedToWindow();
        if (hasWindowFocus()) focused = new WeakReference<>(this);
    }

    @Override public void onWindowFocusChanged(boolean hasFocus) {
        super.onWindowFocusChanged(hasFocus);
        if (hasFocus) focused = new WeakReference<>(this);
        else if (focused.get() == this) focused.clear();
    }

    @Override protected void onDetachedFromWindow() {
        if (focused.get() == this) focused.clear();
        super.onDetachedFromWindow();
    }

    public static boolean updateFocused(float position, float fraction) {
        NativeWearUi bridge = focused.get();
        return bridge != null && bridge.update(position, fraction);
    }

    private static NativeWearUi find(ViewGroup host) {
        for (int i = 0; i < host.getChildCount(); i++) {
            View child = host.getChildAt(i);
            if (child instanceof NativeWearUi) return (NativeWearUi) child;
        }
        return null;
    }

    public static void setFocusedChildBack(boolean enabled) {
        NativeWearUi bridge = focused.get();
        if (bridge != null) bridge.setChildBack(enabled);
    }

    public void setChildBack(boolean enabled) {
        childOwnsBack = enabled;
    }

    // An OEM SwipeDismissLayout checks its children before intercepting.
    @Override public boolean canScrollHorizontally(int direction) {
        return direction < 0 && childOwnsBack;
    }

    // position is normalized over the scrollable distance. fraction is visible/total.
    public boolean update(float position, float fraction) {
        if (!isAttachedToWindow() || !isVerticalScrollBarEnabled()
                || !Float.isFinite(position) || !Float.isFinite(fraction)
                || fraction <= 0f) return false;
        int nextExtent = Math.max(1, Math.min(RANGE, Math.round(fraction * RANGE)));
        int nextOffset = Math.round(Math.max(0f, Math.min(1f, position)) * (RANGE - nextExtent));
        if (nextExtent != extent || nextOffset != offset) {
            extent = nextExtent;
            offset = nextOffset;
            if (extent < RANGE) awakenScrollBars();
            postInvalidateOnAnimation();
        }
        return true;
    }

    @Override protected int computeVerticalScrollExtent() { return extent; }
    @Override protected int computeVerticalScrollOffset() { return offset; }
    @Override protected int computeVerticalScrollRange() { return RANGE; }
}
