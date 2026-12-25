package com.fusrodovah.tempestread;

import android.annotation.SuppressLint;
import android.app.Activity;
import android.content.Intent;
import android.graphics.Color;
import android.net.Uri;
import android.os.Bundle;
import android.util.Log;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.view.WindowManager;
import android.webkit.RenderProcessGoneDetail;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.FrameLayout;
import android.widget.ProgressBar;
import android.widget.TextView;

import androidx.core.graphics.Insets;
import androidx.core.graphics.ColorUtils;
import androidx.core.view.ViewCompat;
import androidx.core.view.WindowCompat;
import androidx.core.view.WindowInsetsCompat;
import androidx.core.view.WindowInsetsControllerCompat;

/** The window: TempestRead's page in a WebView, with the back key, the system bars and the file choosers. */
public class MainActivity extends Activity {
    private static final int PICTURE = 8;
    final Files files = new Files(this);
    private FrameLayout root;
    private WebView web;
    private String address;
    private boolean reading;
    private ValueCallback<Uri[]> picture;

    @Override
    protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        Host.activity = this;
        WindowCompat.setDecorFitsSystemWindows(getWindow(), false);
        getWindow().getAttributes().layoutInDisplayCutoutMode = WindowManager.LayoutParams.LAYOUT_IN_DISPLAY_CUTOUT_MODE_SHORT_EDGES;
        root = new FrameLayout(this);
        root.setBackgroundColor(getColor(R.color.base));
        root.addView(new ProgressBar(this), new FrameLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT, Gravity.CENTER));
        ViewCompat.setOnApplyWindowInsetsListener(root, (view, insets) -> {
            int kinds = WindowInsetsCompat.Type.displayCutout() | WindowInsetsCompat.Type.ime() | (reading ? 0 : WindowInsetsCompat.Type.systemBars());
            Insets room = insets.getInsets(kinds);
            view.setPadding(room.left, room.top, room.right, room.bottom);
            return WindowInsetsCompat.CONSUMED;
        });
        setContentView(root);
        Intent given = saved == null ? getIntent() : null;
        new Thread(() -> {
            try {
                String found = Host.start();
                open(given);
                runOnUiThread(() -> show(found));
            } catch (RuntimeException problem) {
                Log.e("TempestRead", "The program did not start", problem);
                runOnUiThread(() -> failed(problem));
            }
        }, "start").start();
    }

    private void failed(Throwable problem) {
        TextView text = new TextView(this);
        text.setPadding(48, 96, 48, 48);
        text.setTextIsSelectable(true);
        text.setText("TempestRead could not start.\n\n" + problem.getMessage());
        root.removeAllViews();
        root.addView(text);
    }

    /** A file from another app ("Open with"): copied, then opened by the page. */
    private void open(Intent intent) {
        if (intent == null || !Intent.ACTION_VIEW.equals(intent.getAction()) || intent.getData() == null) return;
        String copied = files.bring(intent.getData(), new java.io.File(Host.module().callAttr("books").toString()));
        if (copied != null) Host.module().callAttr("open_file", copied);
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        new Thread(() -> { Host.start(); open(intent); }, "open").start();
    }

    @SuppressLint("SetJavaScriptEnabled")
    private void show(String found) {
        if (isDestroyed()) return;
        address = found;
        WebView.setWebContentsDebuggingEnabled(BuildConfig.DEBUG);
        web = new WebView(this);
        web.setBackgroundColor(Color.TRANSPARENT);
        web.setOverScrollMode(View.OVER_SCROLL_NEVER);
        WebSettings settings = web.getSettings();
        settings.setJavaScriptEnabled(true);
        settings.setDomStorageEnabled(true);
        settings.setAllowFileAccess(false);
        settings.setAllowContentAccess(false);
        settings.setTextZoom(100);
        web.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                return !request.getUrl().toString().startsWith(address.substring(0, address.lastIndexOf('/')));
            }

            @Override
            public boolean onRenderProcessGone(WebView view, RenderProcessGoneDetail detail) {
                recreate();
                return true;
            }
        });
        web.setWebChromeClient(new WebChromeClient() {
            @Override
            public boolean onShowFileChooser(WebView view, ValueCallback<Uri[]> answer, FileChooserParams params) {
                if (picture != null) picture.onReceiveValue(null);
                picture = answer;
                startActivityForResult(params.createIntent(), PICTURE);
                return true;
            }
        });
        root.removeAllViews();
        root.addView(web);
        web.loadUrl(found);
    }

    void tell(String script) {
        runOnUiThread(() -> { if (web != null) web.evaluateJavascript(script, null); });
    }

    void screen(boolean nowReading, String background) {
        int color = Color.parseColor(background);
        root.setBackgroundColor(color);
        WindowInsetsControllerCompat bars = WindowCompat.getInsetsController(getWindow(), root);
        boolean light = ColorUtils.calculateLuminance(color) > 0.5;
        bars.setAppearanceLightStatusBars(light);
        bars.setAppearanceLightNavigationBars(light);
        if (nowReading != reading) {
            reading = nowReading;
            bars.setSystemBarsBehavior(WindowInsetsControllerCompat.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE);
            if (reading) bars.hide(WindowInsetsCompat.Type.systemBars()); else bars.show(WindowInsetsCompat.Type.systemBars());
            if (reading) getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
            else getWindow().clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
            ViewCompat.requestApplyInsets(root);
        }
    }

    @Override
    protected void onActivityResult(int request, int result, Intent data) {
        if (request == Files.REQUEST) files.answered(result, data);
        else if (request == PICTURE && picture != null) {
            picture.onReceiveValue(WebChromeClient.FileChooserParams.parseResult(result, data));
            picture = null;
        }
    }

    /** The page closes what is open first (dialog, panel, book), then goes back a page, then the app goes away. */
    @Override
    @SuppressWarnings("deprecation")
    @SuppressLint("GestureBackNavigation")
    public void onBackPressed() {
        if (web == null) { super.onBackPressed(); return; }
        web.evaluateJavascript("window.appBack ? window.appBack() : false", done -> {
            if ("true".equals(done)) return;
            if (web.canGoBack()) web.goBack(); else moveTaskToBack(true);
        });
    }

    @Override
    protected void onDestroy() {
        if (Host.activity == this) Host.activity = null;
        if (web != null) { root.removeAllViews(); web.destroy(); web = null; }
        super.onDestroy();
    }
}
