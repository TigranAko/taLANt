package ru.talant.gameslan

import android.content.Context
import android.os.Build
import android.util.Log
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform
import org.json.JSONObject
import java.io.File
import java.io.IOException
import java.net.Inet4Address
import java.net.NetworkInterface
import java.util.Collections

data class ServerStatus(
    val running: Boolean,
    val localUrl: String,
    val lanUrls: List<String>,
    val error: String?,
)

object ServerState {
    @Volatile
    var status: ServerStatus = stoppedStatus()

    @Volatile
    var busy: Boolean = false

    @Volatile
    var message: String = ""
}

fun stoppedStatus(): ServerStatus = ServerStatus(
    running = false,
    localUrl = "http://127.0.0.1:${ServerBridge.PORT}/",
    lanUrls = ServerBridge.localLanUrls(),
    error = null,
)

object ServerBridge {
    private const val TAG = "ServerBridge"
    const val PORT = 27413
    private const val STATIC_ASSET_ROOT = "games"
    private const val SOURCE_ASSET_ROOT = "games-src"
    private const val VERSION_MARKER = ".extracted_version"

    @Synchronized
    fun extractStaticAssets(context: Context) {
        val staticTarget = File(context.filesDir, STATIC_ASSET_ROOT)
        val sourceTarget = File(context.filesDir, SOURCE_ASSET_ROOT)
        val marker = File(context.filesDir, VERSION_MARKER)
        val version = packageVersion(context)
        if (
            staticTarget.isDirectory &&
            sourceTarget.isDirectory &&
            marker.isFile &&
            marker.readText().trim() == version
        ) {
            return
        }
        if (staticTarget.exists()) {
            staticTarget.deleteRecursively()
        }
        if (sourceTarget.exists()) {
            sourceTarget.deleteRecursively()
        }
        staticTarget.mkdirs()
        sourceTarget.mkdirs()
        copyAssetDirectory(context, STATIC_ASSET_ROOT, staticTarget)
        copyAssetDirectory(context, SOURCE_ASSET_ROOT, sourceTarget)
        marker.writeText(version, Charsets.UTF_8)
        Log.i(TAG, "Extracted runtime assets to ${context.filesDir.absolutePath}")
    }

    private fun packageVersion(context: Context): String {
        return try {
            val info = context.packageManager.getPackageInfo(context.packageName, 0)
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.P) {
                info.longVersionCode.toString()
            } else {
                @Suppress("DEPRECATION")
                info.versionCode.toString()
            }
        } catch (error: Exception) {
            "1"
        }
    }

    private fun copyAssetDirectory(context: Context, assetPath: String, target: File) {
        val children = context.assets.list(assetPath) ?: return
        target.mkdirs()
        for (name in children) {
            val childAsset = "$assetPath/$name"
            val childTarget = File(target, name)
            val nested = try {
                context.assets.list(childAsset)
            } catch (error: IOException) {
                null
            }
            if (nested != null && nested.isNotEmpty()) {
                copyAssetDirectory(context, childAsset, childTarget)
            } else {
                try {
                    copyAssetFile(context, childAsset, childTarget)
                } catch (error: IOException) {
                    Log.w(TAG, "Skipped asset $childAsset: ${error.message}")
                }
            }
        }
    }

    private fun copyAssetFile(context: Context, assetPath: String, target: File) {
        target.parentFile?.mkdirs()
        context.assets.open(assetPath).use { input ->
            target.outputStream().use { output ->
                input.copyTo(output)
            }
        }
    }

    @Synchronized
    fun start(context: Context): ServerStatus {
        val appContext = context.applicationContext
        extractStaticAssets(appContext)
        if (!Python.isStarted()) {
            Python.start(AndroidPlatform(appContext))
        }
        val dataDir = File(appContext.filesDir, "data").apply { mkdirs() }
        val staticRoot = File(appContext.filesDir, STATIC_ASSET_ROOT)
        val sourceRoot = File(appContext.filesDir, SOURCE_ASSET_ROOT)
        val bridge = Python.getInstance().getModule("android_bridge")
        val raw = bridge.callAttr(
            "start_json",
            "0.0.0.0",
            PORT,
            dataDir.absolutePath,
            staticRoot.absolutePath,
            sourceRoot.absolutePath,
        ).toString()
        return parseStatus(raw)
    }

    @Synchronized
    fun stop(context: Context): ServerStatus {
        if (!Python.isStarted()) {
            return stoppedStatus()
        }
        return try {
            val bridge = Python.getInstance().getModule("android_bridge")
            bridge.callAttr("stop")
            parseStatus(bridge.callAttr("status_json").toString())
        } catch (error: Exception) {
            Log.e(TAG, "Failed to stop server", error)
            stoppedStatus().copy(error = error.message)
        }
    }

    @Synchronized
    fun currentStatus(): ServerStatus {
        if (!Python.isStarted()) {
            return stoppedStatus()
        }
        return try {
            val bridge = Python.getInstance().getModule("android_bridge")
            parseStatus(bridge.callAttr("status_json").toString())
        } catch (error: Exception) {
            Log.e(TAG, "Failed to read server status", error)
            stoppedStatus().copy(error = error.message)
        }
    }

    fun localLanUrls(): List<String> {
        val urls = mutableListOf<String>()
        try {
            val interfaces = NetworkInterface.getNetworkInterfaces() ?: return emptyList()
            for (iface in Collections.list(interfaces)) {
                if (!iface.isUp || iface.isLoopback) {
                    continue
                }
                val addresses = try {
                    Collections.list(iface.inetAddresses)
                } catch (error: Exception) {
                    Log.w(TAG, "Failed to read addresses of ${iface.name}", error)
                    continue
                }
                for (address in addresses) {
                    if (
                        address is Inet4Address &&
                        !address.isLoopbackAddress &&
                        !address.isLinkLocalAddress
                    ) {
                        urls.add("http://${address.hostAddress}:$PORT/")
                    }
                }
            }
        } catch (error: Exception) {
            Log.w(TAG, "Failed to enumerate local network addresses", error)
        }
        return urls.distinct().sorted()
    }

    private fun parseStatus(raw: String): ServerStatus {
        val obj = JSONObject(raw)
        val urls = mutableListOf<String>()
        val array = obj.optJSONArray("lan_urls")
        if (array != null) {
            for (index in 0 until array.length()) {
                val url = array.optString(index)
                if (url.isNotEmpty()) {
                    urls.add(url)
                }
            }
        }
        urls.addAll(localLanUrls())
        val error = if (obj.isNull("error")) {
            null
        } else {
            obj.optString("error").takeIf { it.isNotEmpty() }
        }
        return ServerStatus(
            running = obj.optBoolean("running", false),
            localUrl = obj.optString(
                "local_url",
                obj.optString("url", "http://127.0.0.1:$PORT/"),
            ),
            lanUrls = urls.distinct().sorted(),
            error = error,
        )
    }
}
