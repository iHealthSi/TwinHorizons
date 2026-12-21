package app.twinhorizons.loader;

import java.io.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.StandardCopyOption;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.*;

/**
 * The THR1 release file: one file that carries release.thp and the .thp files of a
 * full release or of an update. The loader unpacks it into its own storage. Plain Java: also runs on a PC for the
 * format tests.
 */
public final class ReleaseFile {
    public static final String INDEX = "release.thp";
    private static final byte[] MAGIC = {'T', 'H', 'R', '1'};
    private static final int MAX_ENTRIES = 10000;
    /** 64 GiB: far above any file of a release, and 10000 such sizes still add up far below Long.MAX_VALUE. */
    public static final long MAX_SIZE = 1L << 36;

    public static final class Entry {
        public final String name;
        public final long size;
        final byte[] sha256;
        Entry(String name, long size, byte[] sha256) { this.name = name; this.size = size; this.sha256 = sha256; }
    }

    public final String release;
    public final int sequence;
    public final boolean update;
    /** Lowest loader versionCode that can use this file (header kinds 2 and 3), else 0. */
    public final int minLoader;
    public final List<Entry> entries;

    private ReleaseFile(String release, int sequence, boolean update, int minLoader, List<Entry> entries) {
        this.release = release; this.sequence = sequence; this.update = update; this.minLoader = minLoader; this.entries = entries;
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
            // 0 full, 1 update; 2 and 3 the same with a u32 minimum loader versionCode (loaders before 0.0.7 stop here).
            if (kind > 3) throw new IOException("Unknown release file version: update the loader");
            int minLoader = kind >= 2 ? d.readInt() : 0;
            if (minLoader < 0) throw damaged();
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
                if (!validName(name) || !seen.add(name) || size < 0 || size > MAX_SIZE) throw damaged();
                entries.add(new Entry(name, size, sha));
            }
            return new ReleaseFile(release, sequence, kind == 1 || kind == 3, minLoader, Collections.unmodifiableList(entries));
        } catch (EOFException e) {
            throw new IOException("The release file is cut short; download it again", e);
        }
    }

    /** A plain file name: letters, digits, dot, dash, underscore, ending in .thp; never a path. */
    public static boolean validName(String name) {
        return name.matches("[A-Za-z0-9][A-Za-z0-9._-]{0,95}\\.thp") && !name.contains("..");
    }

    public long totalSize() throws IOException {
        long n = 0;
        try { for (Entry e : entries) n = Math.addExact(n, e.size); } catch (ArithmeticException x) { throw damaged(); }
        return n;
    }

    /**
     * release.thp: an older release file never replaces a newer index. Another file is kept when the one in `dir` has
     * the same size and, with `check`, the same SHA-256: a damaged file of the right size is written again.
     */
    private boolean keeps(Entry e, File dir, int current, boolean check) throws IOException {
        if (e.name.equals(INDEX)) return sequence < current;
        File target = new File(dir, e.name);
        if (!target.isFile() || target.length() != e.size) return false;
        return !check || Arrays.equals(shaOf(dir, target), e.sha256);
    }

    /** Bytes that unpack() writes into `dir` (a kept file of the right size counts as kept; unpack checks its hash). */
    public long bytesNeeded(File dir, int current) throws IOException {
        long n = 0;
        try { for (Entry e : entries) if (!keeps(e, dir, current, false)) n = Math.addExact(n, e.size); }
        catch (ArithmeticException x) { throw damaged(); }
        return n;
    }

    /** Checks the new release.thp (still name.part) before it replaces the old one; throws to keep the old one. */
    public interface IndexCheck { void check(File part) throws IOException; }

    public List<String> unpack(InputStream in, File dir, int current, Thp.Progress progress) throws IOException {
        return unpack(in, dir, current, progress, null);
    }

    /**
     * Unpacks the files after the header into `dir`. A file already there with the same name and size is skipped; a
     * new file is written as name.part, checked against its SHA-256 and renamed. release.thp is renamed last, after
     * every other file arrived whole, and only when this file's sequence is not lower than `current`. Returns the
     * names written.
     */
    public List<String> unpack(InputStream in, File dir, int current, Thp.Progress progress, IndexCheck check) throws IOException {
        if (!dir.isDirectory() && !dir.mkdirs()) throw new IOException("Cannot create " + dir);
        File[] stale = dir.listFiles((x, n) -> n.endsWith(".part"));
        if (stale != null) for (File f : stale) f.delete();
        MessageDigest sha;
        try { sha = MessageDigest.getInstance("SHA-256"); } catch (NoSuchAlgorithmException e) { throw new IOException(e); }
        long total = bytesNeeded(dir, current), done = 0;
        byte[] buf = new byte[1 << 20];
        List<String> written = new ArrayList<>();
        File index = null;
        try {
            for (Entry e : entries) {
                if (keeps(e, dir, current, true)) {
                    skipFully(in, e.size);
                    continue;
                }
                if (keeps(e, dir, current, false)) total += e.size;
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
                File target = new File(dir, e.name);
                Files.move(part.toPath(), target.toPath(), StandardCopyOption.ATOMIC_MOVE);
                record(dir, target, e.sha256);
                written.add(e.name);
            }
            if (in.read() != -1) throw new IOException("The release file is damaged (extra bytes); download it again");
            if (total == 0 && progress != null) progress.bytes(0, 0);
            if (index != null) {
                if (check != null) check.check(index);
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

    // ---------- SHA-256 of the files already unpacked ----------
    // One line per file in a file next to `dir` (out of reach of release file names): name size time sha256. A file
    // whose size and time still match its line is not hashed again.

    private Map<String, String> records;
    private File recordsDir;

    private static File recordsFile(File dir) {
        File abs = dir.getAbsoluteFile();
        return new File(abs.getParentFile(), abs.getName() + ".verified");
    }

    private Map<String, String> records(File dir) {
        if (records != null && dir.equals(recordsDir)) return records;
        records = new HashMap<>();
        recordsDir = dir;
        File f = recordsFile(dir);
        if (f.isFile()) {
            try (BufferedReader r = new BufferedReader(new InputStreamReader(new FileInputStream(f), StandardCharsets.UTF_8))) {
                for (String line; (line = r.readLine()) != null; ) {
                    int sp = line.indexOf(' ');
                    if (sp > 0) records.put(line.substring(0, sp), line.substring(sp + 1));
                }
            } catch (IOException ignored) { records.clear(); }
        }
        return records;
    }

    private static String stamp(File f) { return f.length() + " " + f.lastModified() + " "; }

    private byte[] shaOf(File dir, File f) throws IOException {
        String line = records(dir).get(f.getName()), stamp = stamp(f);
        if (line != null && line.startsWith(stamp) && line.length() == stamp.length() + 64) return unhex(line.substring(stamp.length()));
        MessageDigest sha;
        try { sha = MessageDigest.getInstance("SHA-256"); } catch (NoSuchAlgorithmException e) { throw new IOException(e); }
        byte[] buf = new byte[1 << 20];
        try (InputStream in = new FileInputStream(f)) {
            for (int n; (n = in.read(buf)) > 0; ) sha.update(buf, 0, n);
        }
        byte[] digest = sha.digest();
        record(dir, f, digest);
        return digest;
    }

    private void record(File dir, File f, byte[] sha) throws IOException {
        records(dir).put(f.getName(), stamp(f) + Thp.hex(sha));
        File out = recordsFile(dir), tmp = new File(out.getPath() + ".tmp");
        try (Writer w = new OutputStreamWriter(new FileOutputStream(tmp), StandardCharsets.UTF_8)) {
            for (Map.Entry<String, String> e : records.entrySet())
                if (new File(dir, e.getKey()).isFile()) w.write(e.getKey() + " " + e.getValue() + "\n");
        }
        Files.move(tmp.toPath(), out.toPath(), StandardCopyOption.REPLACE_EXISTING, StandardCopyOption.ATOMIC_MOVE);
    }

    private static byte[] unhex(String s) {
        byte[] b = new byte[s.length() / 2];
        for (int i = 0; i < b.length; i++) b[i] = (byte) Integer.parseInt(s.substring(2 * i, 2 * i + 2), 16);
        return b;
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
