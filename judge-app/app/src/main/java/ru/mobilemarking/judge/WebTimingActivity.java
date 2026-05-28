package ru.mobilemarking.judge;

import android.app.Activity;
import android.os.Bundle;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.webkit.CookieManager;
import android.webkit.WebChromeClient;
import android.view.View;
import android.graphics.Color;

public class WebTimingActivity extends Activity {
    private WebView web;

    @Override protected void onCreate(Bundle b) {
        super.onCreate(b);
        try {
            getWindow().setStatusBarColor(Color.rgb(245, 247, 251));
            getWindow().setNavigationBarColor(Color.rgb(245, 247, 251));
            getWindow().getDecorView().setSystemUiVisibility(View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR);
        } catch (Exception ignored) {}

        web = new WebView(this);
        web.clearCache(true);
        web.clearHistory();
        CookieManager.getInstance().removeAllCookies(null);
        setContentView(web);

        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setDatabaseEnabled(true);
        s.setLoadWithOverviewMode(true);
        s.setUseWideViewPort(true);
        s.setBuiltInZoomControls(false);
        s.setDisplayZoomControls(false);
        s.setCacheMode(WebSettings.LOAD_NO_CACHE);

        web.setWebViewClient(new WebViewClient());
        web.setWebChromeClient(new WebChromeClient());

        String url = getIntent().getStringExtra("url");
        if (url == null || url.trim().isEmpty()) url = "about:blank";
        if (url.startsWith("http")) {
            String sep = url.contains("?") ? "&" : "?";
            url = url + sep + "app=1&_=" + System.currentTimeMillis();
        }
        web.loadUrl(url);
    }

    @Override public void onBackPressed() {
        if (web != null && web.canGoBack()) web.goBack();
        else super.onBackPressed();
    }
}
