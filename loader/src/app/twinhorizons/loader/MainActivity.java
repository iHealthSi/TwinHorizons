package app.twinhorizons.loader;

import android.app.*;
import android.content.*;
import android.content.pm.*;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.net.Uri;
import android.os.*;
import android.provider.DocumentsContract;
import android.provider.OpenableColumns;
import android.provider.Settings;
import android.text.InputType;
import android.view.*;
import android.widget.*;
import java.io.*;
import java.security.MessageDigest;
import java.util.*;
import java.util.concurrent.*;
import org.json.JSONObject;

/**
 * The loader as a wizard: step 1 activate this phone, step 2 get the game files, step 3 install the game, then play.
 * The page comes from the state, so the screen always shows the one next thing to do.
 */
public final class MainActivity extends Activity {
    private static final int PICK_FILE = 1, INSTALL_PERMISSION = 2;
    private static final int BG = Color.rgb(18, 20, 30), CARD = Color.rgb(32, 35, 52), FG = Color.WHITE, DIM = Color.rgb(160, 165, 185),
            ACCENT = Color.rgb(150, 170, 255), GOOD = Color.rgb(120, 210, 140), GOOD_BG = Color.rgb(24, 70, 42),
            BAD = Color.rgb(255, 150, 140), BAD_BG = Color.rgb(105, 30, 30), INFO_BG = Color.rgb(38, 44, 72);
    private static final String[] STEPS = {"Activate", "Game files", "Install"};
    private enum Page { ACTIVATE, FILES, INSTALL, READY }
    private enum Kind { GOOD, BAD, INFO }

    private final ExecutorService worker = Executors.newSingleThreadExecutor();
    private final TextView[] steps = new TextView[3];
    private LinearLayout page;
    private TextView banner, progressText;
    private ProgressBar bar;
    private volatile boolean busy;
    private Page forced;
    private State state = new State();
    private String bannerText, deviceCode;
    private Kind bannerKind = Kind.INFO;
    private final List<Uri> downloaded = new ArrayList<>();
    private long downloadedSize, lastProgress;

    /** What the loader knows: activation, unpacked game files, installed game. */
    private static final class State {
        boolean activated, haveFiles, needsKey;
        String name = "", error;
        Store.Release release;
        final List<String> missing = new ArrayList<>();
        String game = "missing"; // missing, foreign, older, newer, current
        boolean filesReady() { return release != null && missing.isEmpty(); }
        boolean gameReady() { return game.equals("current") || game.equals("newer"); }
    }

    @Override public void onCreate(Bundle saved) {
        super.onCreate(saved);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        getWindow().setStatusBarColor(BG);
        getWindow().setNavigationBarColor(BG);
        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setPadding(dp(24), dp(28), dp(24), dp(32));
        TextView title = text("Twin Horizons", 30, ACCENT);
        title.setTypeface(Typeface.DEFAULT_BOLD);
        root.addView(title);
        LinearLayout stepper = new LinearLayout(this);
        stepper.setPadding(0, dp(12), 0, dp(4));
        for (int i = 0; i < 3; i++) {
            steps[i] = text("", 15, DIM);
            steps[i].setGravity(Gravity.CENTER);
            steps[i].setPadding(dp(4), dp(10), dp(4), dp(10));
            stepper.addView(steps[i], new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1));
        }
        root.addView(stepper);
        banner = text("", 16, FG);
        banner.setPadding(dp(16), dp(12), dp(16), dp(12));
        banner.setVisibility(View.GONE);
        root.addView(banner, margins(0, 12, 0, 0));
        page = new LinearLayout(this);
        page.setOrientation(LinearLayout.VERTICAL);
        root.addView(page);
        ScrollView scroll = new ScrollView(this);
        scroll.setBackgroundColor(BG);
        scroll.setFillViewport(true);
        scroll.addView(root);
        setContentView(scroll);
        openFrom(getIntent());
    }

    @Override protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        setIntent(intent);
        openFrom(intent);
    }

    /** A game file tapped in Files or in a browser's downloads opens here. The loader asks first: any app can send a
     *  file this way. */
    private void openFrom(Intent intent) {
        if (intent != null && Intent.ACTION_VIEW.equals(intent.getAction()) && intent.getData() != null) {
            Uri uri = intent.getData();
            intent.setAction(Intent.ACTION_MAIN);
            if (busy) return;
            new AlertDialog.Builder(this).setTitle("Unpack this game file?")
                    .setMessage(displayName(uri))
                    .setPositiveButton("Unpack", (d, w) -> unpack(Collections.singletonList(uri)))
                    .setNegativeButton("Cancel", null).show();
        }
    }

    @Override protected void onResume() {
        super.onResume();
        SharedPreferences p = Store.prefs(this);
        String result = p.getString("installResult", null);
        if (result != null) {
            setBanner(p.getBoolean("installOk", false) ? Kind.GOOD : Kind.BAD, result);
            p.edit().remove("installResult").remove("installOk").apply();
        }
        refresh();
    }

    // ---------- state ----------

    private void refresh() {
        if (busy || worker.isShutdown()) return;
        worker.submit(() -> {
            State s = compute();
            runOnUiThread(() -> { if (!busy) { state = s; render(); } });
        });
    }

    private State compute() {
        State s = new State();
        s.activated = Store.anyActivation(this);
        s.name = Store.prefs(this).getString("activationName", "");
        s.haveFiles = Store.haveRelease(this);
        if (!s.haveFiles) return s;
        try {
            s.release = Store.release(this);
            Store.cleanup(this, s.release);
            Set<String> present = Store.files(this);
            for (String f : s.release.files) if (!present.contains(f)) s.missing.add(f);
            s.game = gameState(s.release);
            // An update file carries a small delta in place of the whole game app: the app file is then not needed
            // while the installed app is current, or while a delta from the installed app is here.
            String gameFile = s.release.game.optString("file");
            if (s.missing.contains(gameFile)) {
                String sha = installedGameSha(s.release);
                JSONObject delta = s.release.deltaFor(sha);
                if (sha.equals(s.release.game.optString("sha256")) || (delta != null && present.contains(delta.optString("file"))))
                    s.missing.remove(gameFile);
            }
        } catch (Store.NeedsActivation e) {
            s.needsKey = true;
        } catch (IOException | RuntimeException e) {
            s.error = e.getMessage();
        }
        return s;
    }

    private Page pageFor(State s) {
        if (forced != null) return forced;
        if (!s.activated || s.needsKey) return Page.ACTIVATE;
        if (!s.filesReady()) return Page.FILES;
        if (!s.gameReady()) return Page.INSTALL;
        return Page.READY;
    }

    /** missing, foreign (another signer), newer (higher versionCode than the release's), older (another APK), current. */
    private String gameState(Store.Release r) {
        String pkg = r.gamePackage();
        PackageInfo info;
        try { info = getPackageManager().getPackageInfo(pkg, 0); }
        catch (PackageManager.NameNotFoundException e) { return "missing"; }
        if (!r.game.optString("signerSha256").equals(DataProvider.signer(this, pkg))) return "foreign";
        long installed = Build.VERSION.SDK_INT >= 28 ? info.getLongVersionCode() : info.versionCode;
        if (installed > r.game.optLong("versionCode")) return "newer";
        return installedSha(info).equals(r.game.optString("sha256")) ? "current" : "older";
    }

    /** SHA-256 of the installed game APK when it has the release's signer, else "". */
    private String installedGameSha(Store.Release r) {
        try {
            PackageInfo info = getPackageManager().getPackageInfo(r.gamePackage(), 0);
            if (!r.game.optString("signerSha256").equals(DataProvider.signer(this, r.gamePackage()))) return "";
            return installedSha(info);
        } catch (PackageManager.NameNotFoundException e) { return ""; }
    }

    /** SHA-256 of the installed APK, cached by its install time. */
    private String installedSha(PackageInfo info) {
        SharedPreferences p = Store.prefs(this);
        String stampKey = info.applicationInfo.sourceDir + "@" + info.lastUpdateTime;
        if (stampKey.equals(p.getString("apkStamp", ""))) return p.getString("apkSha", "");
        try (InputStream in = new FileInputStream(info.applicationInfo.sourceDir)) {
            MessageDigest d = MessageDigest.getInstance("SHA-256");
            byte[] b = new byte[1 << 20];
            int n;
            while ((n = in.read(b)) > 0) d.update(b, 0, n);
            String sha = Thp.hex(d.digest());
            p.edit().putString("apkStamp", stampKey).putString("apkSha", sha).apply();
            return sha;
        } catch (Exception e) {
            return "";
        }
    }

    // ---------- pages ----------

    private void render() {
        if (isDestroyed() || worker.isShutdown()) return; // a late callback after Back: no views, no new work
        Page p = pageFor(state);
        boolean[] done = {state.activated && !state.needsKey, state.filesReady(), state.filesReady() && state.gameReady()};
        int current = p.ordinal();
        for (int i = 0; i < 3; i++) {
            steps[i].setText((done[i] && i != current ? "✓ " : (i + 1) + "  ") + STEPS[i]);
            steps[i].setTextColor(i == current ? BG : done[i] ? GOOD : DIM);
            steps[i].setTypeface(i == current ? Typeface.DEFAULT_BOLD : Typeface.DEFAULT);
            steps[i].setBackground(i == current ? round(ACCENT, 0) : null);
        }
        showBanner();
        page.removeAllViews();
        if (!downloaded.isEmpty()) deleteCard();
        switch (p) {
            case ACTIVATE: activatePage(); break;
            case FILES: filesPage(); break;
            case INSTALL: installPage(); break;
            default: readyPage();
        }
    }

    private void activatePage() {
        heading(state.needsKey ? "Step 1: activate the new game files" : "Step 1: activate this phone");
        body(state.needsKey
                ? "The game files you opened need a new activation code. Send the device code to the publisher again and paste the code you get back."
                : "Twin Horizons runs only on phones the publisher activated. Send this phone's device code to the publisher. You get an activation code back.");
        label("A. Send this phone's device code");
        TextView code = text(deviceCode == null ? "Making the device code…" : deviceCode, 13, FG);
        code.setTypeface(Typeface.MONOSPACE);
        code.setTextIsSelectable(true);
        code.setMaxLines(4);
        code.setEllipsize(android.text.TextUtils.TruncateAt.END);
        code.setPadding(dp(14), dp(12), dp(14), dp(12));
        code.setBackground(round(CARD, 0));
        page.addView(code, margins(0, 8, 0, 0));
        LinearLayout row = row();
        Button share = secondary(row, "Share", () -> startActivity(Intent.createChooser(new Intent(Intent.ACTION_SEND)
                .setType("text/plain").putExtra(Intent.EXTRA_TEXT, deviceCode), "Send the device code")));
        Button copy = secondary(row, "Copy", () -> {
            clipboard().setPrimaryClip(ClipData.newPlainText("Device code", deviceCode));
            Toast.makeText(this, "Device code copied", Toast.LENGTH_SHORT).show();
        });
        share.setEnabled(deviceCode != null);
        copy.setEnabled(deviceCode != null);
        if (deviceCode == null) worker.submit(() -> {
            try {
                String c = Store.deviceCode();
                runOnUiThread(() -> { deviceCode = c; code.setText(c); share.setEnabled(true); copy.setEnabled(true); });
            } catch (IOException | RuntimeException e) {
                runOnUiThread(() -> code.setText("No device code: " + e.getMessage()));
            }
        });
        label("B. Paste the activation code from the publisher");
        EditText input = new EditText(this);
        input.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_FLAG_MULTI_LINE | InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS);
        input.setHint("THA2-… or THA3-…");
        input.setHintTextColor(DIM);
        input.setTextColor(FG);
        input.setTextSize(13);
        input.setTypeface(Typeface.MONOSPACE);
        input.setMaxLines(4);
        input.setPadding(dp(14), dp(12), dp(14), dp(12));
        input.setBackground(round(CARD, ACCENT));
        page.addView(input, margins(0, 8, 0, 0));
        TextView fieldMessage = text("", 15, BAD);
        fieldMessage.setVisibility(View.GONE);
        page.addView(fieldMessage);
        LinearLayout row2 = row();
        secondary(row2, "Paste", () -> {
            ClipboardManager cm = clipboard();
            CharSequence clip = cm.hasPrimaryClip() && cm.getPrimaryClip().getItemCount() > 0 ? cm.getPrimaryClip().getItemAt(0).coerceToText(this) : null;
            if (clip == null || clip.toString().trim().isEmpty()) showField(fieldMessage, "The clipboard is empty. Copy the activation code first.");
            else { input.setText(clip.toString().trim()); fieldMessage.setVisibility(View.GONE); }
        });
        Button activate = primary(row2, "Activate", null);
        activate.setOnClickListener(v -> {
            String c = input.getText().toString().replaceAll("\\s", "");
            if (c.isEmpty()) { showField(fieldMessage, "Paste the activation code first."); return; }
            if (!c.startsWith("THA2-") && !c.startsWith("THA3-")) { showField(fieldMessage, "An activation code starts with THA2- or THA3-. Check that you copied all of it."); return; }
            activate.setEnabled(false);
            activate.setText("Checking…");
            fieldMessage.setVisibility(View.GONE);
            worker.submit(() -> {
                try {
                    String[] r = Store.activate(this, c);
                    runOnUiThread(() -> {
                        forced = null;
                        setBanner(Kind.GOOD, "Activated" + (r[1].isEmpty() ? "" : " for " + r[1]) + ". " + nextHint());
                        refresh();
                    });
                } catch (IOException | RuntimeException e) {
                    runOnUiThread(() -> { activate.setEnabled(true); activate.setText("Activate"); showField(fieldMessage, e.getMessage()); });
                }
            });
        });
        if (forced == Page.ACTIVATE) cancelButton();
    }

    private String nextHint() {
        if (state.filesReady() && state.gameReady()) return "Tap Play.";
        return state.filesReady() ? "Next: install the game." : "Next: get the game files.";
    }

    private void filesPage() {
        heading("Step 2: get the game files");
        if (state.release != null && !state.missing.isEmpty()) {
            alert(state.missing.size() + (state.missing.size() == 1 ? " game file is" : " game files are") + " missing. Open the full game file first, then each update file.");
        } else if (state.error != null) {
            alert("The game files cannot be read: " + state.error + ". Open the game file again.");
        }
        body("The publisher gives you one game file: TwinHorizons-full.thpack (about 6.5 GB). Download it to this phone, then tap Open game file and pick it.");
        note("You can also tap the downloaded file in Files or in your browser's downloads: it opens here.");
        primary(page, "Open game file", this::pickFile);
        note("Free space needed: about 13 GB (6.5 GB unpacked game files, 6 GB installed game). The downloaded file can be deleted after unpacking.");
        if (forced == Page.FILES) cancelButton();
    }

    private void installPage() {
        String size = state.release == null ? "" : String.format(Locale.US, " (%.0f MB)", state.release.game.optLong("size") / 1e6);
        switch (state.game) {
            case "foreign":
                heading("Step 3: remove the other game app");
                body("An app with the same name is installed, signed by someone else. Android cannot replace it with this game. "
                        + "Removing it deletes its data and its save on this phone.");
                primary(page, "Remove the other app", this::removeOther);
                return;
            case "older":
                heading("Step 3: update the game");
                body("A newer version of the game is ready" + size + ". Updating keeps your save.");
                primary(page, "Update game", this::installGame);
                break;
            default:
                heading("Step 3: install the game");
                body("The loader installs the Twin Horizons game app" + size + ".");
                primary(page, "Install game", this::installGame);
        }
        note("Android asks once to allow installs from the loader: tap Settings, switch on \"Allow from this source\", then go back. "
                + "If Play Protect warns about an unknown app, tap More details, then Install anyway.");
    }

    private void readyPage() {
        heading("✓ Ready to play");
        body("Twin Horizons " + state.release.id + " is installed" + (state.name.isEmpty() ? "." : ", activated for " + state.name + ".")
                + (state.game.equals("newer") ? " The installed game is newer than these game files." : ""));
        Button play = primary(page, "Play", this::play);
        play.setTextSize(20);
        note("The first start installs the game data from the loader. It takes a few minutes: keep the game open.");
        label("Later");
        secondary(page, "Open update file", this::pickFile);
        secondary(page, "Enter a new activation code", () -> { forced = Page.ACTIVATE; clearBanner(); render(); });
        note("Keep the loader installed: the game starts only when the loader on this phone is activated.");
    }

    private void deleteCard() {
        LinearLayout card = new LinearLayout(this);
        card.setOrientation(LinearLayout.VERTICAL);
        card.setPadding(dp(16), dp(12), dp(16), dp(12));
        card.setBackground(round(CARD, 0));
        card.addView(text(String.format(Locale.US, "The downloaded game file is not needed any more: the loader has its own copy. "
                + "Delete it to free %.1f GB?", downloadedSize / 1e9), 15, FG));
        LinearLayout row = new LinearLayout(this);
        card.addView(row, margins(0, 8, 0, 0));
        List<Uri> files = new ArrayList<>(downloaded);
        primary(row, "Delete it", () -> {
            downloaded.clear();
            worker.submit(() -> {
                int failed = 0;
                for (Uri uri : files) {
                    try { if (!DocumentsContract.deleteDocument(getContentResolver(), uri)) failed++; }
                    catch (Exception e) { failed++; }
                }
                int f = failed;
                runOnUiThread(() -> {
                    setBanner(f == 0 ? Kind.GOOD : Kind.BAD, f == 0 ? "Deleted the downloaded game file."
                            : "Android did not let the loader delete the downloaded file. Delete the .thpack file in Files yourself.");
                    refresh();
                });
            });
        });
        secondary(row, "Keep it", () -> { downloaded.clear(); render(); });
        page.addView(card, margins(0, 12, 0, 0));
    }

    // ---------- actions ----------

    private void pickFile() {
        if (busy) return;
        Intent i = new Intent(Intent.ACTION_OPEN_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE).setType("*/*")
                .putExtra(Intent.EXTRA_ALLOW_MULTIPLE, true)
                .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION | Intent.FLAG_GRANT_WRITE_URI_PERMISSION);
        i.putExtra(DocumentsContract.EXTRA_INITIAL_URI, DocumentsContract.buildDocumentUri("com.android.providers.downloads.documents", "downloads"));
        try { startActivityForResult(i, PICK_FILE); }
        catch (ActivityNotFoundException e) { setBanner(Kind.BAD, "This phone has no file picker. Open the game file from the Files app instead."); render(); }
    }

    @Override protected void onActivityResult(int request, int result, Intent data) {
        super.onActivityResult(request, result, data);
        if (request == PICK_FILE && result == RESULT_OK && data != null) {
            List<Uri> picked = new ArrayList<>();
            if (data.getClipData() != null) for (int i = 0; i < data.getClipData().getItemCount(); i++) picked.add(data.getClipData().getItemAt(i).getUri());
            else if (data.getData() != null) picked.add(data.getData());
            if (!picked.isEmpty()) unpack(picked);
        } else if (request == INSTALL_PERMISSION) {
            if (Build.VERSION.SDK_INT < 26 || getPackageManager().canRequestPackageInstalls()) installGame();
            else { setBanner(Kind.BAD, "The loader may not install apps yet. Tap Install game and switch on \"Allow from this source\"."); refresh(); }
        }
    }

    /** Unpacks the picked game files (full and updates, in any order) into the loader's own storage. */
    private void unpack(List<Uri> picked) {
        if (busy) return;
        busy = true;
        clearBanner();
        showBusy("Unpacking the game files", "Keep the loader open. This takes a few minutes.");
        worker.submit(() -> {
            List<String> good = new ArrayList<>(), bad = new ArrayList<>();
            List<Uri> done = new ArrayList<>();
            long size = 0;
            for (Uri uri : picked) {
                String name = displayName(uri);
                long start = SystemClock.elapsedRealtime();
                try {
                    good.add(Store.unpack(this, uri, (d, t) -> unpackProgress(name, d, t, start)));
                    done.add(uri);
                    size += documentSize(uri);
                } catch (IOException | RuntimeException e) {
                    bad.add(name + ": " + e.getMessage());
                }
            }
            long freed = size;
            runOnUiThread(() -> {
                busy = false;
                forced = null;
                downloaded.addAll(done);
                downloadedSize += freed;
                if (bad.isEmpty()) setBanner(Kind.GOOD, "Game files ready. " + String.join(" ", good));
                else setBanner(Kind.BAD, String.join("\n", bad) + (good.isEmpty() ? "" : "\n" + String.join(" ", good)));
                refresh();
            });
        });
    }

    private void unpackProgress(String name, long done, long total, long start) {
        long now = SystemClock.elapsedRealtime();
        if (done < total && now - lastProgress < 200) return;
        lastProgress = now;
        double seconds = (now - start) / 1000.0, rate = seconds > 2 ? done / seconds : 0;
        String left = rate > 0 ? " · about " + duration((total - done) / rate) + " left" : "";
        String line = String.format(Locale.US, "%s\n%.2f of %.2f GB%s", name, done / 1e9, total / 1e9, left);
        runOnUiThread(() -> { bar.setProgress(total == 0 ? 1000 : (int) (done * 1000 / total)); progressText.setText(line); });
    }

    private static String duration(double seconds) {
        if (seconds < 60) return Math.max(1, Math.round(seconds)) + " s";
        return Math.round(seconds / 60) + " min";
    }

    private void installGame() {
        Store.Release r = state.release;
        if (r == null || busy) return;
        if (Build.VERSION.SDK_INT >= 26 && !getPackageManager().canRequestPackageInstalls()) {
            new AlertDialog.Builder(this).setTitle("Allow the loader to install the game")
                    .setMessage("Android asks once. On the next screen, switch on \"Allow from this source\", then go back.")
                    .setPositiveButton("Settings", (d, w) -> startActivityForResult(new Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES,
                            Uri.parse("package:" + getPackageName())), INSTALL_PERMISSION))
                    .setNegativeButton("Cancel", null).show();
            return;
        }
        busy = true;
        clearBanner();
        showBusy("Preparing the game app", "Then Android shows its install screen: confirm it there.");
        worker.submit(() -> {
            PackageInstaller.Session session = null;
            try {
                PackageInstaller pi = getPackageManager().getPackageInstaller();
                PackageInstaller.SessionParams params = new PackageInstaller.SessionParams(PackageInstaller.SessionParams.MODE_FULL_INSTALL);
                params.setAppPackageName(r.gamePackage());
                long size = r.game.getLong("size");
                params.setSize(size);
                int id = pi.createSession(params);
                session = pi.openSession(id);
                String sha;
                if (Store.files(this).contains(r.game.getString("file"))) {
                    try (OutputStream out = session.openWrite("base.apk", 0, size); InputStream in = Store.open(this, r.game.getString("file"))) {
                        sha = Thp.decrypt(Store.keyFor(this, in), in, out, (d, t) -> installProgress(d, t));
                        session.fsync(out);
                    }
                } else {
                    sha = installFromDelta(r, session, size);
                }
                if (!sha.equals(r.game.getString("sha256"))) throw new IOException("the game file does not match the signed release");
                int flags = PendingIntent.FLAG_UPDATE_CURRENT | (Build.VERSION.SDK_INT >= 31 ? PendingIntent.FLAG_MUTABLE : 0);
                PendingIntent done = PendingIntent.getBroadcast(this, id, new Intent(this, InstallReceiver.class), flags);
                session.commit(done.getIntentSender());
                session.close();
                session = null;
                runOnUiThread(() -> { busy = false; setBanner(Kind.INFO, "Android shows its install screen now: tap Install there."); refresh(); });
            } catch (Exception e) {
                if (session != null) session.abandon();
                String m = e.getMessage();
                runOnUiThread(() -> { busy = false; setBanner(Kind.BAD, "The game was not installed: " + m); refresh(); });
            }
        });
    }

    /** Rebuilds the new game APK from the installed one and the signed delta, straight into the install session. */
    private String installFromDelta(Store.Release r, PackageInstaller.Session session, long size) throws Exception {
        PackageInfo info = getPackageManager().getPackageInfo(r.gamePackage(), 0);
        JSONObject delta = r.deltaFor(installedGameSha(r));
        if (delta == null) throw new IOException("this update has no delta for the installed game app. Open the full game file (TwinHorizons-full.thpack)");
        File plain = new File(getCacheDir(), "game-delta.bin");
        try {
            try (InputStream in = Store.open(this, delta.getString("file")); OutputStream out = new FileOutputStream(plain)) {
                String got = Thp.decrypt(Store.keyFor(this, in), in, out, null);
                if (!got.equals(delta.getString("sha256")) || plain.length() != delta.getLong("size"))
                    throw new IOException("the game app delta does not match the signed release");
            }
            try (OutputStream out = session.openWrite("base.apk", 0, size); InputStream in = new BufferedInputStream(new FileInputStream(plain))) {
                String sha = ApkDelta.rebuild(new File(info.applicationInfo.sourceDir), in, r.game.getString("sha256"), size, out,
                        (d, t) -> installProgress(d, t));
                session.fsync(out);
                return sha;
            }
        } finally {
            if (!plain.delete() && plain.exists()) plain.deleteOnExit();
        }
    }

    private void installProgress(long done, long total) {
        long now = SystemClock.elapsedRealtime();
        if (done < total && now - lastProgress < 200) return;
        lastProgress = now;
        String line = String.format(Locale.US, "%d of %d MB", done / 1000000, total / 1000000);
        runOnUiThread(() -> { bar.setProgress((int) (done * 1000 / Math.max(1, total))); progressText.setText(line); });
    }

    private void play() {
        Store.Release r = state.release;
        if (r == null) return;
        Intent launch = getPackageManager().getLaunchIntentForPackage(r.gamePackage());
        if (launch == null) { setBanner(Kind.BAD, "The game is not installed."); refresh(); return; }
        startActivity(launch.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK));
    }

    private void removeOther() {
        Store.Release r = state.release;
        if (r == null) return;
        new AlertDialog.Builder(this).setTitle("Remove the other game app?")
                .setMessage("This deletes that app, its data and its save on this phone.")
                .setPositiveButton("Remove", (d, w) -> startActivity(new Intent(Intent.ACTION_DELETE, Uri.parse("package:" + r.gamePackage()))))
                .setNegativeButton("Cancel", null).show();
    }

    // ---------- feedback ----------

    private void setBanner(Kind kind, String message) { bannerKind = kind; bannerText = message; showBanner(); }

    private void clearBanner() { bannerText = null; showBanner(); }

    private void showBanner() {
        if (bannerText == null) { banner.setVisibility(View.GONE); return; }
        banner.setVisibility(View.VISIBLE);
        banner.setText((bannerKind == Kind.GOOD ? "✓ " : bannerKind == Kind.BAD ? "✕ " : "") + bannerText);
        banner.setTextColor(bannerKind == Kind.BAD ? Color.rgb(255, 225, 220) : FG);
        banner.setBackground(round(bannerKind == Kind.GOOD ? GOOD_BG : bannerKind == Kind.BAD ? BAD_BG : INFO_BG, 0));
    }

    private void showBusy(String title, String hint) {
        for (TextView s : steps) s.setEnabled(false);
        page.removeAllViews();
        heading(title);
        progressText = text("Starting…", 16, FG);
        page.addView(progressText, margins(0, 12, 0, 0));
        bar = new ProgressBar(this, null, android.R.attr.progressBarStyleHorizontal);
        bar.setMax(1000);
        bar.setProgressTintList(android.content.res.ColorStateList.valueOf(ACCENT));
        page.addView(bar, margins(0, 12, 0, 0));
        note(hint);
    }

    private void showField(TextView field, String message) {
        field.setText(message);
        field.setVisibility(View.VISIBLE);
    }

    private void alert(String message) {
        TextView t = text("✕ " + message, 15, Color.rgb(255, 225, 220));
        t.setPadding(dp(14), dp(10), dp(14), dp(10));
        t.setBackground(round(BAD_BG, 0));
        page.addView(t, margins(0, 12, 0, 0));
    }

    private void cancelButton() {
        secondary(page, "Cancel", () -> { forced = null; render(); });
    }

    // ---------- views ----------

    private String displayName(Uri uri) {
        try (android.database.Cursor c = getContentResolver().query(uri, new String[]{OpenableColumns.DISPLAY_NAME}, null, null, null)) {
            if (c != null && c.moveToFirst() && c.getString(0) != null) return c.getString(0);
        } catch (RuntimeException ignored) { }
        return "The file";
    }

    private long documentSize(Uri uri) {
        try (android.database.Cursor c = getContentResolver().query(uri, new String[]{OpenableColumns.SIZE}, null, null, null)) {
            if (c != null && c.moveToFirst()) return c.getLong(0);
        } catch (RuntimeException ignored) { }
        return 0;
    }

    private ClipboardManager clipboard() { return (ClipboardManager) getSystemService(CLIPBOARD_SERVICE); }

    private void heading(String s) {
        TextView t = text(s, 22, FG);
        t.setTypeface(Typeface.DEFAULT_BOLD);
        page.addView(t, margins(0, 20, 0, 0));
    }

    private void body(String s) { page.addView(text(s, 16, FG), margins(0, 8, 0, 0)); }

    private void note(String s) { page.addView(text(s, 14, DIM), margins(0, 10, 0, 0)); }

    private void label(String s) {
        TextView t = text(s, 15, ACCENT);
        t.setTypeface(Typeface.DEFAULT_BOLD);
        page.addView(t, margins(0, 20, 0, 0));
    }

    private LinearLayout row() {
        LinearLayout row = new LinearLayout(this);
        page.addView(row, margins(0, 0, 0, 0));
        return row;
    }

    private Button primary(ViewGroup parent, String label, Runnable action) {
        Button b = button(parent, label, action);
        b.setTextColor(BG);
        b.setTypeface(Typeface.DEFAULT_BOLD);
        b.setBackground(round(ACCENT, 0));
        return b;
    }

    private Button secondary(ViewGroup parent, String label, Runnable action) {
        Button b = button(parent, label, action);
        b.setTextColor(ACCENT);
        b.setBackground(round(BG, ACCENT));
        return b;
    }

    private Button button(ViewGroup parent, String label, Runnable action) {
        Button b = new Button(this) {
            @Override public void setEnabled(boolean enabled) { super.setEnabled(enabled); setAlpha(enabled ? 1f : 0.4f); }
        };
        b.setText(label);
        b.setAllCaps(false);
        b.setTextSize(17);
        b.setStateListAnimator(null);
        b.setMinHeight(dp(56));
        if (action != null) b.setOnClickListener(v -> action.run());
        b.setPadding(dp(12), dp(8), dp(12), dp(8));
        LinearLayout.LayoutParams lp;
        if (parent instanceof LinearLayout && ((LinearLayout) parent).getOrientation() == LinearLayout.HORIZONTAL) {
            // Two buttons side by side: same height, outer edges flush with the page, a gap between them.
            ((LinearLayout) parent).setBaselineAligned(false);
            lp = new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.MATCH_PARENT, 1);
            boolean first = parent.getChildCount() == 0;
            lp.setMargins(first ? 0 : dp(6), dp(10), first ? dp(6) : 0, 0);
        } else {
            lp = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
            lp.setMargins(0, dp(10), 0, 0);
        }
        parent.addView(b, lp);
        return b;
    }

    private GradientDrawable round(int fill, int stroke) {
        GradientDrawable g = new GradientDrawable();
        g.setColor(fill);
        g.setCornerRadius(dp(14));
        if (stroke != 0) g.setStroke(dp(2), stroke);
        return g;
    }

    private TextView text(String s, int sp, int color) {
        TextView t = new TextView(this);
        t.setText(s);
        t.setTextSize(sp);
        t.setTextColor(color);
        t.setLineSpacing(0, 1.15f);
        return t;
    }

    private LinearLayout.LayoutParams margins(int l, int t, int r, int b) {
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        lp.setMargins(dp(l), dp(t), dp(r), dp(b));
        return lp;
    }

    private int dp(int v) { return Math.round(v * getResources().getDisplayMetrics().density); }

    // A running unpack or install goes on to its end (a cut unpack leaves half-written files); then the worker stops.
    @Override protected void onDestroy() { if (busy) worker.shutdown(); else worker.shutdownNow(); super.onDestroy(); }
}
