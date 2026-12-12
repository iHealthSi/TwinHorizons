package app.twinhorizons.loader;

import java.io.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.StandardCopyOption;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.*;

/**
 * The THR1 release file (docs/design.md, "Release file"): one file that carries release.thp and the .thp files of a
 * full release or of an update. The loader unpacks it into its own storage. Plain Java: also runs on a PC for the
 * format tests.
 */
public final class ReleaseFile {
    public static final String INDEX = "release.thp";
    private static final byte[] MAGIC = {'T', 'H', 'R', '1'};
    private static final int MAX_ENTRIES = 10000;

    public static final class Entry {
        public final String name;
        public final long size;
        final byte[] sha256;
        Entry(String name, long size, byte[] sha256) { this.name = name; this.size = size; this.sha256 = sha256; }
    }

    public final String release;
    public final int sequence;
    public final boolean update;
    public final List<Entry> entries;

    private ReleaseFile(String release, int sequence, boolean update, List<Entry> entries) {
        this.release = release; this.sequence = sequence; this.update = update; this.entries = entries;
    }

    /** Reads the header; `in` then stands at the first file's bytes. */
    public static ReleaseFile read(InputStream in) throws IOException {
        DataInputStream d = new DataInputStream(in);
        try {
            byte[] magic = new byte[4];
            d.readFully(magic);
            if (!Arrays.equals(magic, MAGIC)) throw new IOException("This is not a Twin Horizons game file. Pick the file that ends in .thpack");
            int sequence = d.readInt();
            int kind = d.readUnsignedByte();
            if (kind > 1) throw new IOException("Unknown release file version: update the loader");
            String release = text(d, 64);
            int count = d.readInt();
            if (count < 1 || count > MAX_ENTRIES) throw damaged();
            List<Entry> entries = new ArrayList<>(count);
            Set<String> seen = new HashSet<>();
            for (int i = 0; i < count; i++) {
                String name = text(d, 128);
                long size = d.readLong();
                byte[] sha = new byte[32];
                d.readFully(sha);
                if (!validName(name) || !seen.add(name) || size < 0) throw damaged();
                entries.add(new Entry(name, size, sha));
            }
            return new ReleaseFile(release, sequence, kind == 1, Collections.unmodifiableList(entries));
        } catch (EOFException e) {
            throw new IOException("The release file is cut short; download it again", e);
        }
    }

    /** A plain file name: letters, digits, dot, dash, underscore, ending in .thp; never a path. */
    public static boolean validName(String name) {
        return name.matches("[A-Za-z0-9][A-Za-z0-9._-]{0,95}\\.thp") && !name.contains("..");
    }

    public long totalSize() {
        long n = 0;
        for (Entry e : entries) n += e.size;
        return n;
    }

    private boolean keeps(Entry e, File dir, int current) {
        File target = new File(dir, e.name);
        // release.thp: an older release file never replaces a newer index. Other names carry their content hash.
        return e.name.equals(INDEX) ? sequence < current : target.isFile() && target.length() == e.size;
    }

    /** Bytes that unpack() writes into `dir`. */
    public long bytesNeeded(File dir, int current) {
        long n = 0;
        for (Entry e : entries) if (!keeps(e, dir, current)) n += e.size;
        return n;
    }

    /**
     * Unpacks the files after the header into `dir`. A file already there with the same name and size is skipped; a
     * new file is written as name.part, checked against its SHA-256 and renamed. release.thp is renamed last, after
     * every other file arrived whole, and only when this file's sequence is not lower than `current`. Returns the
     * names written.
     */
    public List<String> unpack(InputStream in, File dir, int current, Thp.Progress progress) throws IOException {
        if (!dir.isDirectory() && !dir.mkdirs()) throw new IOException("Cannot create " + dir);
        File[] stale = dir.listFiles((x, n) -> n.endsWith(".part"));
        if (stale != null) for (File f : stale) f.delete();
        MessageDigest sha;
        try { sha = MessageDigest.getInstance("SHA-256"); } catch (NoSuchAlgorithmException e) { throw new IOException(e); }
        long total = totalSize(), done = 0;
        byte[] buf = new byte[1 << 20];
        List<String> written = new ArrayList<>();
        File index = null;
        try {
            for (Entry e : entries) {
                if (keeps(e, dir, current)) {
                    skipFully(in, e.size);
                    done += e.size;
                    if (progress != null) progress.bytes(done, total);
                    continue;
                }
                File part = new File(dir, e.name + ".part");
                sha.reset();
                try (FileOutputStream out = new FileOutputStream(part)) {
                    long left = e.size;
                    while (left > 0) {
                        int n = in.read(buf, 0, (int) Math.min(buf.length, left));
                        if (n < 0) throw new IOException("The release file is cut short; download it again");
                        out.write(buf, 0, n);
                        sha.update(buf, 0, n);
                        left -= n;
                        done += n;
                        if (progress != null) progress.bytes(done, total);
                    }
                    out.getFD().sync();
                }
                if (!Arrays.equals(sha.digest(), e.sha256)) throw new IOException("The release file is damaged (" + e.name + "); download it again");
                if (e.name.equals(INDEX)) { index = part; continue; }
                Files.move(part.toPath(), new File(dir, e.name).toPath(), StandardCopyOption.ATOMIC_MOVE);
                written.add(e.name);
            }
            if (in.read() != -1) throw new IOException("The release file is damaged (extra bytes); download it again");
            if (index != null) {
                Files.move(index.toPath(), new File(dir, INDEX).toPath(), StandardCopyOption.ATOMIC_MOVE);
                written.add(INDEX);
                index = null;
            }
            return written;
        } finally {
            File[] left = dir.listFiles((x, n) -> n.endsWith(".part"));
            if (left != null) for (File f : left) f.delete();
        }
    }

    private static void skipFully(InputStream in, long n) throws IOException {
        while (n > 0) {
            long s = in.skip(n);
            if (s <= 0) {
                if (in.read() < 0) throw new IOException("The release file is cut short; download it again");
                s = 1;
            }
            n -= s;
        }
    }

    private static String text(DataInputStream d, int max) throws IOException {
        int n = d.readUnsignedShort();
        if (n == 0 || n > max) throw damaged();
        byte[] b = new byte[n];
        d.readFully(b);
        return new String(b, StandardCharsets.UTF_8);
    }

    private static IOException damaged() { return new IOException("The release file is damaged; download it again"); }
}
