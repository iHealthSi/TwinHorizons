package app.twinhorizons.loader;

import android.content.*;
import android.net.Uri;
import android.security.keystore.KeyGenParameterSpec;
import android.security.keystore.KeyProperties;
import android.util.Base64;
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.security.*;
import java.security.spec.MGF1ParameterSpec;
import java.security.spec.X509EncodedKeySpec;
import java.util.*;
import javax.crypto.Cipher;
import javax.crypto.spec.OAEPParameterSpec;
import javax.crypto.spec.PSource;
import org.json.*;

/** Release files, activation and release state of the loader. */
final class Store {
    private static final String PREFS = "loader", ALIAS = "th-device", CHECKED = "checkedSequence";
    private static final long RESERVE = 256L << 20;
    private static final Map<String, byte[]> KEYS = new HashMap<>();
    private static Release cached;
    private static long cachedStamp;
    private static volatile PublicKey publisherKey;
    private Store() {}

    static SharedPreferences prefs(Context c) { return c.getSharedPreferences(PREFS, Context.MODE_PRIVATE); }

    // ---------- unpacked release files ----------

    /** The loader's own copy of the release: the files of every release file the player opened. */
    static File dir(Context c) { return new File(c.getFilesDir(), "release"); }

    static boolean haveRelease(Context c) { return new File(dir(c), ReleaseFile.INDEX).isFile(); }

    /** Names of the unpacked .thp files. */
    static Set<String> files(Context c) {
        Set<String> out = new HashSet<>();
        String[] names = dir(c).list();
        if (names != null) for (String n : names) if (n.endsWith(".thp")) out.add(n);
        return out;
    }

    static InputStream open(Context c, String name) throws IOException {
        File f = new File(dir(c), name);
        if (!ReleaseFile.validName(name) || !f.isFile()) throw new IOException("Missing file: " + name + ". Open the game file that has it.");
        return new BufferedInputStream(new FileInputStream(f), 128 << 10);
    }

    /** Unpacks one release file (.thpack) the player picked; returns a line for the screen. */
    static String unpack(Context c, Uri uri, Thp.Progress progress) throws IOException {
        InputStream raw;
        try { raw = c.getContentResolver().openInputStream(uri); }
        catch (SecurityException e) { throw new IOException("The file cannot be read; pick it again", e); }
        if (raw == null) throw new IOException("The file cannot be read; pick it again");
        try (InputStream in = new BufferedInputStream(raw, 1 << 20)) {
            ReleaseFile f = ReleaseFile.read(in);
            if (f.minLoader > loaderVersionCode(c)) throw new IOException(NEEDS_NEWER_LOADER);
            File dir = dir(c);
            if (!dir.isDirectory() && !dir.mkdirs()) throw new IOException("Cannot create the loader's release folder");
            int current = checkedSequence(c);
            long need = f.bytesNeeded(dir, current), free = dir.getUsableSpace();
            if (Math.addExact(need, RESERVE) > free) throw new IOException(String.format(Locale.US,
                    "Not enough free space: unpacking needs %.1f GB, the phone has %.1f GB free", need / 1e9, free / 1e9));
            List<String> written = f.unpack(in, dir, current, progress, part -> checkIndex(c, part, current));
            synchronized (Store.class) { cached = null; }
            if (written.contains(ReleaseFile.INDEX)) checkedSequence(c); // records the new sequence once it is checked
            int packs = written.size() - (written.contains(ReleaseFile.INDEX) ? 1 : 0);
            return (f.update ? "Update " : "Version ") + f.release + " unpacked (" + packs + (packs == 1 ? " new file)." : " new files).")
                    + (f.sequence < current ? " A newer version is already unpacked; it stays." : "");
        }
    }

    /**
     * The sequence of the release this phone last checked against the publisher signature. The sequence in a release
     * file's header is not signed, so it never counts on its own: a file that only claims a high sequence cannot
     * stop real updates. A release.thp this phone cannot check yet (no content key) keeps the last checked value.
     */
    static int checkedSequence(Context c) {
        try { return release(c).sequence; } // release() records it
        catch (IOException | RuntimeException e) { return prefs(c).getInt(CHECKED, 0); }
    }

    /**
     * A new release.thp replaces the old one only when it is signed by the publisher and not older than the release
     * already checked. Without its content key (a new activation is due) it cannot be checked yet: it is taken, and its
     * sequence counts only once it is checked.
     */
    private static void checkIndex(Context c, File part, int current) throws IOException {
        Release r;
        try { r = read(c, part); }
        catch (NeedsActivation e) { return; }
        if (r.sequence < current) throw new IOException("This game file holds an older version than the one already unpacked; the newer one stays");
    }

    static final String NEWEST_LOADER = "https://github.com/iHealthSi/TwinHorizons/releases/latest";
    static final String NEEDS_NEWER_LOADER = "This game file needs a newer loader. Install the newest loader from "
            + NEWEST_LOADER + " over this one, then open the game file again. Nothing was changed.";

    static long loaderVersionCode(Context c) {
        try {
            android.content.pm.PackageInfo p = c.getPackageManager().getPackageInfo(c.getPackageName(), 0);
            return android.os.Build.VERSION.SDK_INT >= 28 ? p.getLongVersionCode() : p.versionCode;
        } catch (android.content.pm.PackageManager.NameNotFoundException e) { return 0; }
    }

    /** Deletes unpacked .thp files that the current signed release no longer lists. */
    static void cleanup(Context c, Release r) {
        File[] all = dir(c).listFiles((x, n) -> n.endsWith(".thp") && !n.equals(ReleaseFile.INDEX) && !r.files.contains(n));
        if (all != null) for (File f : all) f.delete();
    }

    // ---------- device key and activation ----------

    static String deviceCode() throws IOException {
        try {
            KeyStore ks = KeyStore.getInstance("AndroidKeyStore");
            ks.load(null);
            if (!ks.containsAlias(ALIAS)) {
                KeyPairGenerator g = KeyPairGenerator.getInstance(KeyProperties.KEY_ALGORITHM_RSA, "AndroidKeyStore");
                g.initialize(new KeyGenParameterSpec.Builder(ALIAS, KeyProperties.PURPOSE_DECRYPT).setKeySize(2048)
                        .setDigests(KeyProperties.DIGEST_SHA256, KeyProperties.DIGEST_SHA1)
                        .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_RSA_OAEP).build());
                g.generateKeyPair();
            }
            byte[] spki = ks.getCertificate(ALIAS).getPublicKey().getEncoded();
            return "THD1-" + Base64.encodeToString(spki, Base64.URL_SAFE | Base64.NO_PADDING | Base64.NO_WRAP);
        } catch (GeneralSecurityException e) { throw new IOException("This phone cannot create a device key", e); }
    }

    /** The keys and name inside a THA2 or THA3 activation code; only this phone's device key opens it.
     *  THA3: 03 | flags (1 phone part, 2 PC part) | nonce 12 | phone part 256 | PC part 143 | key ring. */
    static Thp.Ring openCode(String code) throws IOException {
        code = code.replaceAll("\\s", "");
        boolean v3 = code.startsWith("THA3-");
        if (!v3 && !code.startsWith("THA2-")) throw new IOException("An activation code starts with THA2- or THA3-");
        byte[] raw;
        try { raw = Base64.decode(code.substring(5), Base64.URL_SAFE); }
        catch (IllegalArgumentException e) { throw new IOException("The activation code is damaged; copy it again"); }
        if (!v3) {
            if (raw.length < 256 + 12 + 16 + 2) throw new IOException("The activation code is damaged; copy it again");
            return Thp.ring(open(Arrays.copyOfRange(raw, 0, 256)), raw);
        }
        if (raw.length < 14 || raw[0] != 3) throw new IOException("The activation code is damaged; copy it again");
        int flags = raw[1] & 0xff;
        if ((flags & 1) == 0) throw new IOException("This activation code is for a PC only. Ask for a code for this phone.");
        int headEnd = 14 + 256 + ((flags & 2) != 0 ? 143 : 0);
        if (raw.length < headEnd + 16 + 2) throw new IOException("The activation code is damaged; copy it again");
        return Thp.ring3(open(Arrays.copyOfRange(raw, 14, 270)), raw, headEnd);
    }

    /** Opens an activation code with the device key and keeps it for each key it carries; returns {key count, name}. */
    static String[] activate(Context c, String code) throws IOException {
        code = code.replaceAll("\\s", "");
        Thp.Ring r = openCode(code);
        SharedPreferences.Editor e = prefs(c).edit();
        for (String id : r.keys.keySet()) e.putString("activation-" + id, code);
        e.putString("activationName", r.name);
        e.apply();
        synchronized (KEYS) { KEYS.putAll(r.keys); }
        synchronized (Store.class) { cached = null; }
        return new String[]{Integer.toString(r.keys.size()), r.name};
    }

    private static byte[] open(byte[] sealed) throws IOException {
        try {
            KeyStore ks = KeyStore.getInstance("AndroidKeyStore");
            ks.load(null);
            Key priv = ks.getKey(ALIAS, null);
            if (priv == null) throw new IOException("This phone has no device key yet; show the device code first");
            Cipher rsa = Cipher.getInstance("RSA/ECB/OAEPWithSHA-256AndMGF1Padding");
            rsa.init(Cipher.DECRYPT_MODE, priv, new OAEPParameterSpec("SHA-256", "MGF1", MGF1ParameterSpec.SHA1, PSource.PSpecified.DEFAULT));
            return rsa.doFinal(sealed);
        } catch (GeneralSecurityException e) {
            throw new IOException("This activation code was made for another phone", e);
        }
    }

    /** The content key for a key id, opened from the kept activation code; null when this phone has none. */
    static byte[] contentKey(Context c, String hexId) throws IOException {
        synchronized (KEYS) { if (KEYS.containsKey(hexId)) return KEYS.get(hexId); }
        String code = prefs(c).getString("activation-" + hexId, null);
        if (code == null) return null;
        Thp.Ring r = openCode(code);
        synchronized (KEYS) { KEYS.putAll(r.keys); }
        return r.keys.get(hexId);
    }

    static boolean anyActivation(Context c) {
        for (String k : prefs(c).getAll().keySet()) if (k.startsWith("activation-")) return true;
        return false;
    }

    /** The content key of one .thp file, named in its header. */
    static byte[] keyFor(Context c, InputStream in) throws IOException {
        in.mark(Thp.HEADER);
        byte[] head = Thp.readFully(in, Thp.HEADER);
        in.reset();
        byte[] id = Thp.headerKeyId(head);
        if (id == null) throw new IOException("Not a Twin Horizons file");
        byte[] key = contentKey(c, Thp.hex(id));
        if (key == null) throw new NeedsActivation();
        return key;
    }

    /** The game files need a content key this phone has no activation for yet. */
    static final class NeedsActivation extends IOException {
        NeedsActivation() { super("These game files need a new activation code from the publisher"); }
    }

    // ---------- release ----------

    static final class Release {
        final JSONObject body, game, manifest;
        final byte[] manifestBytes, manifestSignature;
        final Set<String> files = new HashSet<>();
        final String id, keyId;
        final int sequence;
        Release(JSONObject body, String keyId) throws JSONException {
            this.body = body; this.keyId = keyId;
            id = body.getString("release"); sequence = body.getInt("sequence"); game = body.getJSONObject("game");
            manifestBytes = Base64.decode(body.getString("manifest"), Base64.DEFAULT);
            manifestSignature = Base64.decode(body.getString("manifestSignature"), Base64.DEFAULT);
            manifest = new JSONObject(new String(manifestBytes, StandardCharsets.UTF_8));
            JSONArray a = body.getJSONArray("files");
            for (int i = 0; i < a.length(); i++) files.add(a.getString(i));
        }
        String gamePackage() { return manifest.optString("packageName"); }
        /** The signed delta that turns the installed game APK (SHA-256 hex) into this release's, or null. */
        JSONObject deltaFor(String installedSha) {
            JSONArray d = body.optJSONArray("apkDeltas");
            if (d == null || installedSha == null || installedSha.isEmpty()) return null;
            for (int i = 0; i < d.length(); i++) {
                JSONObject o = d.optJSONObject(i);
                if (o != null && installedSha.equals(o.optString("sourceSha256")) && files.contains(o.optString("file"))) return o;
            }
            return null;
        }
    }

    /** The unpacked release, decrypted and checked against the publisher signature. */
    static Release release(Context c) throws IOException {
        File index = new File(dir(c), ReleaseFile.INDEX);
        if (!index.isFile()) throw new IOException("No game files yet: open the game file (.thpack)");
        long stamp = index.lastModified() * 31 + index.length();
        synchronized (Store.class) { if (cached != null && cachedStamp == stamp) return cached; }
        Release r = read(c, index);
        // An index taken unchecked (no content key then) is checked here once the key is there: it may not be older
        // than the release this phone checked before.
        JSONObject min = r.body.optJSONObject("minLoader");
        if (min != null && min.optLong("versionCode") > loaderVersionCode(c))
            throw new IOException("These game files need loader " + min.optString("version", "") + " or newer. Install it from "
                    + NEWEST_LOADER + " over this one.");
        if (r.sequence < prefs(c).getInt(CHECKED, 0))
            throw new IOException("These game files are older than the version this phone had; open the newest game file (.thpack) again");
        if (prefs(c).getInt(CHECKED, -1) != r.sequence) prefs(c).edit().putInt(CHECKED, r.sequence).remove("sequence").apply();
        synchronized (Store.class) { cached = r; cachedStamp = stamp; }
        return r;
    }

    /** A release index file, decrypted and checked against the publisher signature. */
    private static Release read(Context c, File index) throws IOException {
        ByteArrayOutputStream plain = new ByteArrayOutputStream();
        String keyId;
        try (InputStream in = new BufferedInputStream(new FileInputStream(index))) {
            byte[] key = keyFor(c, in);
            keyId = Thp.hex(Thp.keyId(key));
            Thp.decrypt(key, in, plain, null);
        } catch (GeneralSecurityException e) { throw new IOException(e); }
        try {
            JSONObject outer = new JSONObject(new String(plain.toByteArray(), StandardCharsets.UTF_8));
            if (!"twin-horizons-release".equals(outer.optString("format")) || outer.optInt("version") != 1) throw new IOException("Unknown release format");
            byte[] body = Base64.decode(outer.getString("body"), Base64.DEFAULT);
            verify(c, body, Base64.decode(outer.getString("signature"), Base64.DEFAULT));
            Release r = new Release(new JSONObject(new String(body, StandardCharsets.UTF_8)), keyId);
            verify(c, r.manifestBytes, r.manifestSignature);
            return r;
        } catch (JSONException e) { throw new IOException("The release index is damaged", e); }
    }

    /** The publisher's public key from the APK, read once. */
    private static PublicKey publisherKey(Context c) throws IOException, GeneralSecurityException {
        PublicKey k = publisherKey;
        if (k != null) return k;
        ByteArrayOutputStream der = new ByteArrayOutputStream();
        try (InputStream in = c.getResources().openRawResource(R.raw.publisher)) {
            byte[] b = new byte[4096];
            for (int n; (n = in.read(b)) > 0; ) der.write(b, 0, n);
        }
        return publisherKey = KeyFactory.getInstance("RSA").generatePublic(new X509EncodedKeySpec(der.toByteArray()));
    }

    static void verify(Context c, byte[] data, byte[] signature) throws IOException {
        try {
            Signature s = Signature.getInstance("SHA256withRSA");
            s.initVerify(publisherKey(c));
            s.update(data);
            if (!s.verify(signature)) throw new IOException("The release is not signed by the Twin Horizons publisher");
        } catch (GeneralSecurityException e) { throw new IOException("Cannot check the release signature", e); }
    }
}
