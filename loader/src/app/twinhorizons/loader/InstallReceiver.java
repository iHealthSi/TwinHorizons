package app.twinhorizons.loader;

import android.content.*;
import android.content.pm.PackageInstaller;

/** Result of an install session: opens Android's confirmation, or reports the result to the main screen. */
public final class InstallReceiver extends BroadcastReceiver {
    @Override public void onReceive(Context c, Intent intent) {
        int status = intent.getIntExtra(PackageInstaller.EXTRA_STATUS, PackageInstaller.STATUS_FAILURE);
        if (status == PackageInstaller.STATUS_PENDING_USER_ACTION) {
            Intent confirm = intent.getParcelableExtra(Intent.EXTRA_INTENT);
            if (confirm != null) { confirm.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK); c.startActivity(confirm); }
            return;
        }
        boolean ok = status == PackageInstaller.STATUS_SUCCESS;
        String message = ok ? "The game is installed. Tap Play."
                : status == PackageInstaller.STATUS_FAILURE_ABORTED ? "The installation was cancelled. Tap Install game to try again."
                : "The game was not installed: " + intent.getStringExtra(PackageInstaller.EXTRA_STATUS_MESSAGE);
        Store.prefs(c).edit().putString("installResult", message).putBoolean("installOk", ok).apply();
        c.startActivity(new Intent(c, MainActivity.class).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_SINGLE_TOP));
    }
}
