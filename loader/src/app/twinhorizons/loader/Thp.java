package app.twinhorizons.loader;

import java.io.*;
import java.security.*;
import java.util.Arrays;
import javax.crypto.Cipher;
import javax.crypto.Mac;
import javax.crypto.spec.GCMParameterSpec;
import javax.crypto.spec.SecretKeySpec;

/** The THP1 encrypted file format. Plain Java: also runs on a PC for the format tests. */
public final class Thp {
    public static final int HEADER = 48;
    private static final byte[] MAGIC = {'T', 'H', 'P', '1'};
    private static final byte[] INFO = "twin-horizons pack v1".getBytes(java.nio.charset.StandardCharsets.US_ASCII);
    private Thp() {}

    public static byte[] keyId(byte[] key) throws GeneralSecurityException {
        return Arrays.copyOf(MessageDigest.getInstance("SHA-256").digest(key), 8);
    }

    static byte[] fileKey(byte[] key, byte[] salt) throws GeneralSecurityException {
        Mac mac = Mac.getInstance("HmacSHA256");
        mac.init(new SecretKeySpec(salt, "HmacSHA256"));
        byte[] prk = mac.doFinal(key);
        mac.init(new SecretKeySpec(prk, "HmacSHA256"));
        mac.update(INFO);
        mac.update((byte) 1);
        return mac.doFinal();
    }

    /** Key id of a THP1 header, or null when the bytes are not one. */
    public static byte[] headerKeyId(byte[] head) {
        if (head.length < HEADER || head[0] != 'T' || head[1] != 'H' || head[2] != 'P' || head[3] != '1') return null;
        return Arrays.copyOfRange(head, 4, 12);
    }

    public static long plainSize(byte[] head) {
        long size = 0;
        for (int i = 32; i < 40; i++) size = (size << 8) | (head[i] & 0xff);
        return size;
    }

    /** Decrypts `in` into `out` (may be null) and returns the plain SHA-256 in hex. Throws on any change of the file. */
    public static String decrypt(byte[] key, InputStream in, OutputStream out, Progress progress) throws IOException {
        byte[] head = readFully(in, HEADER);
        byte[] id = headerKeyId(head);
        try {
            if (id == null) throw new IOException("Not a Twin Horizons file");
            if (!Arrays.equals(id, keyId(key))) throw new IOException("This file needs another activation");
            if (head[12] != 20 || head[13] != 0 || head[14] != 0 || head[15] != 0) throw new IOException("Unsupported file version");
            for (int i = 40; i < 48; i++) if (head[i] != 0) throw new IOException("Unsupported file version");
            long size = plainSize(head);
            if (size < 0) throw new IOException("Invalid file size");
            int chunk = 1 << 20, cap = (int) Math.min(chunk, size);
            long count = Math.max(1, (size + chunk - 1) / chunk), left = size;
            // Reused for every chunk. `plain` has room for the tag too: Android's GCM wants output room for the whole
            // input even when it decrypts.
            byte[] block = new byte[cap + 16], plain = new byte[cap + 16];
            SecretKeySpec aesKey = new SecretKeySpec(fileKey(key, Arrays.copyOfRange(head, 16, 32)), "AES");
            Cipher aes = Cipher.getInstance("AES/GCM/NoPadding");
            MessageDigest digest = MessageDigest.getInstance("SHA-256");
            byte[] nonce = new byte[12], aad = Arrays.copyOf(head, HEADER + 1);
            for (long i = 0; i < count; i++) {
                int n = (int) Math.min(chunk, left);
                readFully(in, block, n + 16);
                for (int b = 0; b < 8; b++) nonce[11 - b] = (byte) (i >>> (8 * b));
                aad[HEADER] = (byte) (i == count - 1 ? 1 : 0);
                aes.init(Cipher.DECRYPT_MODE, aesKey, new GCMParameterSpec(128, nonce));
                aes.updateAAD(aad);
                int got;
                try { got = aes.doFinal(block, 0, n + 16, plain, 0); } catch (GeneralSecurityException e) { throw new IOException("The file is damaged or was changed", e); }
                left -= n;
                digest.update(plain, 0, got);
                if (out != null) out.write(plain, 0, got);
                if (progress != null) progress.bytes(size - left, size);
            }
            if (in.read() != -1) throw new IOException("The file is damaged (extra bytes)");
            return hex(digest.digest());
        } catch (GeneralSecurityException e) {
            throw new IOException("Decryption is not available on this phone", e);
        }
    }

    /** Keys (by key id hex) and the name of an activation code (THA2 or THA3). */
    public static final class Ring {
        public final java.util.Map<String, byte[]> keys = new java.util.LinkedHashMap<>();
        public String name = "";
    }

    /** Opens the AES part of a THA2 code with its seal (the RSA-opened 32 bytes); `raw` is the whole decoded code. */
    public static Ring ring(byte[] seal, byte[] raw) throws IOException {
        return ring(seal, Arrays.copyOfRange(raw, 256, 268), "THA2".getBytes(java.nio.charset.StandardCharsets.US_ASCII), raw, 268);
    }

    /** Opens the key ring of a THA3 code with its ring key: nonce raw[2..14], associated data "THA3" + raw[0..headEnd]
     *  (version, flags, nonce and every part), ciphertext raw[headEnd..]. */
    public static Ring ring3(byte[] ringKey, byte[] raw, int headEnd) throws IOException {
        byte[] aad = new byte[4 + headEnd];
        System.arraycopy("THA3".getBytes(java.nio.charset.StandardCharsets.US_ASCII), 0, aad, 0, 4);
        System.arraycopy(raw, 0, aad, 4, headEnd);
        return ring(ringKey, Arrays.copyOfRange(raw, 2, 14), aad, raw, headEnd);
    }

    private static Ring ring(byte[] seal, byte[] nonce, byte[] aad, byte[] raw, int from) throws IOException {
        byte[] ring;
        try {
            Cipher aes = Cipher.getInstance("AES/GCM/NoPadding");
            aes.init(Cipher.DECRYPT_MODE, new SecretKeySpec(seal, "AES"), new GCMParameterSpec(128, nonce));
            aes.updateAAD(aad);
            ring = aes.doFinal(raw, from, raw.length - from);
        } catch (GeneralSecurityException e) { throw new IOException("The activation code is damaged; copy it again", e); }
        int n = ring.length > 1 ? ring[1] & 0xff : 0;
        if (ring.length < 2 + 40 * n || ring[0] != 2 || n == 0) throw new IOException("Unknown activation code version");
        Ring r = new Ring();
        try {
            for (int i = 0; i < n; i++) {
                byte[] id = Arrays.copyOfRange(ring, 2 + 40 * i, 10 + 40 * i), key = Arrays.copyOfRange(ring, 10 + 40 * i, 42 + 40 * i);
                if (!Arrays.equals(id, keyId(key))) throw new IOException("The activation code is damaged");
                r.keys.put(hex(id), key);
            }
        } catch (GeneralSecurityException e) { throw new IOException(e); }
        r.name = new String(ring, 2 + 40 * n, ring.length - 2 - 40 * n, java.nio.charset.StandardCharsets.UTF_8);
        return r;
    }

    public interface Progress { void bytes(long done, long total); }

    static byte[] readFully(InputStream in, int n) throws IOException {
        byte[] b = new byte[n];
        readFully(in, b, n);
        return b;
    }

    static void readFully(InputStream in, byte[] b, int n) throws IOException {
        int off = 0;
        while (off < n) {
            int r = in.read(b, off, n - off);
            if (r < 0) throw new IOException("The file is cut short");
            off += r;
        }
    }

    public static String hex(byte[] b) {
        StringBuilder s = new StringBuilder(b.length * 2);
        for (byte x : b) s.append(Character.forDigit((x >> 4) & 15, 16)).append(Character.forDigit(x & 15, 16));
        return s.toString();
    }
}
