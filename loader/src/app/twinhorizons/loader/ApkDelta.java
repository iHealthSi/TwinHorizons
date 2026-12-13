package app.twinhorizons.loader;

import java.io.*;
import java.security.MessageDigest;
import java.util.Arrays;

/**
 * Rebuilds a new game APK from the APK installed on the phone and a THD1 delta (th_pack.py apk_delta): copies of the
 * unchanged parts of the installed APK, and the sent bytes for the rest. The result counts only when its SHA-256 and
 * size equal the signed release's game entry. Plain Java: the host tests run it on a PC.
 *
 * THD1 (big-endian): magic "THD1", source SHA-256 (32 bytes), target SHA-256 (32), u64 target size, u32 op count, ops,
 * then the sent bytes. Op: u8 0 + u64 offset + u64 length (copy from the installed APK), or u8 1 + u64 length (sent).
 */
public final class ApkDelta {
    private ApkDelta() {}

    static final int MAX_OPS = 100000;

    /** Writes the rebuilt APK to `out`; returns its SHA-256 (hex). Throws when anything does not match. */
    public static String rebuild(File installed, InputStream delta, String expectedSha, long expectedSize, OutputStream out,
                                 Thp.Progress progress) throws IOException {
        DataInputStream in = new DataInputStream(delta);
        byte[] magic = new byte[4], source = new byte[32], target = new byte[32];
        in.readFully(magic);
        if (magic[0] != 'T' || magic[1] != 'H' || magic[2] != 'D' || magic[3] != '1') throw new IOException("not a game app delta");
        in.readFully(source);
        in.readFully(target);
        long size = in.readLong();
        int count = in.readInt();
        if (!Thp.hex(target).equals(expectedSha) || size != expectedSize) throw new IOException("the delta is for another game app version");
        if (count < 0 || count > MAX_OPS) throw new IOException("damaged game app delta");
        if (!Arrays.equals(sha(installed), source)) throw new IOException("the delta does not fit the installed game app");
        long[] offsets = new long[count], lengths = new long[count];
        long sum = 0;
        for (int i = 0; i < count; i++) {
            int kind = in.readUnsignedByte();
            if (kind == 0) offsets[i] = in.readLong();
            else if (kind == 1) offsets[i] = -1;
            else throw new IOException("damaged game app delta");
            lengths[i] = in.readLong();
            if (lengths[i] < 0 || lengths[i] > expectedSize - sum) throw new IOException("damaged game app delta");
            sum += lengths[i];
        }
        if (sum != expectedSize) throw new IOException("damaged game app delta");
        MessageDigest md = digest();
        byte[] buf = new byte[1 << 17];
        long total = 0;
        try (RandomAccessFile src = new RandomAccessFile(installed, "r")) {
            for (int i = 0; i < count; i++) {
                long length = lengths[i];
                if (offsets[i] >= 0) {
                    if (offsets[i] > src.length() || length > src.length() - offsets[i]) throw new IOException("damaged game app delta");
                    src.seek(offsets[i]);
                }
                for (long left = length; left > 0; ) {
                    int r = offsets[i] >= 0 ? src.read(buf, 0, (int) Math.min(left, buf.length)) : in.read(buf, 0, (int) Math.min(left, buf.length));
                    if (r < 0) throw new EOFException("damaged game app delta");
                    out.write(buf, 0, r); md.update(buf, 0, r); left -= r;
                }
                total += length;
                if (progress != null) progress.bytes(total, expectedSize);
            }
        }
        if (in.read() != -1) throw new IOException("damaged game app delta");
        String got = Thp.hex(md.digest());
        if (total != expectedSize || !got.equals(expectedSha)) throw new IOException("the rebuilt game app does not match the signed release");
        return got;
    }

    static byte[] sha(File f) throws IOException {
        try (InputStream in = new FileInputStream(f)) {
            MessageDigest d = digest();
            byte[] b = new byte[1 << 20];
            for (int n; (n = in.read(b)) > 0; ) d.update(b, 0, n);
            return d.digest();
        }
    }

    private static MessageDigest digest() throws IOException {
        try { return MessageDigest.getInstance("SHA-256"); }
        catch (java.security.NoSuchAlgorithmException e) { throw new IOException(e); }
    }
}
