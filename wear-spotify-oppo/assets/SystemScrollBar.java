package local.wear;

import android.app.Activity;
import android.graphics.Canvas;
import android.view.View;
import android.view.ViewGroup;
import java.lang.ref.WeakReference;

public final class SystemScrollBar extends View {
    private static WeakReference<SystemScrollBar> current = new WeakReference<>(null);
    private static final int RANGE = 100000;
    private int extent = RANGE;
    private int offset;
    private boolean hasPreviousPage;

    private SystemScrollBar(Activity activity) {
        super(activity, null, android.R.attr.scrollViewStyle);
        setBackground(null);
        setFocusable(false);
        setClickable(false);
        setImportantForAccessibility(IMPORTANT_FOR_ACCESSIBILITY_NO);
        setHorizontalScrollBarEnabled(false);
        setVerticalScrollBarEnabled(true);
        setScrollbarFadingEnabled(false);
    }

    public static void attach(Activity activity) {
        if (!activity.getResources().getConfiguration().isScreenRound()) return;
        ViewGroup content = activity.findViewById(android.R.id.content);
        SystemScrollBar view = new SystemScrollBar(activity);
        content.addView(view, ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT);
        current = new WeakReference<>(view);
    }

    // The attached view supplies the round system renderer and swipe handling.
    // Each Compose indicator owns its canvas, clipping and transition opacity.
    @Override public void onDrawForeground(Canvas canvas) {}

    // Match OWW251's RoundScrollbarRenderer, including the display mask.
    public static float pagerStroke() {
        SystemScrollBar view = current.get();
        int width = view != null && view.getWidth() > 0 ? view.getWidth()
                : android.content.res.Resources.getSystem().getDisplayMetrics().widthPixels;
        return width * 0.018f;
    }

    public static float pagerInset() {
        android.content.res.Resources res = android.content.res.Resources.getSystem();
        int id = res.getIdentifier("circular_display_mask_thickness", "dimen", "android");
        return id == 0 ? 2f : res.getDimensionPixelSize(id);
    }

    // Finish expanding before the native track fades in, in either direction.
    private static final float HANDOFF = 0.85f;

    public static float pagerExpansion(float progress) {
        return Math.min(1f, Math.max(0f, progress / HANDOFF));
    }

    public static float nativeOpacity(float progress) {
        return Math.min(1f, Math.max(0f, (progress - HANDOFF) / (1f - HANDOFF)));
    }

    public static float pagerOpacity(float progress) {
        float track = 1f - 0.5f * pagerExpansion(progress);
        float incoming = 0.5f * nativeOpacity(progress);
        // The animated arc is composited over the native track.
        return (track - incoming) / (1f - incoming);
    }

    public static boolean drawIndicator(Canvas canvas, long size, float position, float fraction, float alpha) {
        SystemScrollBar view = current.get();
        if (view == null || !view.isLaidOut()) return false;
        // Spotify fades the thumb color as the pager dots move into its place.
        if (alpha <= 0f) return true;
        float width = Float.intBitsToFloat((int) (size >>> 32));
        float height = Float.intBitsToFloat((int) size);
        view.extent = Math.max(1, Math.min(RANGE, Math.round(fraction * RANGE)));
        view.offset = Math.round(Math.max(0f, Math.min(1f, position)) * (RANGE - view.extent));
        int saved = alpha >= 1f ? canvas.save() :
                canvas.saveLayerAlpha(null, Math.round(255f * alpha));
        try {
            canvas.translate(width - view.getWidth(), (height - view.getHeight()) / 2f);
            view.onDrawScrollBars(canvas);
        } finally {
            canvas.restoreToCount(saved);
        }
        return true;
    }

    public static void setNavigationStack(java.util.List<?> pages) {
        SystemScrollBar view = current.get();
        if (view != null) view.hasPreviousPage = pages.size() > 1;
    }

    // SwipeDismissLayout checks its children before taking over a right swipe.
    // Leave that gesture to Compose whenever it has a previous page to show.
    @Override public boolean canScrollHorizontally(int direction) {
        return direction < 0 && hasPreviousPage;
    }

    @Override protected int computeVerticalScrollExtent() { return extent; }
    @Override protected int computeVerticalScrollOffset() { return offset; }
    @Override protected int computeVerticalScrollRange() { return RANGE; }
}
