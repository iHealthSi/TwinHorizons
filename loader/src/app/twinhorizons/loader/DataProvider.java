package app.twinhorizons.loader;

import android.content.*;
import android.content.pm.*;
import android.database.Cursor;
import android.net.Uri;
import android.os.*;
import java.io.*;
import java.security.MessageDigest;
import java.util.List;
import java.util.concurrent.*;

/**
 * What the game reads from the loader: the activation status, the signed game
 * manifest and the decrypted packs. Files go only to the game package with the signing certificate the signed
 * release names.
 */
public final class DataProvider extends ContentProvider {
    /** Stream writers. Not a fixed-size pool: each writer blocks until the game reads its pipe, so a game that opens
     *  more streams than a fixed pool has threads, and reads the last one first, would wait forever. Idle threads
     *  are reused and end after a minute. */
    private static final ExecutorService STREAMS = Executors.newCachedThreadPool(r -> {
        Thread t = new Thread(r, "pack-stream");
        t.setDaemon(true);
        return t;
    });

    @Override public boolean onCreate() { return true; }

    @Override public Bundle call(String method, String arg, Bundle extras) {
        Bundle out = new Bundle();
        if (!"status".equals(method)) return out;
        try {
            Store.Release r = Store.release(getContext());
            out.putBoolean("activated", true);
            if (isGame(r)) { // details only for the game itself
                out.putString("release", r.id);
                out.putInt("sequence", r.sequence);
                out.putString("keyId", r.keyId);
            }
        } catch (IOException | RuntimeException e) {
            out.putBoolean("activated", false);
            out.putString("message", e.getMessage());
        }
        return out;
    }

    private boolean isGame(Store.Release r) {
        String caller = getCallingPackage(), pinned = r.game.optString("signerSha256");
        return caller != null && caller.equals(r.gamePackage()) && !pinned.isEmpty() && pinned.equals(signer(getContext(), caller));
    }

    private Store.Release allowedRelease() throws FileNotFoundException {
        try {
            Store.Release r = Store.release(getContext());
            String caller = getCallingPackage();
            if (caller == null || !caller.equals(r.gamePackage())) throw new SecurityException("Only the game can read these files");
            String pinned = r.game.optString("signerSha256");
            if (pinned.isEmpty() || !pinned.equals(signer(getContext(), caller))) throw new SecurityException("The game app is not the signed Twin Horizons game");
            return r;
        } catch (IOException e) {
            throw new FileNotFoundException(e.getMessage());
        }
    }

    @SuppressWarnings("deprecation")
    static String signer(Context c, String pkg) {
        try {
            PackageManager pm = c.getPackageManager();
            Signature[] sigs;
            if (Build.VERSION.SDK_INT >= 28) {
                SigningInfo info = pm.getPackageInfo(pkg, PackageManager.GET_SIGNING_CERTIFICATES).signingInfo;
                if (info == null || info.hasMultipleSigners()) return "";
                sigs = info.getSigningCertificateHistory();
            } else sigs = pm.getPackageInfo(pkg, PackageManager.GET_SIGNATURES).signatures;
            if (sigs == null || sigs.length == 0) return "";
            return Thp.hex(MessageDigest.getInstance("SHA-256").digest(sigs[sigs.length - 1].toByteArray()));
        } catch (Exception e) {
            return "";
        }
    }

    @Override public ParcelFileDescriptor openFile(Uri uri, String mode) throws FileNotFoundException {
        if (!"r".equals(mode)) throw new FileNotFoundException("Read only");
        Store.Release r = allowedRelease();
        List<String> path = uri.getPathSegments();
        final Context c = getContext();
        ParcelFileDescriptor[] pipe = null;
        try {
            pipe = ParcelFileDescriptor.createReliablePipe();
            if (path.size() == 2 && path.get(0).equals("release")) {
                byte[] data = path.get(1).equals("manifest") ? r.manifestBytes : path.get(1).equals("signature") ? r.manifestSignature : null;
                if (data == null) throw new FileNotFoundException("Unknown release item");
                writer(pipe[1], out -> out.write(data));
            } else if (path.size() == 2 && path.get(0).equals("pack")) {
                String name = path.get(1) + ".thp";
                if (!r.files.contains(name) || name.startsWith("g-") || name.startsWith("d-")) throw new FileNotFoundException("Not a pack of this release: " + path.get(1));
                writer(pipe[1], out -> {
                    try (InputStream in = Store.open(c, name)) { Thp.decrypt(Store.keyFor(c, in), in, out, null); }
                });
            } else throw new FileNotFoundException("Unknown item");
            return pipe[0];
        } catch (IOException e) {
            if (pipe != null) for (ParcelFileDescriptor end : pipe) try { end.close(); } catch (IOException ignored) { }
            throw e instanceof FileNotFoundException ? (FileNotFoundException) e : new FileNotFoundException(e.getMessage());
        }
    }

    private interface Body { void write(OutputStream out) throws IOException; }

    private static void writer(ParcelFileDescriptor end, Body body) {
        STREAMS.execute(() -> {
            // Success closes the pipe normally; a failure closes it with an error, so the game sees a failed read
            // and never a short file that looks complete. The stream borrows the descriptor: `end` owns and closes it.
            OutputStream out = new BufferedOutputStream(new FileOutputStream(end.getFileDescriptor()), 128 << 10);
            try {
                body.write(out);
                out.flush();
                end.close();
            } catch (Throwable e) {
                String m = e.getMessage() != null ? e.getMessage() : e.getClass().getSimpleName();
                try { end.closeWithError(m); } catch (IOException ignored) { }
            } finally {
                try { end.close(); } catch (IOException ignored) { } // does nothing when already closed
            }
        });
    }

    @Override public Cursor query(Uri u, String[] p, String s, String[] a, String o) { return null; }
    @Override public String getType(Uri u) { return "application/octet-stream"; }
    @Override public Uri insert(Uri u, ContentValues v) { throw new UnsupportedOperationException(); }
    @Override public int delete(Uri u, String s, String[] a) { throw new UnsupportedOperationException(); }
    @Override public int update(Uri u, ContentValues v, String s, String[] a) { throw new UnsupportedOperationException(); }
}
