package com.ssvideoclipper.app

import android.content.Context
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONObject
import java.util.concurrent.TimeUnit

data class AppUpdateInfo(
    val latestVersion: String,
    val downloadUrl: String,
    val releaseNotes: String,
    val isForced: Boolean,
    val daysRemaining: Int
)

object UserSystem {
    const val APP_VERSION = "1.4.1"
    const val GITHUB_REPO_URL = "https://github.com/officialmailsubhadip-ux/SS-Video-Clipper"
    const val GITHUB_RELEASES_URL = "$GITHUB_REPO_URL/releases"
    private const val GITHUB_LATEST_API =
        "https://api.github.com/repos/officialmailsubhadip-ux/SS-Video-Clipper/releases/latest"

    // Paste your deployed Google Apps Script Web App URL here (ends with /exec)
    const val REGISTRATION_ENDPOINT =
        "https://script.google.com/macros/s/AKfycbwnMV45MhPE6BFiwmnsaE0ie4OiTjTYx4qsphBeyoDEaeMb3Oq3nypfkMESg5aqjC0J/exec"

    private const val PREFS_NAME = "ss_clipper_prefs"
    private const val GRACE_PERIOD_MS = 3L * 24 * 60 * 60 * 1000

    private val client = OkHttpClient.Builder()
        .connectTimeout(10, TimeUnit.SECONDS)
        .readTimeout(10, TimeUnit.SECONDS)
        .writeTimeout(10, TimeUnit.SECONDS)
        .build()

    fun isRegistered(context: Context): Boolean {
        val prefs = context.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)
        return prefs.getBoolean("user_registered", false)
    }

    fun registerUser(
        context: Context,
        name: String,
        email: String,
        rating: Int,
        comment: String,
        starredClicked: Boolean
    ): Result<Unit> {
        val cleanName = name.trim()
        val cleanEmail = email.trim()
        if (cleanName.length < 2) {
            return Result.failure(IllegalArgumentException("Please enter your name."))
        }
        if (!Regex("^[^@\\s]+@[^@\\s]+\\.[^@\\s]+$").matches(cleanEmail)) {
            return Result.failure(IllegalArgumentException("Please enter a valid email address."))
        }

        if (REGISTRATION_ENDPOINT.isNotBlank()) {
            try {
                val json = JSONObject().apply {
                    put("name", cleanName)
                    put("email", cleanEmail)
                    put("platform", "Android APK")
                    put("version", "v$APP_VERSION")
                    put("rating", rating)
                    put("comment", comment.trim())
                    put("starred_clicked", starredClicked)
                }.toString()

                val req = Request.Builder()
                    .url(REGISTRATION_ENDPOINT.trim())
                    .post(json.toRequestBody("application/json".toMediaType()))
                    .build()
                client.newCall(req).execute().use { resp ->
                    if (!resp.isSuccessful) {
                        return Result.failure(IllegalStateException("Server error (${resp.code})"))
                    }
                }
            } catch (e: Exception) {
                return Result.failure(
                    IllegalStateException("Network error: check your internet connection.")
                )
            }
        }

        val prefs = context.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)
        prefs.edit()
            .putBoolean("user_registered", true)
            .putString("user_name", cleanName)
            .putString("user_email", cleanEmail)
            .apply()

        return Result.success(Unit)
    }

    fun checkForUpdates(context: Context): AppUpdateInfo? {
        return try {
            val req = Request.Builder()
                .url(GITHUB_LATEST_API)
                .addHeader("Accept", "application/vnd.github+json")
                .get()
                .build()

            val bodyStr = client.newCall(req).execute().use { resp ->
                if (!resp.isSuccessful) return null
                resp.body?.string().orEmpty()
            }
            val data = JSONObject(bodyStr)
            val latestTag = data.optString("tag_name", "").trim()
            if (latestTag.isEmpty() || compareVersions(latestTag, APP_VERSION) <= 0) {
                return null
            }

            var downloadUrl = data.optString("html_url", GITHUB_RELEASES_URL)
            val assets = data.optJSONArray("assets")
            if (assets != null) {
                for (i in 0 until assets.length()) {
                    val asset = assets.optJSONObject(i) ?: continue
                    val name = asset.optString("name", "")
                    if (name.endsWith(".apk", ignoreCase = true)) {
                        downloadUrl = asset.optString("browser_download_url", downloadUrl)
                        break
                    }
                }
            }

            var notes = data.optString("body", "Bug fixes and improvements.").trim()
            if (notes.length > 350) notes = notes.take(347).trimEnd() + "..."

            val prefs = context.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)
            val seenTag = prefs.getString("update_seen_tag", "")
            val now = System.currentTimeMillis()
            val firstSeen = if (seenTag == latestTag) {
                prefs.getLong("update_first_seen_ms", now)
            } else {
                prefs.edit()
                    .putString("update_seen_tag", latestTag)
                    .putLong("update_first_seen_ms", now)
                    .apply()
                now
            }

            val elapsed = maxOf(0L, now - firstSeen)
            val isForced = elapsed >= GRACE_PERIOD_MS
            val remainingMs = maxOf(0L, GRACE_PERIOD_MS - elapsed)
            val daysLeft = if (isForced) 0 else maxOf(1, ((remainingMs + 86399999L) / 86400000L).toInt())

            AppUpdateInfo(latestTag, downloadUrl, notes, isForced, daysLeft)
        } catch (_: Exception) {
            null
        }
    }

    private fun compareVersions(a: String, b: String): Int {
        val pa = Regex("\\d+").findAll(a).map { it.value.toInt() }.toList()
        val pb = Regex("\\d+").findAll(b).map { it.value.toInt() }.toList()
        val maxLen = maxOf(pa.size, pb.size)
        for (i in 0 until maxLen) {
            val va = pa.getOrElse(i) { 0 }
            val vb = pb.getOrElse(i) { 0 }
            if (va != vb) return va.compareTo(vb)
        }
        return 0
    }
}
