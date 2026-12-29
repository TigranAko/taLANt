package ru.talant.gameslan

import android.Manifest
import android.app.Activity
import android.app.Dialog
import android.content.Intent
import android.content.pm.PackageManager
import android.content.res.Configuration
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.util.Log
import android.view.Gravity
import android.view.ViewGroup
import android.webkit.WebChromeClient
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.Button
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.TextView
import android.widget.Toast

class MainActivity : Activity() {
    private lateinit var webView: WebView
    private lateinit var statusView: TextView
    private lateinit var urlView: TextView
    private lateinit var startButton: Button
    private lateinit var stopButton: Button
    private lateinit var qrButton: Button
    private var loadedUrl: String? = null
    private var qrDialog: Dialog? = null

    private val handler = Handler(Looper.getMainLooper())
    private val refreshTask = object : Runnable {
        override fun run() {
            renderState()
            handler.postDelayed(this, 500L)
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_main)

        webView = findViewById(R.id.web_view)
        statusView = findViewById(R.id.status_view)
        urlView = findViewById(R.id.url_view)
        startButton = findViewById(R.id.start_button)
        stopButton = findViewById(R.id.stop_button)
        qrButton = findViewById(R.id.qr_button)

        val settings = webView.settings
        settings.javaScriptEnabled = true
        settings.domStorageEnabled = true
        settings.allowFileAccess = false
        settings.allowContentAccess = false
        settings.mixedContentMode = WebSettings.MIXED_CONTENT_NEVER_ALLOW
        webView.webViewClient = WebViewClient()
        webView.webChromeClient = WebChromeClient()

        startButton.setOnClickListener {
            requestNotificationThenStart()
        }
        stopButton.setOnClickListener {
            stopServer()
        }
        qrButton.setOnClickListener {
            showQrDialog()
        }

        Thread {
            try {
                ServerBridge.extractStaticAssets(applicationContext)
            } catch (error: Throwable) {
                Log.e(TAG, "Asset extraction failed", error)
            }
        }.start()
        renderState()
    }

    override fun onResume() {
        super.onResume()
        handler.removeCallbacks(refreshTask)
        handler.post(refreshTask)
    }

    override fun onPause() {
        handler.removeCallbacks(refreshTask)
        super.onPause()
    }

    override fun onDestroy() {
        handler.removeCallbacks(refreshTask)
        qrDialog?.dismiss()
        qrDialog = null
        webView.destroy()
        super.onDestroy()
    }

    override fun onConfigurationChanged(newConfig: Configuration) {
        super.onConfigurationChanged(newConfig)
        if (qrDialog?.isShowing == true) {
            val previous = qrDialog
            qrDialog = null
            previous?.dismiss()
            showQrDialog()
        }
    }

    @Deprecated("Deprecated in Java")
    override fun onBackPressed() {
        if (webView.canGoBack()) {
            webView.goBack()
        } else {
            @Suppress("DEPRECATION")
            super.onBackPressed()
        }
    }

    private fun requestNotificationThenStart() {
        if (
            Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU &&
            checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) !=
            PackageManager.PERMISSION_GRANTED
        ) {
            requestPermissions(
                arrayOf(Manifest.permission.POST_NOTIFICATIONS),
                REQUEST_NOTIFICATIONS,
            )
            return
        }
        startServer()
    }

    override fun onRequestPermissionsResult(
        requestCode: Int,
        permissions: Array<out String>,
        grantResults: IntArray,
    ) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        if (requestCode == REQUEST_NOTIFICATIONS) {
            startServer()
        }
    }

    private fun startServer() {
        val intent = Intent(this, GameServerService::class.java).setAction(
            GameServerService.ACTION_START,
        )
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            startForegroundService(intent)
        } else {
            startService(intent)
        }
    }

    private fun stopServer() {
        if (!ServerState.status.running && !ServerState.busy) {
            return
        }
        val intent = Intent(this, GameServerService::class.java).setAction(
            GameServerService.ACTION_STOP,
        )
        startService(intent)
    }

    private fun renderState() {
        val status = ServerState.status
        val errorText = status.error
        statusView.text = when {
            ServerState.busy && ServerState.message.isNotEmpty() -> ServerState.message
            status.running -> ServerState.message.ifEmpty {
                getString(R.string.server_running)
            }
            errorText != null -> "Ошибка: $errorText"
            else -> ServerState.message.ifEmpty {
                getString(R.string.server_stopped)
            }
        }
        urlView.text = buildString {
            append("Локально: ")
            append(status.localUrl)
            append('\n')
            if (status.lanUrls.isEmpty()) {
                append("В локальной сети: адрес пока не определён")
            } else {
                append("В локальной сети:\n")
                append(status.lanUrls.joinToString("\n"))
            }
        }
        startButton.isEnabled = !ServerState.busy && !status.running
        stopButton.isEnabled = !ServerState.busy && status.running
        qrButton.isEnabled = status.running && status.lanUrls.isNotEmpty()
        if (!status.running) {
            loadedUrl = null
        } else if (loadedUrl != status.localUrl) {
            loadedUrl = status.localUrl
            webView.loadUrl(status.localUrl)
        }
    }

    private fun showQrDialog() {
        val status = ServerState.status
        val url = status.lanUrls.firstOrNull()
        if (!status.running || url == null) {
            Toast.makeText(this, R.string.qr_unavailable, Toast.LENGTH_SHORT).show()
            return
        }
        val previous = qrDialog
        qrDialog = null
        previous?.dismiss()

        val dialog = Dialog(this)
        dialog.setContentView(R.layout.dialog_qr)
        val metrics = resources.displayMetrics
        val dialogWidth = minOf((metrics.widthPixels * 0.92f).toInt(), dp(480))
        val qrSize = maxOf(
            dp(96),
            minOf(
                (dialogWidth * 0.86f).toInt(),
                (metrics.heightPixels * 0.45f).toInt(),
            ),
        )
        val qrImage = dialog.findViewById<ImageView>(R.id.qr_image)
        val qrBitmap = QrCodeGenerator.renderBitmap(url, qrSize)
        qrImage.setImageBitmap(qrBitmap)
        qrImage.contentDescription = getString(R.string.qr_code_description)
        qrImage.layoutParams = LinearLayout.LayoutParams(
            qrBitmap.width,
            qrBitmap.height,
        ).apply {
            gravity = Gravity.CENTER_HORIZONTAL
        }
        val dialogUrlView = dialog.findViewById<TextView>(R.id.qr_url)
        dialogUrlView.text = getString(R.string.qr_url_label, url)
        dialog.findViewById<Button>(R.id.qr_close_button).setOnClickListener {
            dialog.dismiss()
        }
        dialog.setOnDismissListener {
            if (qrDialog === dialog) {
                qrDialog = null
            }
        }
        qrDialog = dialog
        dialog.show()
        dialog.window?.apply {
            setBackgroundDrawableResource(android.R.color.transparent)
            setLayout(dialogWidth, ViewGroup.LayoutParams.WRAP_CONTENT)
            setGravity(Gravity.CENTER)
        }
    }

    private fun dp(value: Int): Int =
        (value * resources.displayMetrics.density).toInt()

    companion object {
        private const val TAG = "MainActivity"
        private const val REQUEST_NOTIFICATIONS = 41
    }
}
