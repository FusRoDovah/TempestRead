package com.fusrodovah.tempestread;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Intent;
import android.content.pm.ServiceInfo;
import android.os.Build;
import android.os.IBinder;

/** Keeps the program awake while it saves chapters or waits for the AniList login in the browser. */
public class KeepAlive extends Service {
    @Override
    public int onStartCommand(Intent intent, int flags, int startId) {
        NotificationManager manager = getSystemService(NotificationManager.class);
        manager.createNotificationChannel(new NotificationChannel("work", "Background work", NotificationManager.IMPORTANCE_LOW));
        String text = intent == null ? null : intent.getStringExtra("text");
        Notification note = new Notification.Builder(this, "work")
                .setSmallIcon(R.drawable.ic_note).setContentTitle("TempestRead").setContentText(text)
                .setContentIntent(PendingIntent.getActivity(this, 0, new Intent(this, MainActivity.class), PendingIntent.FLAG_IMMUTABLE))
                .setOngoing(true).build();
        if (Build.VERSION.SDK_INT >= 29) startForeground(1, note, ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC);
        else startForeground(1, note);
        return START_NOT_STICKY;
    }

    @Override
    public void onTimeout(int startId, int type) {
        stopSelf(); // Android 15 allows six hours a day
    }

    @Override
    public IBinder onBind(Intent intent) {
        return null;
    }
}
