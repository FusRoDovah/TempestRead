package com.fusrodovah.tempestread;

import android.app.Activity;
import android.content.ActivityNotFoundException;
import android.content.ClipData;
import android.content.Intent;
import android.database.Cursor;
import android.net.Uri;
import android.provider.DocumentsContract;
import android.provider.OpenableColumns;
import android.util.Log;
import android.widget.Toast;

import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.SynchronousQueue;
import java.util.concurrent.TimeUnit;

/**
 * The system's file chooser. Android hands out content addresses instead of paths, so what is chosen is copied into
 * TempestRead's own folder, where the Python side can read it like any file.
 */
final class Files {
    static final int REQUEST = 7;
    private static final Intent NOTHING = new Intent();
    // Static: the activity may be made again while the chooser is open.
    private static final SynchronousQueue<Intent> ANSWER = new SynchronousQueue<>();
    private static final Object ONE_AT_A_TIME = new Object();
    private final Activity activity;

    Files(Activity activity) {
        this.activity = activity;
    }

    void answered(int result, Intent data) {
        Intent answer = result == Activity.RESULT_OK && data != null ? data : NOTHING;
        new Thread(() -> {
            try { ANSWER.offer(answer, 5, TimeUnit.SECONDS); } catch (InterruptedException ignored) { }
        }).start();
    }

    private Intent ask(Intent question) {
        synchronized (ONE_AT_A_TIME) {
            activity.runOnUiThread(() -> {
                try {
                    activity.startActivityForResult(question, REQUEST);
                } catch (ActivityNotFoundException none) {
                    answered(Activity.RESULT_CANCELED, null);
                }
            });
            try {
                Intent answer = ANSWER.poll(30, TimeUnit.MINUTES);
                return answer == null ? NOTHING : answer;
            } catch (InterruptedException stopped) {
                return NOTHING;
            }
        }
    }

    String chooseTarget(String name, String type) {
        Uri target = ask(new Intent(Intent.ACTION_CREATE_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE).setType(type)
                .putExtra(Intent.EXTRA_TITLE, name)).getData();
        return target == null ? null : target.toString();
    }

    String[] choose(String what, File folder) {
        List<String> made = new ArrayList<>();
        if (what.equals("folder")) {
            Uri tree = ask(new Intent(Intent.ACTION_OPEN_DOCUMENT_TREE)).getData();
            if (tree != null) {
                copying();
                String top = DocumentsContract.getTreeDocumentId(tree);
                File target = free(folder, clean(top.substring(Math.max(top.lastIndexOf('/'), top.lastIndexOf(':')) + 1)));
                copyTree(tree, top, target, 0);
                if (target.isDirectory()) made.add(target.getPath());
            }
        } else {
            Intent answer = ask(new Intent(Intent.ACTION_OPEN_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE).setType("*/*")
                    .putExtra(Intent.EXTRA_ALLOW_MULTIPLE, what.equals("files")));
            List<Uri> chosen = new ArrayList<>();
            ClipData many = answer.getClipData();
            for (int i = 0; many != null && i < many.getItemCount(); i++) chosen.add(many.getItemAt(i).getUri());
            if (chosen.isEmpty() && answer.getData() != null) chosen.add(answer.getData());
            if (!chosen.isEmpty()) copying();
            for (Uri file : chosen) {
                String copied = bring(file, folder);
                if (copied != null) made.add(copied);
            }
        }
        return made.toArray(new String[0]);
    }

    private void copying() {
        activity.runOnUiThread(() -> Toast.makeText(activity, "Copying…", Toast.LENGTH_SHORT).show());
    }

    /** Copy one file into folder; its path, or null. */
    String bring(Uri from, File folder) {
        String name = null;
        try (Cursor row = activity.getContentResolver().query(from, new String[]{OpenableColumns.DISPLAY_NAME}, null, null, null)) {
            if (row != null && row.moveToFirst()) name = row.getString(0);
        } catch (RuntimeException unknown) {
            Log.w("TempestRead", "No name", unknown);
        }
        return copy(from, free(folder, clean(name == null ? String.valueOf(from.getLastPathSegment()) : name)));
    }

    private String copy(Uri from, File target) {
        File folder = target.getParentFile();
        if (folder == null || !(folder.isDirectory() || folder.mkdirs())) return null;
        try (InputStream in = activity.getContentResolver().openInputStream(from)) {
            if (in == null) return null;
            try (OutputStream out = new FileOutputStream(target)) {
                copy(in, out);
            }
            return target.getPath();
        } catch (IOException | RuntimeException problem) {
            Log.w("TempestRead", "A file could not be copied", problem);
            if (target.exists() && !target.delete()) Log.w("TempestRead", "A broken copy stays");
            activity.runOnUiThread(() -> Toast.makeText(activity, target.getName() + " could not be copied", Toast.LENGTH_LONG).show());
            return null;
        }
    }

    private void copyTree(Uri tree, String id, File target, int depth) {
        if (depth > 8) return;
        String[] columns = {DocumentsContract.Document.COLUMN_DOCUMENT_ID, DocumentsContract.Document.COLUMN_DISPLAY_NAME, DocumentsContract.Document.COLUMN_MIME_TYPE};
        try (Cursor rows = activity.getContentResolver().query(DocumentsContract.buildChildDocumentsUriUsingTree(tree, id), columns, null, null, null)) {
            while (rows != null && rows.moveToNext()) {
                String name = clean(rows.getString(1));
                if (DocumentsContract.Document.MIME_TYPE_DIR.equals(rows.getString(2))) {
                    copyTree(tree, rows.getString(0), new File(target, name), depth + 1);
                } else if (name.toLowerCase(java.util.Locale.ROOT).matches(".*\\.(epub|pdf|txt|cbz|zip|jpe?g|png|gif|webp|avif|bmp|xml)")) {
                    copy(DocumentsContract.buildDocumentUriUsingTree(tree, rows.getString(0)), new File(target, name));
                }
            }
        } catch (RuntimeException problem) {
            Log.w("TempestRead", "A folder could not be read", problem);
        }
    }

    static void copy(InputStream in, OutputStream out) throws IOException {
        byte[] part = new byte[1 << 16];
        for (int size; (size = in.read(part)) > 0; ) out.write(part, 0, size);
    }

    private static String clean(String name) {
        String kept = name.replaceAll("[\\\\/:*?\"<>|\\p{Cntrl}]", " ").trim().replaceAll("^\\.+", "");
        if (kept.length() > 120) {
            int dot = kept.lastIndexOf('.');
            String ending = dot > 0 && kept.length() - dot < 8 ? kept.substring(dot) : "";
            kept = kept.substring(0, 120 - ending.length()) + ending;
        }
        return kept.isEmpty() ? "File" : kept;
    }

    private static File free(File folder, String name) {
        int dot = name.lastIndexOf('.');
        String stem = dot > 0 ? name.substring(0, dot) : name, ending = dot > 0 ? name.substring(dot) : "";
        File file = new File(folder, name);
        for (int n = 2; file.exists(); n++) file = new File(folder, stem + " (" + n + ")" + ending);
        return file;
    }
}
