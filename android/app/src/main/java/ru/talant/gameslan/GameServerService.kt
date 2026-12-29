package ru.talant.gameslan

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.net.wifi.WifiManager
import android.os.Build
import android.os.IBinder
import android.os.PowerManager
import android.util.Log
import java.util.concurrent.Executors

class GameServerService : Service() {
    private val worker = Executors.newSingleThreadExecutor()
    private lateinit var wakeLock: PowerManager.WakeLock
    private lateinit var wifiLock: WifiManager.WifiLock

    override fun onCreate() {
        super.onCreate()
        createNotificationChannel()
        val powerManager = getSystemService(Context.POWER_SERVICE) as PowerManager
        wakeLock = powerManager.newWakeLock(
            PowerManager.PARTIAL_WAKE_LOCK,
            "GamesLAN:server",
        ).apply {
            setReferenceCounted(false)
        }
        val wifiManager = applicationContext.getSystemService(
            Context.WIFI_SERVICE,
        ) as WifiManager
        wifiLock = wifiManager.createWifiLock(
            WifiManager.WIFI_MODE_FULL_HIGH_PERF,
            "GamesLAN:server",
        ).apply {
            setReferenceCounted(false)
        }
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        when (intent?.action) {
            ACTION_STOP -> {
                ServerState.busy = true
                ServerState.message = getString(R.string.server_stopping)
                worker.execute {
                    try {
                        ServerState.status = ServerBridge.stop(applicationContext)
                    } catch (error: Throwable) {
                        Log.e(TAG, "Stop failed", error)
                        ServerState.status = stoppedStatus().copy(error = error.message)
                    } finally {
                        ServerState.busy = false
                        ServerState.message = getString(R.string.server_stopped)
                        releaseLocks()
                        stopForegroundCompat()
                        stopSelf()
                    }
                }
            }

            else -> {
                startForeground(
                    NOTIFICATION_ID,
                    buildNotification(getString(R.string.notification_starting)),
                )
                ServerState.busy = true
                ServerState.message = getString(R.string.server_starting)
                worker.execute {
                    try {
                        acquireLocks()
                        val status = ServerBridge.start(applicationContext)
                        ServerState.status = status
                        if (status.running) {
                            ServerState.message = getString(R.string.server_running)
                            val manager = getSystemService(
                                Context.NOTIFICATION_SERVICE,
                            ) as NotificationManager
                            manager.notify(
                                NOTIFICATION_ID,
                                buildNotification(
                                    "${getString(R.string.notification_running)}: ${status.localUrl}",
                                ),
                            )
                        } else {
                            ServerState.message = status.error
                                ?: getString(R.string.server_stopped)
                            releaseLocks()
                            stopForegroundCompat()
                            stopSelf()
                        }
                    } catch (error: Throwable) {
                        Log.e(TAG, "Start failed", error)
                        ServerState.status = stoppedStatus().copy(error = error.message)
                        ServerState.message = "Ошибка запуска: ${error.message ?: error.javaClass.simpleName}"
                        releaseLocks()
                        stopForegroundCompat()
                        stopSelf()
                    } finally {
                        ServerState.busy = false
                    }
                }
            }
        }
        return START_NOT_STICKY
    }

    override fun onDestroy() {
        releaseLocks()
        try {
            worker.execute {
                try {
                    ServerState.status = ServerBridge.stop(applicationContext)
                } catch (error: Throwable) {
                    Log.e(TAG, "Cleanup stop failed", error)
                }
            }
        } catch (error: IllegalStateException) {
            Log.w(TAG, "Executor already stopped", error)
        }
        worker.shutdown()
        super.onDestroy()
    }

    override fun onBind(intent: Intent?): IBinder? = null

    private fun acquireLocks() {
        if (!wakeLock.isHeld) {
            wakeLock.acquire()
        }
        if (!wifiLock.isHeld) {
            wifiLock.acquire()
        }
    }

    private fun releaseLocks() {
        if (::wakeLock.isInitialized && wakeLock.isHeld) {
            wakeLock.release()
        }
        if (::wifiLock.isInitialized && wifiLock.isHeld) {
            wifiLock.release()
        }
    }

    private fun createNotificationChannel() {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.O) {
            return
        }
        val manager = getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        val channel = NotificationChannel(
            CHANNEL_ID,
            getString(R.string.notification_channel_name),
            NotificationManager.IMPORTANCE_LOW,
        ).apply {
            description = getString(R.string.notification_channel_description)
            setShowBadge(false)
        }
        manager.createNotificationChannel(channel)
    }

    private fun buildNotification(text: String): Notification {
        val openIntent = Intent(this, MainActivity::class.java)
        val pendingIntent = PendingIntent.getActivity(
            this,
            0,
            openIntent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )
        val builder = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            Notification.Builder(this, CHANNEL_ID)
        } else {
            @Suppress("DEPRECATION")
            Notification.Builder(this)
        }
        return builder
            .setSmallIcon(R.drawable.ic_notification)
            .setContentTitle(getString(R.string.app_name))
            .setContentText(text)
            .setContentIntent(pendingIntent)
            .setOngoing(true)
            .setOnlyAlertOnce(true)
            .setShowWhen(false)
            .setCategory(Notification.CATEGORY_SERVICE)
            .build()
    }

    private fun stopForegroundCompat() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.N) {
            stopForeground(STOP_FOREGROUND_REMOVE)
        } else {
            @Suppress("DEPRECATION")
            stopForeground(true)
        }
    }

    companion object {
        private const val TAG = "GameServerService"
        private const val CHANNEL_ID = "games_server"
        private const val NOTIFICATION_ID = 27413
        const val ACTION_START = "ru.talant.gameslan.action.START"
        const val ACTION_STOP = "ru.talant.gameslan.action.STOP"
    }
}
