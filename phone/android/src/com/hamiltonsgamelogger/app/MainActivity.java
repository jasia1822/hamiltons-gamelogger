package com.hamiltonsgamelogger.app;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.ActivityNotFoundException;
import android.content.Intent;
import android.content.SharedPreferences;
import android.graphics.Color;
import android.graphics.Typeface;
import android.net.Uri;
import android.os.Bundle;
import android.text.InputType;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.webkit.JavascriptInterface;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

/**
 * GameLogger for Android: the GameLogger dashboard of a PC on the same Wi-Fi, opening on Live.
 * The PC's address comes from the "Connect" button on the PC's phone page (gamelogger://connect?u=...),
 * or is typed in. Nothing leaves the home network: the app only talks to that PC.
 */
public class MainActivity extends Activity {
    private static final String PREFS = "gamelogger";
    private static final String KEY_PC = "pc";
    private static final int DEFAULT_PORT = 8765;
    private static final int BG = Color.parseColor("#0f1318");
    private static final int INK = Color.parseColor("#e6edf3");
    private static final int INK2 = Color.parseColor("#9aa8ba");

    private SharedPreferences prefs;
    private WebView web;
    private ScrollView panel;
    private TextView panelTitle;
    private TextView panelText;
    private LinearLayout panelButtons;
    private String pc;              // http://192.168.1.20:8765
    private boolean failed;

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        getWindow().setStatusBarColor(BG);
        getWindow().setNavigationBarColor(BG);
        prefs = getSharedPreferences(PREFS, MODE_PRIVATE);

        FrameLayout root = new FrameLayout(this);
        root.setBackgroundColor(BG);

        web = new WebView(this);
        web.setBackgroundColor(BG);
        WebSettings ws = web.getSettings();
        ws.setJavaScriptEnabled(true);
        ws.setDomStorageEnabled(true);
        ws.setUseWideViewPort(true);
        ws.setLoadWithOverviewMode(true);
        web.addJavascriptInterface(new Bridge(), "GameLoggerApp");
        web.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest req) {
                Uri u = req.getUrl();
                if (isThisPc(u)) return false;
                openOutside(u);             // Steam pages, GitHub and so on open in the phone's browser
                return true;
            }

            @Override
            public void onPageStarted(WebView view, String url, android.graphics.Bitmap icon) {
                failed = false;
            }

            @Override
            public void onReceivedError(WebView view, WebResourceRequest req, WebResourceError err) {
                if (req != null && req.isForMainFrame()) {
                    failed = true;
                    showCantReach();
                }
            }

            @Override
            public void onReceivedHttpError(WebView view, WebResourceRequest req, WebResourceResponse res) {
                if (req != null && req.isForMainFrame() && res != null && res.getStatusCode() == 403) {
                    failed = true;
                    showPanel("Phone access is off",
                            "GameLogger on " + hostOf(pc) + " isn't letting phones in.\n\n"
                                    + "On the PC: GameLogger, Settings, Phone app, Set up my phone.",
                            new String[]{"Try again", "Change PC"});
                }
            }

            @Override
            public void onPageFinished(WebView view, String url) {
                if (!failed) panel.setVisibility(View.GONE);
            }
        });
        // help files and CSV exports: the phone's browser downloads them
        web.setDownloadListener((url, ua, cd, mime, len) -> openOutside(Uri.parse(url)));
        root.addView(web, new FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));

        panel = new ScrollView(this);
        panel.setBackgroundColor(BG);
        panel.setFillViewport(true);
        LinearLayout box = new LinearLayout(this);
        box.setOrientation(LinearLayout.VERTICAL);
        box.setGravity(Gravity.CENTER_VERTICAL);
        int pad = dp(28);
        box.setPadding(pad, pad, pad, pad);
        TextView logo = new TextView(this);
        logo.setText("HAMILTONS\nGameLogger");
        logo.setTextColor(INK2);
        logo.setTextSize(13);
        logo.setLetterSpacing(0.08f);
        logo.setPadding(0, 0, 0, dp(22));
        box.addView(logo);
        panelTitle = new TextView(this);
        panelTitle.setTextColor(INK);
        panelTitle.setTextSize(22);
        panelTitle.setTypeface(Typeface.DEFAULT_BOLD);
        panelTitle.setPadding(0, 0, 0, dp(12));
        box.addView(panelTitle);
        panelText = new TextView(this);
        panelText.setTextColor(INK2);
        panelText.setTextSize(15);
        panelText.setLineSpacing(0, 1.2f);
        panelText.setPadding(0, 0, 0, dp(22));
        box.addView(panelText);
        panelButtons = new LinearLayout(this);
        panelButtons.setOrientation(LinearLayout.VERTICAL);
        box.addView(panelButtons);
        panel.addView(box, new ScrollView.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));
        panel.setVisibility(View.GONE);
        root.addView(panel, new FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));

        setContentView(root);

        pc = prefs.getString(KEY_PC, null);
        if (!handleConnectLink(getIntent())) {
            if (pc != null) open(pc);
            else showWelcome();
        }
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        setIntent(intent);
        handleConnectLink(intent);
    }

    /** gamelogger://connect?u=http://192.168.1.20:8765 from the PC's phone page: asks, then connects. */
    private boolean handleConnectLink(Intent intent) {
        Uri d = intent == null ? null : intent.getData();
        if (d == null || !"gamelogger".equals(d.getScheme()) || !"connect".equals(d.getHost())) return false;
        final String target = clean(d.getQueryParameter("u"));
        if (target == null) {
            if (pc != null) open(pc); else showWelcome();
            return true;
        }
        if (target.equals(pc)) {
            open(target);
            return true;
        }
        new AlertDialog.Builder(this)
                .setTitle("Connect to this PC?")
                .setMessage("GameLogger on " + hostOf(target))
                .setPositiveButton("Connect", (dlg, w) -> save(target))
                .setNegativeButton("Cancel", (dlg, w) -> { if (pc != null) open(pc); else showWelcome(); })
                .setCancelable(false)
                .show();
        return true;
    }

    private void save(String target) {
        pc = target;
        prefs.edit().putString(KEY_PC, target).apply();
        open(target);
    }

    private void open(String target) {
        pc = target;
        failed = false;
        panel.setVisibility(View.GONE);
        web.loadUrl(target + "/#/live");
    }

    /** "192.168.1.20:8765", "http://192.168.1.20:8765/#/live"... -> "http://192.168.1.20:8765", or null. */
    static String clean(String raw) {
        if (raw == null) return null;
        String s = raw.trim();
        if (s.isEmpty()) return null;
        if (!s.matches("(?i)^https?://.*")) s = "http://" + s;
        Uri u = Uri.parse(s);
        String host = u.getHost();
        String scheme = u.getScheme() == null ? "http" : u.getScheme().toLowerCase();
        if (host == null || host.isEmpty() || !host.matches("[A-Za-z0-9.\\-\\[\\]:]+")) return null;
        int port = u.getPort() > 0 ? u.getPort() : DEFAULT_PORT;
        return scheme + "://" + host + ":" + port;
    }

    private boolean isThisPc(Uri u) {
        if (pc == null || u == null) return false;
        Uri p = Uri.parse(pc);
        int port = u.getPort() > 0 ? u.getPort() : ("https".equals(u.getScheme()) ? 443 : 80);
        return p.getHost() != null && p.getHost().equalsIgnoreCase(u.getHost()) && p.getPort() == port;
    }

    private void openOutside(Uri u) {
        try {
            startActivity(new Intent(Intent.ACTION_VIEW, u));
        } catch (ActivityNotFoundException e) {
            // nothing on the phone can open it
        }
    }

    private static String hostOf(String target) {
        if (target == null) return "your PC";
        Uri u = Uri.parse(target);
        return u.getHost() + (u.getPort() > 0 ? ":" + u.getPort() : "");
    }

    private void showWelcome() {
        showPanel("Connect to your PC",
                "On your PC, open GameLogger, go to Settings, Phone app and press Set up my phone. "
                        + "Scan the code with this phone's camera and tap Connect.\n\n"
                        + "Or type the address it shows.",
                new String[]{"Type the address"});
    }

    private void showCantReach() {
        showPanel("Can't reach GameLogger",
                "Tried " + hostOf(pc) + ".\n\n"
                        + "• Is GameLogger switched on on the PC?\n"
                        + "• Is this phone on the same Wi-Fi as the PC?\n"
                        + "• In GameLogger on the PC: Settings, Phone app. Does it show a different address?",
                new String[]{"Try again", "Change PC"});
    }

    private void showPanel(String title, String text, String[] buttons) {
        panelTitle.setText(title);
        panelText.setText(text);
        panelButtons.removeAllViews();
        for (final String b : buttons) {
            Button btn = new Button(this);
            btn.setText(b);
            btn.setAllCaps(false);
            btn.setOnClickListener(v -> {
                if ("Try again".equals(b)) { if (pc != null) open(pc); }
                else askAddress();
            });
            LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
            lp.setMargins(0, 0, 0, dp(8));
            panelButtons.addView(btn, lp);
        }
        panel.setVisibility(View.VISIBLE);
    }

    private void askAddress() {
        LinearLayout box = new LinearLayout(this);
        box.setOrientation(LinearLayout.VERTICAL);
        box.setPadding(dp(24), dp(8), dp(24), 0);
        TextView hint = new TextView(this);
        hint.setText("The address GameLogger shows under Settings, Phone app, for example 192.168.1.20:8765");
        hint.setPadding(0, 0, 0, dp(10));
        box.addView(hint);
        final EditText input = new EditText(this);
        input.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_URI);
        input.setSingleLine(true);
        if (pc != null) input.setText(hostOf(pc));
        box.addView(input);
        new AlertDialog.Builder(this)
                .setTitle("Your PC's address")
                .setView(box)
                .setPositiveButton("Connect", (dlg, w) -> {
                    String t = clean(input.getText().toString());
                    if (t != null) save(t);
                })
                .setNegativeButton("Cancel", null)
                .show();
    }

    private int dp(int v) {
        return Math.round(v * getResources().getDisplayMetrics().density);
    }

    @Override
    public void onBackPressed() {
        if (panel.getVisibility() != View.VISIBLE && web.canGoBack()) web.goBack();
        else super.onBackPressed();
    }

    /** window.GameLoggerApp in the dashboard: Settings shows "Change PC" when the page runs inside this app. */
    public class Bridge {
        @JavascriptInterface
        public String pc() { return pc == null ? "" : pc; }

        @JavascriptInterface
        public void changePc() { runOnUiThread(MainActivity.this::askAddress); }
    }
}
