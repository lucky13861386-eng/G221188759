package tw.xiabao.app;

import android.app.Activity;
import android.content.ActivityNotFoundException;
import android.content.ClipData;
import android.content.ClipboardManager;
import android.content.ContentResolver;
import android.content.ContentValues;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.net.Uri;
import android.os.Bundle;
import android.os.Environment;
import android.os.Handler;
import android.os.Looper;
import android.provider.MediaStore;
import android.util.TypedValue;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.webkit.JavascriptInterface;
import android.webkit.URLUtil;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.FrameLayout;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.ProgressBar;
import android.widget.TextView;
import android.widget.Toast;

import org.json.JSONObject;

import java.io.File;
import java.io.FileOutputStream;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

public class MainActivity extends Activity {
    private static final int REQ_FILE = 7;
    private static final int C_BG = 0xFFF5F4F1, C_INK = 0xFF16161A, C_SUB = 0xFF74747C, C_ACCENT = 0xFFE8541E;

    private final Handler ui = new Handler(Looper.getMainLooper());
    private final ExecutorService bg = Executors.newCachedThreadPool();
    private SharedPreferences prefs;
    private WebView web;
    private View connectView;
    private TextView title, detail;
    private ProgressBar spin;
    private Button retry;
    private String host, token;
    private boolean connecting, webReady, resumed;
    private int misses;
    private ValueCallback<Uri[]> fileCb;

    // ------------------------------------------------------------------ 畫面
    @Override
    protected void onCreate(Bundle b) {
        super.onCreate(b);
        prefs = getSharedPreferences("xiabao", MODE_PRIVATE);
        host = prefs.getString("host", null);
        token = prefs.getString("token", null);

        FrameLayout root = new FrameLayout(this);
        root.setBackgroundColor(C_BG);
        web = new WebView(this);
        web.setVisibility(View.INVISIBLE);
        setupWeb();
        root.addView(web, new FrameLayout.LayoutParams(-1, -1));
        connectView = buildConnectView();
        root.addView(connectView, new FrameLayout.LayoutParams(-1, -1));
        setContentView(root);
        cleanShareCache();
        connect();
    }

    private int dp(float v) {
        return (int) TypedValue.applyDimension(TypedValue.COMPLEX_UNIT_DIP, v, getResources().getDisplayMetrics());
    }

    private View buildConnectView() {
        LinearLayout col = new LinearLayout(this);
        col.setOrientation(LinearLayout.VERTICAL);
        col.setGravity(Gravity.CENTER_HORIZONTAL | Gravity.CENTER_VERTICAL);
        col.setPadding(dp(32), dp(48), dp(32), dp(48));
        col.setBackgroundColor(C_BG);
        col.setClickable(true);

        ImageView icon = new ImageView(this);
        icon.setImageResource(R.mipmap.ic_launcher);
        col.addView(icon, new LinearLayout.LayoutParams(dp(96), dp(96)));

        TextView name = text("蝦爆", 28, C_INK, true);
        name.setLetterSpacing(0.08f);
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(-2, -2);
        lp.topMargin = dp(14);
        col.addView(name, lp);

        TextView tag = text("蝦皮短影音・選品到分享一次完成", 14, C_SUB, false);
        lp = new LinearLayout.LayoutParams(-2, -2);
        lp.topMargin = dp(4);
        col.addView(tag, lp);

        spin = new ProgressBar(this);
        spin.setIndeterminateTintList(android.content.res.ColorStateList.valueOf(C_ACCENT));
        lp = new LinearLayout.LayoutParams(dp(36), dp(36));
        lp.topMargin = dp(44);
        col.addView(spin, lp);

        title = text("", 18, C_INK, true);
        lp = new LinearLayout.LayoutParams(-2, -2);
        lp.topMargin = dp(18);
        col.addView(title, lp);

        detail = text("", 14.5f, C_SUB, false);
        detail.setLineSpacing(dp(4), 1f);
        lp = new LinearLayout.LayoutParams(-1, -2);
        lp.topMargin = dp(10);
        col.addView(detail, lp);

        retry = new Button(this);
        retry.setText("再找一次");
        retry.setAllCaps(false);
        retry.setTextColor(Color.WHITE);
        retry.setTextSize(16);
        retry.setTypeface(Typeface.DEFAULT_BOLD);
        GradientDrawable g = new GradientDrawable();
        g.setColor(C_ACCENT);
        g.setCornerRadius(dp(14));
        retry.setBackground(g);
        retry.setStateListAnimator(null);
        retry.setOnClickListener(new View.OnClickListener() { @Override public void onClick(View v) { connect(); }});
        lp = new LinearLayout.LayoutParams(-1, dp(52));
        lp.topMargin = dp(28);
        col.addView(retry, lp);
        return col;
    }

    private TextView text(String s, float sp, int color, boolean bold) {
        TextView t = new TextView(this);
        t.setText(s);
        t.setTextSize(sp);
        t.setTextColor(color);
        t.setGravity(Gravity.CENTER);
        if (bold) t.setTypeface(Typeface.DEFAULT_BOLD);
        return t;
    }

    private void showStatus(String t, String d, boolean busy) {
        connectView.setVisibility(View.VISIBLE);
        title.setText(t);
        detail.setText(d);
        detail.setGravity(d.contains("\n") ? Gravity.START : Gravity.CENTER);
        spin.setVisibility(busy ? View.VISIBLE : View.INVISIBLE);
        retry.setVisibility(busy ? View.GONE : View.VISIBLE);
    }

    // ------------------------------------------------------------------ 連線
    private void connect() {
        if (connecting) return;
        connecting = true;
        webReady = false;
        showStatus("正在找你的電腦…", "手機和電腦要連同一個 Wi-Fi", true);
        bg.execute(new Runnable() { @Override public void run() {
            String ip = null;
            JSONObject h = null;
            if (host != null && (h = Discovery.hello(host, token)) != null) ip = host;
            if (ip == null) {
                ip = Discovery.find(MainActivity.this);
                if (ip != null) h = Discovery.hello(ip, token);
            }
            if (ip == null || h == null) {
                ui.post(new Runnable() { @Override public void run() { notFound(); }});
                return;
            }
            if (token == null || !h.optBoolean("authed")) {
                try {
                    JSONObject p = new JSONObject(Discovery.get("http://" + ip + ":" + Discovery.APP_PORT + "/api/pair", 4000));
                    token = p.getString("token");
                } catch (Discovery.HttpError e) {
                    String msg = "電腦拒絕連線";
                    try { msg = new JSONObject(e.body).optString("error", msg); } catch (Exception ignored) { }
                    final String m = msg;
                    ui.post(new Runnable() { @Override public void run() { connecting = false; showStatus("還不能連線", m, false); }});
                    return;
                } catch (Exception e) {
                    ui.post(new Runnable() { @Override public void run() { notFound(); }});
                    return;
                }
            }
            host = ip;
            prefs.edit().putString("host", host).putString("token", token).apply();
            final String pc = h.optString("name", "電腦");
            ui.post(new Runnable() { @Override public void run() {
                showStatus("已找到「" + pc + "」", "正在打開…", true);
                web.loadUrl("http://" + host + ":" + Discovery.APP_PORT + "/?t=" + Uri.encode(token) + "&app=1");
            }});
        }});
    }

    private void notFound() {
        connecting = false;
        showStatus("找不到電腦",
                "1. 電腦要開機，並連上家裡的 Wi-Fi\n"
                        + "2. 手機也要連同一個 Wi-Fi（不是行動網路）\n"
                        + "3. 電腦第一次使用：雙擊桌面「蝦爆 APP」一次，之後開機會自動執行\n\n"
                        + "APP 會每 10 秒自動再找一次。", false);
        ui.postDelayed(new Runnable() { @Override public void run() { if (resumed && !connecting && !webReady) connect(); }}, 10000);
    }

    private final Runnable heartbeat = new Runnable() {
        @Override public void run() {
            if (!resumed || !webReady || host == null) return;
            bg.execute(new Runnable() { @Override public void run() {
                boolean ok = Discovery.hello(host, null) != null;
                ui.post(new Runnable() { @Override public void run() {
                    misses = ok ? 0 : misses + 1;
                    if (misses >= 2) { misses = 0; connect(); } else ui.postDelayed(heartbeat, 15000);
                }});
            }});
        }
    };

    @Override protected void onResume() {
        super.onResume();
        resumed = true;
        if (webReady) { ui.removeCallbacks(heartbeat); ui.post(heartbeat); }
        else if (!connecting) connect();
    }

    @Override protected void onPause() {
        super.onPause();
        resumed = false;
        ui.removeCallbacks(heartbeat);
    }

    // ------------------------------------------------------------------ WebView
    private void setupWeb() {
        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setMediaPlaybackRequiresUserGesture(false);
        s.setAllowFileAccess(false);
        s.setTextZoom(100);
        s.setUserAgentString(s.getUserAgentString() + " XiaBaoApp/1");
        web.setBackgroundColor(C_BG);
        web.setOverScrollMode(View.OVER_SCROLL_NEVER);
        web.addJavascriptInterface(new Bridge(), "XiaBao");
        web.setWebViewClient(new WebViewClient() {
            @Override public boolean shouldOverrideUrlLoading(WebView v, WebResourceRequest r) {
                Uri u = r.getUrl();
                if (host != null && host.equals(u.getHost())) return false;
                try { startActivity(new Intent(Intent.ACTION_VIEW, u)); } catch (ActivityNotFoundException ignored) { }
                return true;
            }

            @Override public void onPageFinished(WebView v, String url) {
                if (!connecting) return;
                connecting = false;
                webReady = true;
                web.setVisibility(View.VISIBLE);
                connectView.setVisibility(View.GONE);
                ui.removeCallbacks(heartbeat);
                ui.postDelayed(heartbeat, 15000);
            }

            @Override public void onReceivedError(WebView v, WebResourceRequest r, WebResourceError e) {
                if (!r.isForMainFrame()) return;
                connecting = false;
                webReady = false;
                web.setVisibility(View.INVISIBLE);
                showStatus("連線中斷", "正在重新連線…", true);
                ui.postDelayed(new Runnable() { @Override public void run() { connect(); }}, 3000);
            }
        });
        web.setWebChromeClient(new WebChromeClient() {
            @Override public boolean onShowFileChooser(WebView v, ValueCallback<Uri[]> cb, FileChooserParams p) {
                if (fileCb != null) fileCb.onReceiveValue(null);
                fileCb = cb;
                String accept = String.join(",", p.getAcceptTypes()).toLowerCase();
                Intent i = new Intent(Intent.ACTION_GET_CONTENT);
                i.addCategory(Intent.CATEGORY_OPENABLE);
                i.setType(accept.contains("image") || accept.contains(".jpg") ? "image/*" : "*/*");
                if (p.getMode() == FileChooserParams.MODE_OPEN_MULTIPLE) i.putExtra(Intent.EXTRA_ALLOW_MULTIPLE, true);
                try {
                    startActivityForResult(Intent.createChooser(i, "選擇檔案"), REQ_FILE);
                } catch (ActivityNotFoundException e) {
                    fileCb = null;
                    return false;
                }
                return true;
            }
        });
        web.setDownloadListener(new android.webkit.DownloadListener() { @Override public void onDownloadStart(String url, String ua, String cd, String mime, long len) { saveToGallery(url, URLUtil.guessFileName(url, cd, mime)); }});
    }

    @Override protected void onActivityResult(int req, int res, Intent data) {
        super.onActivityResult(req, res, data);
        if (req != REQ_FILE || fileCb == null) return;
        Uri[] out = null;
        if (res == RESULT_OK && data != null) {
            if (data.getClipData() != null) {
                ClipData c = data.getClipData();
                out = new Uri[c.getItemCount()];
                for (int k = 0; k < out.length; k++) out[k] = c.getItemAt(k).getUri();
            } else if (data.getData() != null) {
                out = new Uri[]{data.getData()};
            }
        }
        fileCb.onReceiveValue(out);
        fileCb = null;
    }

    @Override public void onBackPressed() {
        if (!webReady) { super.onBackPressed(); return; }
        web.evaluateJavascript("(window.xbBack && window.xbBack()) ? 1 : 0", new ValueCallback<String>() {
            @Override public void onReceiveValue(String r) { if (!"1".equals(r)) moveTaskToBack(true); }
        });
    }

    // ------------------------------------------------------------------ 分享／下載
    private File download(String url, String name) throws Exception {
        File dir = new File(getCacheDir(), "share");
        dir.mkdirs();
        String safe = name.replaceAll("[\\\\/:*?\"<>|]", "_");
        File out = new File(dir, safe);
        File tmp = new File(dir, safe + ".part");
        HttpURLConnection c = (HttpURLConnection) new URL(url).openConnection();
        c.setConnectTimeout(5000);
        c.setReadTimeout(30000);
        try (InputStream in = c.getInputStream(); OutputStream os = new FileOutputStream(tmp)) {
            byte[] b = new byte[1 << 16];
            int r;
            while ((r = in.read(b)) > 0) os.write(b, 0, r);
        } finally {
            c.disconnect();
        }
        if (out.exists()) out.delete();
        if (!tmp.renameTo(out)) throw new Exception("存檔失敗");
        return out;
    }

    private void cleanShareCache() {
        File[] fs = new File(getCacheDir(), "share").listFiles();
        if (fs == null) return;
        long old = System.currentTimeMillis() - 2L * 24 * 3600 * 1000;
        for (File f : fs) if (f.lastModified() < old) f.delete();
    }

    private void copyText(String text) {
        ClipboardManager cm = (ClipboardManager) getSystemService(Context.CLIPBOARD_SERVICE);
        cm.setPrimaryClip(ClipData.newPlainText("蝦爆說明文字", text));
    }

    private void toast(String s) {
        Toast.makeText(this, s, Toast.LENGTH_LONG).show();
    }

    private void shareVideo(String url, String caption, String name, String folder) {
        copyText(caption);
        toast("說明文字已複製，影片準備中…");
        bg.execute(new Runnable() { @Override public void run() {
            try {
                File f = download(url, name);
                ui.post(new Runnable() { @Override public void run() {
                    Uri u = VideoProvider.uriFor(f);
                    Intent send = new Intent(Intent.ACTION_SEND);
                    send.setType("video/mp4");
                    send.putExtra(Intent.EXTRA_STREAM, u);
                    send.putExtra(Intent.EXTRA_TEXT, caption);
                    send.setClipData(ClipData.newRawUri("video", u));
                    send.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION);
                    Intent chooser = Intent.createChooser(send, "選「蝦皮購物」");
                    chooser.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION);
                    startActivity(chooser);
                    web.evaluateJavascript("window.xbShared && window.xbShared(" + JSONObject.quote(folder) + ")", null);
                }});
            } catch (Exception e) {
                ui.post(new Runnable() { @Override public void run() { toast("影片下載失敗，請確認電腦還開著：" + e.getMessage()); }});
            }
        }});
    }

    private void saveToGallery(String url, String name) {
        toast("下載中…");
        bg.execute(new Runnable() { @Override public void run() {
            try {
                File f = download(url, name);
                ContentResolver cr = getContentResolver();
                ContentValues v = new ContentValues();
                v.put(MediaStore.MediaColumns.DISPLAY_NAME, f.getName());
                v.put(MediaStore.MediaColumns.MIME_TYPE, "video/mp4");
                v.put(MediaStore.MediaColumns.RELATIVE_PATH, Environment.DIRECTORY_MOVIES + "/蝦爆");
                Uri dest = cr.insert(MediaStore.Video.Media.EXTERNAL_CONTENT_URI, v);
                if (dest == null) throw new Exception("相簿不能寫入");
                try (InputStream in = new java.io.FileInputStream(f); OutputStream os = cr.openOutputStream(dest)) {
                    byte[] b = new byte[1 << 16];
                    int r;
                    while ((r = in.read(b)) > 0) os.write(b, 0, r);
                }
                f.delete();
                ui.post(new Runnable() { @Override public void run() { toast("已存到相簿（Movies／蝦爆）"); }});
            } catch (Exception e) {
                ui.post(new Runnable() { @Override public void run() { toast("下載失敗：" + e.getMessage()); }});
            }
        }});
    }

    /** 給網頁呼叫的功能（只在 APP 裡有）。 */
    final class Bridge {
        @JavascriptInterface public void copy(String text) { ui.post(new Runnable() { @Override public void run() { copyText(text); }}); }

        @JavascriptInterface public void share(String url, String caption, String name, String folder) {
            if (!isOurs(url)) return;
            ui.post(new Runnable() { @Override public void run() { shareVideo(url, caption, name, folder); }});
        }

        @JavascriptInterface public void download(String url, String name) {
            if (!isOurs(url)) return;
            ui.post(new Runnable() { @Override public void run() { saveToGallery(url, name); }});
        }

        @JavascriptInterface public String version() { return "1.0"; }

        private boolean isOurs(String url) {
            return host != null && host.equals(Uri.parse(url).getHost());
        }
    }

    @Override protected void onDestroy() {
        bg.shutdownNow();
        ((ViewGroup) web.getParent()).removeView(web);
        web.destroy();
        super.onDestroy();
    }
}
