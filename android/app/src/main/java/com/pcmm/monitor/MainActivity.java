package com.pcmm.monitor;

import android.annotation.SuppressLint;
import android.content.Intent;
import android.content.SharedPreferences;
import android.graphics.Color;
import android.graphics.Typeface;
import android.net.Uri;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.text.InputType;
import android.util.TypedValue;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.webkit.CookieManager;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.ProgressBar;
import android.widget.TextView;
import android.widget.Toast;

import androidx.activity.OnBackPressedCallback;
import androidx.activity.result.ActivityResultLauncher;
import androidx.appcompat.app.AlertDialog;
import androidx.appcompat.app.AppCompatActivity;

import com.journeyapps.barcodescanner.ScanContract;
import com.journeyapps.barcodescanner.ScanOptions;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.net.HttpURLConnection;
import java.net.URL;
import java.net.URLEncoder;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * App PC Monitor: membuka dashboard PC Monitor Master.
 * Ia mencari sendiri alamat yang berfungsi: WiFi sekolah dahulu, kemudian link luar sekolah
 * (link luar sekolah terkini dibaca daripada mesej yang dipin oleh bot Telegram cikgu).
 */
public class MainActivity extends AppCompatActivity {
    private static final int TEAL = Color.parseColor("#0F766E");
    private static final Pattern TUNNEL = Pattern.compile("https://[a-z0-9-]+\\.trycloudflare\\.com");

    private SharedPreferences prefs;
    private WebView web;
    private LinearLayout panel;
    private ProgressBar progress;
    private TextView title, message;
    private LinearLayout buttons;
    private String currentBase;
    private String sharedUrl;
    private boolean connecting;
    private final ExecutorService exec = Executors.newSingleThreadExecutor();
    private final Handler ui = new Handler(Looper.getMainLooper());

    private final ActivityResultLauncher<ScanOptions> scanner =
            registerForActivityResult(new ScanContract(), result -> {
                if (result.getContents() != null) handleQr(result.getContents());
            });

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        prefs = getSharedPreferences("pcmm", MODE_PRIVATE);
        buildUi();
        handleShare(getIntent());
        getOnBackPressedDispatcher().addCallback(this, new OnBackPressedCallback(true) {
            @Override
            public void handleOnBackPressed() {
                if (web.getVisibility() == View.VISIBLE && web.canGoBack()) {
                    web.goBack();
                } else {
                    showMenu();
                }
            }
        });
        if (hasConfig()) connect();
        else showWelcome();
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        handleShare(intent);
        if (sharedUrl != null && currentBase != null) loadDashboard(currentBase);
    }

    @Override
    protected void onPause() {
        super.onPause();
        CookieManager.getInstance().flush();
    }

    // ------------------------------------------------------------------ UI
    private int dp(int v) {
        return (int) TypedValue.applyDimension(TypedValue.COMPLEX_UNIT_DIP, v, getResources().getDisplayMetrics());
    }

    @SuppressLint("SetJavaScriptEnabled")
    private void buildUi() {
        FrameLayout root = new FrameLayout(this);
        web = new WebView(this);
        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setDatabaseEnabled(true);
        s.setMediaPlaybackRequiresUserGesture(true);
        CookieManager.getInstance().setAcceptCookie(true);
        web.setWebChromeClient(new WebChromeClient()); // membolehkan confirm()/prompt() dashboard
        web.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest req) {
                Uri uri = req.getUrl();
                if (currentBase != null && uri.toString().startsWith(currentBase)) return false;
                try {
                    startActivity(new Intent(Intent.ACTION_VIEW, uri)); // t.me, link luar dll.
                } catch (Exception ignored) {
                }
                return true;
            }

            @Override
            public void onReceivedError(WebView view, WebResourceRequest req, WebResourceError err) {
                if (req.isForMainFrame()) connect(); // cuba alamat lain
            }
        });
        web.setDownloadListener((url, ua, cd, mime, len) -> {
            try {
                startActivity(new Intent(Intent.ACTION_VIEW, Uri.parse(url)));
            } catch (Exception ignored) {
            }
        });
        web.setVisibility(View.GONE);
        root.addView(web, new FrameLayout.LayoutParams(-1, -1));

        panel = new LinearLayout(this);
        panel.setOrientation(LinearLayout.VERTICAL);
        panel.setGravity(Gravity.CENTER);
        panel.setPadding(dp(28), dp(28), dp(28), dp(28));

        ImageView logo = new ImageView(this);
        logo.setImageResource(R.mipmap.ic_launcher);
        panel.addView(logo, new LinearLayout.LayoutParams(dp(84), dp(84)));

        title = new TextView(this);
        title.setTextSize(22);
        title.setTypeface(Typeface.DEFAULT_BOLD);
        title.setGravity(Gravity.CENTER);
        title.setPadding(0, dp(16), 0, dp(6));
        panel.addView(title);

        message = new TextView(this);
        message.setTextSize(15);
        message.setGravity(Gravity.CENTER);
        message.setPadding(0, 0, 0, dp(18));
        panel.addView(message);

        progress = new ProgressBar(this);
        panel.addView(progress);

        buttons = new LinearLayout(this);
        buttons.setOrientation(LinearLayout.VERTICAL);
        panel.addView(buttons, new LinearLayout.LayoutParams(-1, -2));

        root.addView(panel, new FrameLayout.LayoutParams(-1, -1));
        setContentView(root);
    }

    private void showPanel(String t, String m, boolean busy) {
        web.setVisibility(View.GONE);
        panel.setVisibility(View.VISIBLE);
        title.setText(t);
        message.setText(m);
        progress.setVisibility(busy ? View.VISIBLE : View.GONE);
        buttons.removeAllViews();
    }

    private void addButton(String label, boolean primary, View.OnClickListener l) {
        Button b = new Button(this);
        b.setText(label);
        b.setAllCaps(false);
        b.setTextSize(16);
        if (primary) {
            b.setBackgroundColor(TEAL);
            b.setTextColor(Color.WHITE);
        }
        b.setOnClickListener(l);
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(-1, dp(54));
        lp.topMargin = dp(10);
        buttons.addView(b, lp);
    }

    private void showWelcome() {
        showPanel("PC Monitor Master",
                "Di PC guru, buka dashboard > Tetapan > App phone, kemudian imbas kod QR.", false);
        addButton("📷  Imbas QR", true, v -> scan());
        addButton("Taip alamat PC guru", false, v -> manualEntry());
    }

    private void showError() {
        showPanel("Tidak dapat sambung",
                "Pastikan PC guru hidup.\n\nDi sekolah: phone mesti guna WiFi sekolah.\n"
                        + "Di luar sekolah: hidupkan 'Akses dari luar sekolah' di Tetapan dashboard.", false);
        addButton("🔄  Cuba lagi", true, v -> connect());
        addButton("📷  Imbas QR semula", false, v -> scan());
        addButton("Taip alamat PC guru", false, v -> manualEntry());
    }

    private void showMenu() {
        new AlertDialog.Builder(this)
                .setTitle("PC Monitor")
                .setItems(new String[]{"🔄 Muat semula", "📷 Tukar sambungan (imbas QR)", "Keluar"}, (d, which) -> {
                    if (which == 0) connect();
                    else if (which == 1) scan();
                    else finish();
                })
                .show();
    }

    private void scan() {
        ScanOptions o = new ScanOptions();
        o.setDesiredBarcodeFormats(ScanOptions.QR_CODE);
        o.setPrompt("Imbas QR di dashboard: Tetapan > App phone");
        o.setBeepEnabled(false);
        o.setOrientationLocked(false);
        scanner.launch(o);
    }

    private void manualEntry() {
        EditText input = new EditText(this);
        input.setHint("contoh: 192.168.1.10");
        input.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_URI);
        input.setText(prefs.getString("lan", "").replace("http://", ""));
        FrameLayout box = new FrameLayout(this);
        box.setPadding(dp(20), dp(8), dp(20), 0);
        box.addView(input, new FrameLayout.LayoutParams(-1, ViewGroup.LayoutParams.WRAP_CONTENT));
        new AlertDialog.Builder(this)
                .setTitle("Alamat PC guru")
                .setView(box)
                .setPositiveButton("Sambung", (d, w) -> {
                    String url = normalize(input.getText().toString());
                    if (url == null) return;
                    prefs.edit().putString("lan", url).putString("last", url).apply();
                    connect();
                })
                .setNegativeButton("Batal", null)
                .show();
    }

    // ------------------------------------------------------------------ sambungan
    private boolean hasConfig() {
        return prefs.contains("lan") || prefs.contains("remote");
    }

    static String normalize(String text) {
        String t = text.trim();
        if (t.isEmpty()) return null;
        if (t.endsWith("/")) t = t.substring(0, t.length() - 1);
        if (!t.startsWith("http://") && !t.startsWith("https://")) t = "http://" + t;
        String hostPart = t.substring(t.indexOf("://") + 3);
        if (t.startsWith("http://") && !hostPart.contains(":")) t = t + ":8000";
        return t;
    }

    private void handleQr(String text) {
        try {
            if (text.startsWith("PCMM:")) {
                JSONObject o = new JSONObject(text.substring(5));
                SharedPreferences.Editor e = prefs.edit().clear();
                if (!o.isNull("lan")) e.putString("lan", o.getString("lan"));
                if (!o.isNull("remote")) e.putString("remote", o.getString("remote"));
                JSONArray tg = o.optJSONArray("tg");
                if (tg != null && tg.length() == 2) {
                    e.putString("tg_token", tg.getString(0)).putString("tg_chat", tg.getString(1));
                }
                e.apply();
            } else if (text.startsWith("http")) {
                prefs.edit().putString("lan", normalize(text)).apply();
            } else {
                Toast.makeText(this, "Ini bukan QR PC Monitor Master", Toast.LENGTH_LONG).show();
                return;
            }
            connect();
        } catch (Exception e) {
            Toast.makeText(this, "QR tidak sah", Toast.LENGTH_LONG).show();
        }
    }

    private void connect() {
        if (connecting) return;
        if (!hasConfig()) {
            showWelcome();
            return;
        }
        connecting = true;
        showPanel("Menyambung…", "Mencari PC guru", true);
        exec.execute(() -> {
            String found = findServer();
            ui.post(() -> {
                connecting = false;
                if (found != null) loadDashboard(found);
                else showError();
            });
        });
    }

    /** Cuba alamat terakhir, WiFi sekolah, link luar, kemudian link terkini dari Telegram. */
    private String findServer() {
        List<String> candidates = new ArrayList<>();
        for (String k : new String[]{"last", "lan", "remote"}) {
            String v = prefs.getString(k, null);
            if (v != null && !candidates.contains(v)) candidates.add(v);
        }
        for (String c : candidates) {
            if (healthy(c)) return c;
        }
        String fresh = remoteFromTelegram();
        if (fresh != null && !candidates.contains(fresh)) {
            prefs.edit().putString("remote", fresh).apply();
            if (healthy(fresh)) return fresh;
        }
        return null;
    }

    private static String httpGet(String url, int timeoutMs) throws Exception {
        HttpURLConnection c = (HttpURLConnection) new URL(url).openConnection();
        c.setConnectTimeout(timeoutMs);
        c.setReadTimeout(timeoutMs);
        try {
            if (c.getResponseCode() != 200) return null;
            StringBuilder sb = new StringBuilder();
            try (BufferedReader r = new BufferedReader(new InputStreamReader(c.getInputStream(), StandardCharsets.UTF_8))) {
                String line;
                while ((line = r.readLine()) != null) sb.append(line);
            }
            return sb.toString();
        } finally {
            c.disconnect();
        }
    }

    private static boolean healthy(String base) {
        try {
            String body = httpGet(base + "/healthz", base.startsWith("https") ? 6000 : 2500);
            return body != null && body.contains("pcmm");
        } catch (Exception e) {
            return false;
        }
    }

    private String remoteFromTelegram() {
        String token = prefs.getString("tg_token", null);
        String chat = prefs.getString("tg_chat", null);
        if (token == null || chat == null) return null;
        try {
            String body = httpGet("https://api.telegram.org/bot" + token + "/getChat?chat_id="
                    + URLEncoder.encode(chat, "UTF-8"), 8000);
            if (body == null) return null;
            JSONObject pinned = new JSONObject(body).getJSONObject("result").optJSONObject("pinned_message");
            if (pinned == null) return null;
            Matcher m = TUNNEL.matcher(pinned.optString("text", ""));
            return m.find() ? m.group() : null;
        } catch (Exception e) {
            return null;
        }
    }

    private void loadDashboard(String base) {
        currentBase = base;
        prefs.edit().putString("last", base).apply();
        String url = base + "/";
        if (sharedUrl != null) {
            try {
                url += "?url=" + URLEncoder.encode(sharedUrl, "UTF-8");
            } catch (Exception ignored) {
            }
            sharedUrl = null;
        }
        panel.setVisibility(View.GONE);
        web.setVisibility(View.VISIBLE);
        web.loadUrl(url);
    }

    private void handleShare(Intent intent) {
        if (intent == null || !Intent.ACTION_SEND.equals(intent.getAction())) return;
        String text = intent.getStringExtra(Intent.EXTRA_TEXT);
        if (text == null) return;
        Matcher m = Pattern.compile("https?://\\S+").matcher(text);
        if (m.find()) {
            sharedUrl = m.group();
            Toast.makeText(this, "Link diterima. Pilih PC dan tekan Hantar.", Toast.LENGTH_LONG).show();
        }
    }
}
