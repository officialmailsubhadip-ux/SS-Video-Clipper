package com.ssvideoclipper.app

import android.content.ContentValues
import android.content.Context
import android.media.MediaExtractor
import android.media.MediaFormat
import android.media.MediaMetadataRetriever
import android.media.MediaMuxer
import android.net.Uri
import android.os.Build
import android.os.Environment
import android.provider.MediaStore
import com.yausername.ffmpeg.FFmpeg
import com.yausername.youtubedl_android.YoutubeDL
import com.yausername.youtubedl_android.YoutubeDLRequest
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.nio.ByteBuffer

data class RenderedClip(
    val index: Int,
    val spec: ViralClipSpec,
    val localFile: File,
    val galleryDisplayName: String
)

object ClipperPipeline {

    @Volatile
    private var ytInitialized = false

    @Volatile
    private var ytUpdatedThisSession = false

    @Synchronized
    private fun ensureYoutubeDl(context: Context, onLog: (String) -> Unit) {
        if (!ytInitialized) {
            onLog("Initializing YouTube downloader...")
            YoutubeDL.getInstance().init(context.applicationContext)
            FFmpeg.getInstance().init(context.applicationContext)
            ytInitialized = true
        }
        if (!ytUpdatedThisSession) {
            try {
                onLog("Checking for latest yt-dlp update...")
                val status = YoutubeDL.getInstance().updateYoutubeDL(
                    context.applicationContext,
                    YoutubeDL.UpdateChannel.NIGHTLY
                )
                onLog("yt-dlp update status: $status")
            } catch (e: Exception) {
                onLog("yt-dlp update skipped: ${e.message}")
            }
            ytUpdatedThisSession = true
        }
    }

    fun run(
        context: Context,
        youtubeUrl: String,
        localVideoUri: Uri?,
        numClips: Int,
        clipLength: String,
        layout: String,
        apiKey: String,
        onProgress: (Float) -> Unit,
        onLog: (String) -> Unit
    ): List<RenderedClip> {
        val workDir = File(context.cacheDir, "clipper_work").apply {
            if (exists()) deleteRecursively()
            mkdirs()
        }
        val clipsDir = File(context.filesDir, "clips").apply {
            if (exists()) deleteRecursively()
            mkdirs()
        }

        onProgress(0.05f)
        val sourceVideo = when {
            localVideoUri != null -> copyUriToFile(context, localVideoUri, workDir, onLog)
            youtubeUrl.isNotBlank() -> downloadYoutubeVideo(context, youtubeUrl.trim(), workDir, onLog)
            else -> throw IllegalArgumentException("Please enter a YouTube link or pick a video.")
        }

        onProgress(0.25f)
        val durationSec = probeDurationSeconds(sourceVideo)
        if (durationSec <= 1.0) {
            throw IllegalStateException("Could not read video duration.")
        }

        val audioFile = extractAudio(context, sourceVideo, File(workDir, "audio.mp3"), onLog)
        onProgress(0.40f)

        val (minLen, maxLen) = when (clipLength) {
            "15-30s" -> 15 to 30
            "45-60s" -> 45 to 60
            else -> 30 to 60
        }

        val gemini = GeminiAudioClient(apiKey.trim())
        val specs = gemini.analyzeAudioForClips(
            audioFile = audioFile,
            totalDurationSec = durationSec,
            numClips = numClips,
            minLenSec = minLen,
            maxLenSec = maxLen,
            onLog = onLog
        )
        onProgress(0.65f)

        val rendered = mutableListOf<RenderedClip>()
        val total = specs.size
        specs.forEachIndexed { idx, spec ->
            val clipNum = idx + 1
            onLog("Rendering 9:16 clip $clipNum/$total: ${spec.title}")
            val outMp4 = File(clipsDir, "clip_$clipNum.mp4")
            val assFile = File(workDir, "clip_$clipNum.ass")
            writeAssFile(spec, assFile)
            renderVerticalClip(context, sourceVideo, assFile, outMp4, spec.start, spec.end, layout)

            val galleryName = "SS_Clip_${System.currentTimeMillis()}_$clipNum.mp4"
            saveVideoToGallery(context, outMp4, galleryName)
            saveMetadataFiles(clipsDir, clipNum, spec)

            rendered.add(RenderedClip(clipNum, spec, outMp4, galleryName))
            onProgress(0.65f + 0.35f * (clipNum.toFloat() / total))
        }

        onLog("Done! ${rendered.size} clips saved to Movies/SS-Video-Clipper.")
        return rendered
    }

    private fun copyUriToFile(
        context: Context,
        uri: Uri,
        workDir: File,
        onLog: (String) -> Unit
    ): File {
        onLog("Loading selected video from device...")
        val dest = File(workDir, "input_video.mp4")
        context.contentResolver.openInputStream(uri)?.use { input ->
            dest.outputStream().use { output -> input.copyTo(output) }
        } ?: throw IllegalStateException("Cannot open selected video file.")
        return dest
    }

    private fun downloadYoutubeVideo(
        context: Context,
        url: String,
        workDir: File,
        onLog: (String) -> Unit
    ): File {
        ensureYoutubeDl(context, onLog)
        onLog("Downloading YouTube video (max 720p)...")
        val req = YoutubeDLRequest(url).apply {
            addOption("-f", "bestvideo[height<=720][ext=mp4]+bestaudio[ext=m4a]/best[height<=720][ext=mp4]/best")
            addOption("--merge-output-format", "mp4")
            addOption("--no-playlist")
            addOption("--no-check-certificates")
            addOption("--retries", "15")
            addOption("--fragment-retries", "15")
            addOption("-o", File(workDir, "yt_video.%(ext)s").absolutePath)
        }
        try {
            YoutubeDL.getInstance().execute(req, null) { progress, _, _ ->
                if (progress >= 0) {
                    onLog("Downloading: ${progress.toInt()}%")
                }
            }
        } catch (e: Exception) {
            onLog("Download interrupted (${e.message}), retrying with fallback client...")
            val fallbackReq = YoutubeDLRequest(url).apply {
                addOption("-f", "best[height<=720][ext=mp4]/best")
                addOption("--no-playlist")
                addOption("--no-check-certificates")
                addOption("--retries", "15")
                addOption("--fragment-retries", "15")
                addOption("--extractor-args", "youtube:player_client=android_vr,mweb,web")
                addOption("-o", File(workDir, "yt_video.%(ext)s").absolutePath)
            }
            YoutubeDL.getInstance().execute(fallbackReq, null) { progress, _, _ ->
                if (progress >= 0) {
                    onLog("Downloading: ${progress.toInt()}%")
                }
            }
        }
        return workDir.listFiles()?.firstOrNull {
            it.isFile && it.name.startsWith("yt_video") && it.length() > 0
        } ?: throw IllegalStateException("YouTube download finished but video file was not found.")
    }

    private fun probeDurationSeconds(videoFile: File): Double {
        val retriever = MediaMetadataRetriever()
        return try {
            retriever.setDataSource(videoFile.absolutePath)
            val ms = retriever.extractMetadata(MediaMetadataRetriever.METADATA_KEY_DURATION)?.toLongOrNull() ?: 0L
            ms / 1000.0
        } finally {
            retriever.release()
        }
    }

    private fun ensureFfmpegRuntimeLibs(context: Context): List<String> {
        val dirs = linkedSetOf<String>()
        val nativeDir = context.applicationInfo.nativeLibraryDir
        dirs.add(nativeDir)
        val bundledCpp = File(nativeDir, "libc++_shared.so")

        val roots = listOfNotNull(context.noBackupFilesDir, context.filesDir)
        for (root in roots) {
            val ytRoot = File(root, "youtubedl-android")
            if (ytRoot.exists()) {
                ytRoot.walkTopDown()
                    .filter { it.isFile && (it.name.endsWith(".so") || it.name.contains(".so.")) }
                    .mapNotNull { it.parentFile }
                    .distinct()
                    .forEach { libDir ->
                        dirs.add(libDir.absolutePath)
                        if (bundledCpp.exists() && libDir.absolutePath != nativeDir) {
                            val targetCpp = File(libDir, "libc++_shared.so")
                            if (!targetCpp.exists() || targetCpp.length() != bundledCpp.length()) {
                                runCatching {
                                    bundledCpp.copyTo(targetCpp, overwrite = true)
                                    targetCpp.setReadable(true, false)
                                    targetCpp.setExecutable(true, false)
                                }
                            }
                        }
                    }
            }
        }
        return dirs.toList()
    }

    private fun runFfmpeg(context: Context, args: List<String>, workDir: File): Pair<Int, String> {
        ensureYoutubeDl(context) {}
        val nativeDir = context.applicationInfo.nativeLibraryDir
        val ffmpegBin = File(nativeDir, "libffmpeg.so")
        if (!ffmpegBin.exists()) {
            throw IllegalStateException("Bundled FFmpeg binary not found at ${ffmpegBin.absolutePath}")
        }
        val cmd = listOf(ffmpegBin.absolutePath) + args
        val pb = ProcessBuilder(cmd).directory(workDir).redirectErrorStream(true)
        val env = pb.environment()
        val libPaths = ensureFfmpegRuntimeLibs(context).toMutableList()
        val existingLd = env["LD_LIBRARY_PATH"] ?: ""
        if (existingLd.isNotBlank()) libPaths.add(existingLd)
        env["LD_LIBRARY_PATH"] = libPaths.joinToString(":")

        val bundledCpp = File(nativeDir, "libc++_shared.so")
        if (bundledCpp.exists()) {
            val existingPreload = env["LD_PRELOAD"] ?: ""
            env["LD_PRELOAD"] = if (existingPreload.isNotBlank()) {
                "${bundledCpp.absolutePath}:$existingPreload"
            } else {
                bundledCpp.absolutePath
            }
        }

        val proc = pb.start()
        val output = proc.inputStream.bufferedReader().readText()
        val code = proc.waitFor()
        return code to output
    }

    private fun extractAudioNative(videoFile: File, m4aOut: File) {
        val extractor = MediaExtractor()
        var muxer: MediaMuxer? = null
        try {
            extractor.setDataSource(videoFile.absolutePath)
            var audioTrackIndex = -1
            var audioFormat: MediaFormat? = null
            for (i in 0 until extractor.trackCount) {
                val format = extractor.getTrackFormat(i)
                val mime = format.getString(MediaFormat.KEY_MIME) ?: ""
                if (mime.startsWith("audio/")) {
                    audioTrackIndex = i
                    audioFormat = format
                    break
                }
            }
            if (audioTrackIndex < 0 || audioFormat == null) {
                throw IllegalStateException("No audio track found in video.")
            }
            extractor.selectTrack(audioTrackIndex)
            muxer = MediaMuxer(m4aOut.absolutePath, MediaMuxer.OutputFormat.MUXER_OUTPUT_MPEG_4)
            val muxerTrack = muxer.addTrack(audioFormat)
            muxer.start()

            val bufferSize = if (audioFormat.containsKey(MediaFormat.KEY_MAX_INPUT_SIZE)) {
                maxOf(256 * 1024, audioFormat.getInteger(MediaFormat.KEY_MAX_INPUT_SIZE))
            } else {
                512 * 1024
            }
            val buffer = ByteBuffer.allocate(bufferSize)
            val info = android.media.MediaCodec.BufferInfo()
            while (true) {
                val sampleSize = extractor.readSampleData(buffer, 0)
                if (sampleSize < 0) break
                info.offset = 0
                info.size = sampleSize
                info.presentationTimeUs = extractor.sampleTime
                info.flags = extractor.sampleFlags
                muxer.writeSampleData(muxerTrack, buffer, info)
                extractor.advance()
            }
        } finally {
            runCatching { muxer?.stop() }
            runCatching { muxer?.release() }
            runCatching { extractor.release() }
        }
    }

    private fun extractAudio(context: Context, videoFile: File, audioOut: File, onLog: (String) -> Unit): File {
        onLog("Extracting compressed audio for Gemini...")
        val (code, out) = runFfmpeg(
            context,
            listOf(
                "-y", "-i", videoFile.absolutePath,
                "-vn", "-ac", "1", "-ar", "16000", "-b:a", "48k",
                audioOut.absolutePath
            ),
            audioOut.parentFile ?: context.cacheDir
        )
        if (code == 0 && audioOut.exists() && audioOut.length() > 0) {
            return audioOut
        }
        onLog("FFmpeg audio extraction failed, using native Android audio extractor...")
        val m4aOut = File(audioOut.parentFile ?: context.cacheDir, "audio.m4a")
        extractAudioNative(videoFile, m4aOut)
        if (!m4aOut.exists() || m4aOut.length() == 0L) {
            throw IllegalStateException("Audio extraction failed:\n${out.takeLast(500)}")
        }
        return m4aOut
    }

    private fun writeAssFile(spec: ViralClipSpec, assFile: File) {
        val sb = StringBuilder()
        sb.append(
            """
            [Script Info]
            Title: SS-Video Clipper
            ScriptType: v4.00+
            PlayResX: 1080
            PlayResY: 1920
            WrapStyle: 0
            ScaledBorderAndShadow: yes

            [V4+ Styles]
            Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
            Style: Default,sans-serif,72,&H00FFFFFF,&H0000FFFF,&H00000000,&H80000000,-1,0,0,0,100,100,0,0,1,6,3,2,60,60,280,1
            Style: Hook,sans-serif,64,&H0000FFFF,&H00FFFFFF,&H00000000,&HC0000000,-1,0,0,0,100,100,0,0,3,10,0,8,70,70,180,1

            [Events]
            Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
            """.trimIndent()
        ).append("\n")

        if (spec.hookText.isNotBlank()) {
            val hookEscaped = escapeAss(spec.hookText.uppercase())
            sb.append("Dialogue: 1,0:00:00.00,0:00:02.00,Hook,,0,0,0,,$hookEscaped\n")
        }

        for (sub in spec.subtitles) {
            sb.append(
                "Dialogue: 0,${formatAssTime(sub.start)},${formatAssTime(sub.end)},Default,,0,0,0,,${escapeAss(sub.text)}\n"
            )
        }
        assFile.writeText(sb.toString(), Charsets.UTF_8)
    }

    private fun renderVerticalClip(
        context: Context,
        sourceVideo: File,
        assFile: File,
        outputMp4: File,
        startSec: Double,
        endSec: Double,
        layout: String
    ) {
        val duration = maxOf(1.0, endSec - startSec)
        val workDir = assFile.parentFile ?: context.cacheDir

        val filterSpecs = when (layout) {
            "Split Top/Bottom" -> listOf(
                true to "[0:v]split=2[left][right];[left]crop=iw/2:ih:0:0,scale=1080:960:force_original_aspect_ratio=increase,crop=1080:960[top];[right]crop=iw/2:ih:iw/2:0,scale=1080:960:force_original_aspect_ratio=increase,crop=1080:960[bot];[top][bot]vstack=inputs=2,ass=${assFile.name}[vout]",
                true to "[0:v]split=2[left][right];[left]crop=iw/2:ih:0:0,scale=1080:960:force_original_aspect_ratio=increase,crop=1080:960[top];[right]crop=iw/2:ih:iw/2:0,scale=1080:960:force_original_aspect_ratio=increase,crop=1080:960[bot];[top][bot]vstack=inputs=2[vout]"
            )
            "Fit + Blur" -> listOf(
                true to "[0:v]split=2[bg][fg];[bg]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,boxblur=20:5[bg_blur];[fg]scale=1080:-2[fg_scaled];[bg_blur][fg_scaled]overlay=(W-w)/2:(H-h)/2,ass=${assFile.name}[vout]",
                true to "[0:v]split=2[bg][fg];[bg]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,boxblur=20:5[bg_blur];[fg]scale=1080:-2[fg_scaled];[bg_blur][fg_scaled]overlay=(W-w)/2:(H-h)/2[vout]"
            )
            else -> listOf(
                false to "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,ass=${assFile.name}",
                false to "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920"
            )
        }
        val codecs = listOf(
            listOf("-c:v", "libx264", "-preset", "veryfast", "-crf", "24"),
            listOf("-c:v", "mpeg4", "-q:v", "4")
        )

        var lastOut = ""
        for ((isComplex, filterStr) in filterSpecs) {
            for (vCodec in codecs) {
                val args = mutableListOf(
                    "-y",
                    "-ss", "%.3f".format(startSec),
                    "-i", sourceVideo.absolutePath,
                    "-t", "%.3f".format(duration)
                )
                if (isComplex) {
                    args.addAll(listOf("-filter_complex", filterStr, "-map", "[vout]", "-map", "0:a?"))
                } else {
                    args.addAll(listOf("-vf", filterStr))
                }
                args.addAll(vCodec)
                args.addAll(
                    listOf(
                        "-c:a", "aac", "-b:a", "128k",
                        "-movflags", "+faststart",
                        outputMp4.absolutePath
                    )
                )
                val (code, out) = runFfmpeg(context, args, workDir)
                if (code == 0 && outputMp4.exists() && outputMp4.length() > 1024) {
                    return
                }
                lastOut = out
            }
        }
        throw IllegalStateException("FFmpeg render failed:\n${lastOut.takeLast(600)}")
    }

    private fun saveVideoToGallery(context: Context, videoFile: File, displayName: String) {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            val values = ContentValues().apply {
                put(MediaStore.Video.Media.DISPLAY_NAME, displayName)
                put(MediaStore.Video.Media.MIME_TYPE, "video/mp4")
                put(MediaStore.Video.Media.RELATIVE_PATH, "${Environment.DIRECTORY_MOVIES}/SS-Video-Clipper")
                put(MediaStore.Video.Media.IS_PENDING, 1)
            }
            val uri = context.contentResolver.insert(MediaStore.Video.Media.EXTERNAL_CONTENT_URI, values)
                ?: return
            context.contentResolver.openOutputStream(uri)?.use { out ->
                videoFile.inputStream().use { it.copyTo(out) }
            }
            values.clear()
            values.put(MediaStore.Video.Media.IS_PENDING, 0)
            context.contentResolver.update(uri, values, null, null)
        } else {
            @Suppress("DEPRECATION")
            val moviesDir = File(
                Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_MOVIES),
                "SS-Video-Clipper"
            ).apply { mkdirs() }
            videoFile.copyTo(File(moviesDir, displayName), overwrite = true)
        }
    }

    private fun saveMetadataFiles(clipsDir: File, index: Int, spec: ViralClipSpec) {
        val txt = buildString {
            appendLine("TITLE:")
            appendLine(spec.title)
            appendLine()
            appendLine("DESCRIPTION:")
            appendLine(spec.description)
            appendLine()
            appendLine("TAGS:")
            appendLine(spec.tags.joinToString(", "))
        }
        File(clipsDir, "clip_$index.txt").writeText(txt, Charsets.UTF_8)

        val json = JSONObject().apply {
            put("clip", index)
            put("start", spec.start)
            put("end", spec.end)
            put("title", spec.title)
            put("description", spec.description)
            put("tags", JSONArray(spec.tags))
            put("hook_text", spec.hookText)
        }
        File(clipsDir, "clip_$index.json").writeText(json.toString(2), Charsets.UTF_8)
    }

    private fun formatAssTime(seconds: Double): String {
        val s = maxOf(0.0, seconds)
        val h = (s / 3600).toInt()
        val m = ((s % 3600) / 60).toInt()
        val sec = s % 60
        return "%d:%02d:%05.2f".format(h, m, sec)
    }

    private fun escapeAss(text: String): String {
        return text.replace("\\", "\\\\").replace("{", "\\{").replace("}", "\\}").replace("\n", "\\N")
    }
}
