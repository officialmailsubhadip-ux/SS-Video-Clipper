package com.ssvideoclipper.app

import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.asRequestBody
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.util.concurrent.TimeUnit

data class SubtitleChunk(
    val start: Double,
    val end: Double,
    val text: String
)

data class ViralClipSpec(
    val start: Double,
    val end: Double,
    val title: String,
    val description: String,
    val tags: List<String>,
    val hookText: String,
    val subtitles: List<SubtitleChunk>
)

class GeminiAudioClient(private val apiKey: String) {

    private val client = OkHttpClient.Builder()
        .connectTimeout(30, TimeUnit.SECONDS)
        .writeTimeout(120, TimeUnit.SECONDS)
        .readTimeout(120, TimeUnit.SECONDS)
        .build()

    fun analyzeAudioForClips(
        audioFile: File,
        totalDurationSec: Double,
        numClips: Int,
        minLenSec: Int,
        maxLenSec: Int,
        onLog: (String) -> Unit
    ): List<ViralClipSpec> {
        if (apiKey.isBlank()) {
            throw IllegalStateException("Gemini API key is missing. Open Settings and paste your free key.")
        }

        val (fileName, fileUri) = uploadAudioFile(audioFile, onLog)
        try {
            waitUntilActive(fileName, onLog)
            return requestClipsFromGemini(
                fileUri = fileUri,
                totalDurationSec = totalDurationSec,
                numClips = numClips,
                minLenSec = minLenSec,
                maxLenSec = maxLenSec,
                onLog = onLog
            )
        } finally {
            deleteUploadedFile(fileName)
        }
    }

    private fun uploadAudioFile(audioFile: File, onLog: (String) -> Unit): Pair<String, String> {
        onLog("Uploading audio to Gemini Files API...")
        val mimeType = when (audioFile.extension.lowercase()) {
            "m4a", "mp4" -> "audio/mp4"
            "aac" -> "audio/aac"
            "wav" -> "audio/wav"
            else -> "audio/mpeg"
        }
        val size = audioFile.length()

        val metaJson = JSONObject().apply {
            put("file", JSONObject().apply {
                put("display_name", audioFile.name)
            })
        }.toString()

        val startReq = Request.Builder()
            .url("https://generativelanguage.googleapis.com/upload/v1beta/files?key=$apiKey")
            .addHeader("X-Goog-Upload-Protocol", "resumable")
            .addHeader("X-Goog-Upload-Command", "start")
            .addHeader("X-Goog-Upload-Header-Content-Length", size.toString())
            .addHeader("X-Goog-Upload-Header-Content-Type", mimeType)
            .post(metaJson.toRequestBody("application/json".toMediaType()))
            .build()

        val uploadUrl = client.newCall(startReq).execute().use { resp ->
            if (!resp.isSuccessful) {
                throw IllegalStateException("Gemini upload init failed (${resp.code}): ${resp.body?.string()}")
            }
            resp.header("X-Goog-Upload-URL")
                ?: throw IllegalStateException("Gemini did not return an upload URL.")
        }

        val uploadReq = Request.Builder()
            .url(uploadUrl)
            .addHeader("Content-Length", size.toString())
            .addHeader("X-Goog-Upload-Offset", "0")
            .addHeader("X-Goog-Upload-Command", "upload, finalize")
            .post(audioFile.asRequestBody(mimeType.toMediaType()))
            .build()

        val jsonResp = client.newCall(uploadReq).execute().use { resp ->
            val bodyStr = resp.body?.string().orEmpty()
            if (!resp.isSuccessful) {
                throw IllegalStateException("Gemini audio upload failed (${resp.code}): $bodyStr")
            }
            JSONObject(bodyStr)
        }

        val fileObj = jsonResp.getJSONObject("file")
        return fileObj.getString("name") to fileObj.getString("uri")
    }

    private fun waitUntilActive(fileName: String, onLog: (String) -> Unit) {
        onLog("Processing audio on Gemini...")
        repeat(30) {
            val req = Request.Builder()
                .url("https://generativelanguage.googleapis.com/v1beta/$fileName?key=$apiKey")
                .get()
                .build()
            val state = client.newCall(req).execute().use { resp ->
                val body = resp.body?.string().orEmpty()
                if (!resp.isSuccessful) {
                    throw IllegalStateException("Failed checking file state: $body")
                }
                JSONObject(body).optString("state", "PROCESSING")
            }
            if (state == "ACTIVE") return
            if (state == "FAILED") {
                throw IllegalStateException("Gemini audio processing failed.")
            }
            Thread.sleep(2000)
        }
        throw IllegalStateException("Timed out waiting for Gemini audio processing.")
    }

    private fun requestClipsFromGemini(
        fileUri: String,
        totalDurationSec: Double,
        numClips: Int,
        minLenSec: Int,
        maxLenSec: Int,
        onLog: (String) -> Unit
    ): List<ViralClipSpec> {
        val effMin = minOf(minLenSec, maxOf(5, (totalDurationSec * 0.5).toInt()))
        val effMax = minOf(maxLenSec, maxOf(effMin + 2, totalDurationSec.toInt()))
        val targetCount = if (totalDurationSec >= effMin * 2) numClips else minOf(numClips, 2)

        val prompt = """
            You are an expert YouTube Shorts algorithm & growth strategist.
            Listen carefully to the attached audio (total duration: ${"%.1f".format(totalDurationSec)} seconds).
            Detect the spoken language (e.g., Bangla, Hindi, English) and pick the $targetCount highest-retention viral Shorts moments.

            Algorithm & Selection Rules:
            1. HOOK & VIEWED-VS-SWIPED: Start each clip at an immediate bold claim, surprising stat, contrarian opinion, or emotional peak (NEVER start with greetings or filler). Duration MUST be between $effMin and $effMax seconds (within 0 to ${"%.1f".format(totalDurationSec)}).
            2. COMPLETION & REWATCH: End each clip right after a strong payoff/punchline so viewers watch 100%+.
            3. LANGUAGE: Write ALL metadata (title, description, tags, hook_text) AND subtitles in the EXACT spoken language of the audio.
            4. For each clip return:
               - start: number (seconds)
               - end: number (seconds)
               - title: max 65 chars, front-load the main searchable keyword in the first 35 chars (before mobile truncation), spark curiosity, include 1 relevant emoji, NO false clickbait
               - description: Line 1: keyword-rich 1-sentence summary for YouTube Search indexing; Line 2: an engaging question to drive comments; Line 3: short Like/Subscribe CTA + 4 hashtags (#Shorts + 1 broad + 2 niche)
               - tags: array of 12-15 mixed SEO keywords (long-tail search phrases + broad niche + topic/entity keywords)
               - hook_text: 5-8 punchy curiosity-gap words to display in the first 2 seconds
               - subtitles: array of {start, end, text} chunks (3-4 words each, timestamps in seconds RELATIVE to clip start 0.0)

            Return ONLY a JSON array of objects.
        """.trimIndent()

        val payload = JSONObject().apply {
            put("contents", JSONArray().apply {
                put(JSONObject().apply {
                    put("parts", JSONArray().apply {
                        put(JSONObject().apply {
                            put("file_data", JSONObject().apply {
                                put("mime_type", "audio/mpeg")
                                put("file_uri", fileUri)
                            })
                        })
                        put(JSONObject().apply {
                            put("text", prompt)
                        })
                    })
                })
            })
            put("generationConfig", JSONObject().apply {
                put("responseMimeType", "application/json")
                put("temperature", 0.7)
            })
        }.toString()

        var lastError: String? = null
        val candidates = mutableListOf("gemini-3.8-flash", "gemini-2.5-flash")
        for (model in candidates) {
            val res = tryGenerateWithModel(model, payload, totalDurationSec, numClips, onLog)
            if (res.first != null) return res.first!!
            lastError = res.second
        }

        // Dynamic fallback from available models list
        for (model in fetchAvailableFlashModels()) {
            if (model !in candidates) {
                val res = tryGenerateWithModel(model, payload, totalDurationSec, numClips, onLog)
                if (res.first != null) return res.first!!
                lastError = res.second
            }
        }
        throw IllegalStateException("Gemini API error: $lastError")
    }

    private fun tryGenerateWithModel(
        model: String,
        payload: String,
        totalDurationSec: Double,
        numClips: Int,
        onLog: (String) -> Unit
    ): Pair<List<ViralClipSpec>?, String?> {
        onLog("Asking $model to pick clips...")
        val req = Request.Builder()
            .url("https://generativelanguage.googleapis.com/v1beta/models/$model:generateContent?key=$apiKey")
            .post(payload.toRequestBody("application/json".toMediaType()))
            .build()

        client.newCall(req).execute().use { resp ->
            val body = resp.body?.string().orEmpty()
            if (!resp.isSuccessful) {
                return null to "($model HTTP ${resp.code}): $body"
            }
            val root = JSONObject(body)
            val text = root
                .getJSONArray("candidates")
                .getJSONObject(0)
                .getJSONObject("content")
                .getJSONArray("parts")
                .getJSONObject(0)
                .getString("text")
                .trim()
                .removePrefix("```json")
                .removePrefix("```")
                .removeSuffix("```")
                .trim()

            val arr = JSONArray(text)
            return parseClips(arr, totalDurationSec, numClips) to null
        }
    }

    private fun fetchAvailableFlashModels(): List<String> {
        return try {
            val req = Request.Builder()
                .url("https://generativelanguage.googleapis.com/v1beta/models?key=$apiKey")
                .get()
                .build()
            client.newCall(req).execute().use { resp ->
                if (!resp.isSuccessful) return emptyList()
                val arr = JSONObject(resp.body?.string().orEmpty()).optJSONArray("models") ?: return emptyList()
                val names = mutableListOf<String>()
                for (i in 0 until arr.length()) {
                    val m = arr.optJSONObject(i) ?: continue
                    val name = m.optString("name").removePrefix("models/")
                    val methods = m.optJSONArray("supportedGenerationMethods")?.toString().orEmpty()
                    if (name.contains("flash", ignoreCase = true) && methods.contains("generateContent")) {
                        names.add(name)
                    }
                }
                names.reversed()
            }
        } catch (_: Exception) {
            emptyList()
        }
    }

    private fun parseClips(
        arr: JSONArray,
        totalDurationSec: Double,
        limit: Int
    ): List<ViralClipSpec> {
        val result = mutableListOf<ViralClipSpec>()
        val count = minOf(arr.length(), limit)
        for (i in 0 until count) {
            val obj = arr.getJSONObject(i)
            val start = obj.optDouble("start", 0.0).coerceIn(0.0, maxOf(0.0, totalDurationSec - 2.0))
            var end = obj.optDouble("end", totalDurationSec).coerceIn(start + 2.0, totalDurationSec)
            if (end <= start + 1.0) end = totalDurationSec

            var title = obj.optString("title", "Viral Moment 🔥").trim()
            if (title.length > 70) title = title.take(67).trimEnd() + "..."

            var desc = obj.optString("description", "").trim()
            if (!desc.contains("#Shorts", ignoreCase = true)) {
                desc = "$desc\n\n#Shorts #Viral".trim()
            }

            val tagsArr = obj.optJSONArray("tags") ?: JSONArray()
            val tags = mutableListOf<String>()
            for (t in 0 until minOf(tagsArr.length(), 15)) {
                val tag = tagsArr.optString(t).trim()
                if (tag.isNotEmpty()) tags.add(tag)
            }

            val hook = obj.optString("hook_text", title).trim()
            val subsArr = obj.optJSONArray("subtitles") ?: JSONArray()
            val subs = mutableListOf<SubtitleChunk>()
            val clipDur = end - start
            for (s in 0 until subsArr.length()) {
                val subObj = subsArr.optJSONObject(s) ?: continue
                val subStart = subObj.optDouble("start", 0.0).coerceIn(0.0, clipDur)
                val subEnd = subObj.optDouble("end", subStart + 1.5).coerceIn(subStart + 0.2, clipDur)
                val subText = subObj.optString("text", "").trim()
                if (subText.isNotEmpty()) {
                    subs.add(SubtitleChunk(subStart, subEnd, subText))
                }
            }

            result.add(ViralClipSpec(start, end, title, desc, tags, hook, subs))
        }

        if (result.isEmpty()) {
            throw IllegalStateException("Gemini did not return any valid clips.")
        }
        return result
    }

    private fun deleteUploadedFile(fileName: String) {
        try {
            val req = Request.Builder()
                .url("https://generativelanguage.googleapis.com/v1beta/$fileName?key=$apiKey")
                .delete()
                .build()
            client.newCall(req).execute().close()
        } catch (_: Exception) {
        }
    }
}
