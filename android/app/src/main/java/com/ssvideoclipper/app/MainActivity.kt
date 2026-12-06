package com.ssvideoclipper.app

import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Bundle
import android.widget.Toast
import androidx.activity.ComponentActivity
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.text.input.VisualTransformation
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.core.content.FileProvider
import com.ssvideoclipper.app.ui.theme.SSVideoClipperTheme
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        setContent {
            SSVideoClipperTheme {
                ClipperScreen()
            }
        }
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun ClipperScreen() {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val prefs = remember { context.getSharedPreferences("ss_clipper_prefs", Context.MODE_PRIVATE) }

    var apiKey by remember { mutableStateOf(prefs.getString("gemini_api_key", "") ?: "") }
    var showSettings by remember { mutableStateOf(false) }

    var isRegistered by remember { mutableStateOf(UserSystem.isRegistered(context)) }
    var showRewardSuccess by remember { mutableStateOf(false) }
    var updateInfo by remember { mutableStateOf<AppUpdateInfo?>(null) }

    LaunchedEffect(Unit) {
        val info = withContext(Dispatchers.IO) { UserSystem.checkForUpdates(context) }
        if (info != null) updateInfo = info
    }

    var youtubeUrl by remember { mutableStateOf("") }
    var selectedVideoUri by remember { mutableStateOf<Uri?>(null) }
    var numClips by remember { mutableIntStateOf(3) }
    var clipLength by remember { mutableStateOf("30-60s") }
    var layout by remember { mutableStateOf("Fit + Blur") }

    var isRunning by remember { mutableStateOf(false) }
    var progress by remember { mutableFloatStateOf(0f) }
    var logs by remember { mutableStateOf(listOf("Ready to create viral Shorts.")) }
    var errorMessage by remember { mutableStateOf<String?>(null) }
    var results by remember { mutableStateOf<List<RenderedClip>>(emptyList()) }

    val videoPicker = rememberLauncherForActivityResult(
        contract = ActivityResultContracts.GetContent()
    ) { uri ->
        if (uri != null) {
            selectedVideoUri = uri
            youtubeUrl = ""
        }
    }

    Scaffold(
        containerColor = MaterialTheme.colorScheme.background,
        topBar = {
            TopAppBar(
                colors = TopAppBarDefaults.topAppBarColors(
                    containerColor = MaterialTheme.colorScheme.background
                ),
                title = {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Box(
                            modifier = Modifier
                                .size(38.dp)
                                .clip(RoundedCornerShape(11.dp))
                                .background(
                                    Brush.linearGradient(
                                        listOf(Color(0xFF6366F1), Color(0xFFEC4899))
                                    )
                                ),
                            contentAlignment = Alignment.Center
                        ) {
                            Icon(
                                Icons.Rounded.AutoAwesome,
                                contentDescription = null,
                                tint = Color.White,
                                modifier = Modifier.size(22.dp)
                            )
                        }
                        Spacer(Modifier.width(12.dp))
                        Column {
                            Text(
                                "SS-Video Clipper",
                                fontWeight = FontWeight.Bold,
                                fontSize = 19.sp
                            )
                            Text(
                                "AI Shorts Generator",
                                fontSize = 12.sp,
                                color = MaterialTheme.colorScheme.onSurfaceVariant
                            )
                        }
                    }
                },
                actions = {
                    IconButton(onClick = { showSettings = true }) {
                        Icon(
                            Icons.Rounded.Settings,
                            contentDescription = "Settings",
                            tint = if (apiKey.isBlank()) Color(0xFFFACC15) else MaterialTheme.colorScheme.onSurface
                        )
                    }
                }
            )
        }
    ) { innerPadding ->
        LazyColumn(
            modifier = Modifier
                .fillMaxSize()
                .padding(innerPadding)
                .padding(horizontal = 16.dp),
            verticalArrangement = Arrangement.spacedBy(14.dp),
            contentPadding = PaddingValues(bottom = 32.dp)
        ) {
            // Source Input Card
            item {
                Card(
                    colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface),
                    border = BorderStroke(1.dp, MaterialTheme.colorScheme.outline.copy(alpha = 0.5f)),
                    shape = RoundedCornerShape(18.dp)
                ) {
                    Column(Modifier.padding(16.dp)) {
                        Text(
                            "Video Source",
                            fontWeight = FontWeight.SemiBold,
                            fontSize = 15.sp
                        )
                        Spacer(Modifier.height(10.dp))
                        OutlinedTextField(
                            value = youtubeUrl,
                            onValueChange = {
                                youtubeUrl = it
                                if (it.isNotBlank()) selectedVideoUri = null
                            },
                            modifier = Modifier.fillMaxWidth(),
                            placeholder = { Text("Paste YouTube link...") },
                            singleLine = true,
                            shape = RoundedCornerShape(14.dp),
                            leadingIcon = {
                                Icon(Icons.Rounded.Link, contentDescription = null)
                            },
                            trailingIcon = {
                                if (youtubeUrl.isNotBlank()) {
                                    IconButton(onClick = { youtubeUrl = "" }) {
                                        Icon(Icons.Rounded.Close, contentDescription = "Clear")
                                    }
                                }
                            }
                        )
                        Spacer(Modifier.height(10.dp))
                        Row(
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(10.dp)
                        ) {
                            FilledTonalButton(
                                onClick = { videoPicker.launch("video/*") },
                                shape = RoundedCornerShape(12.dp),
                                modifier = Modifier.weight(1f)
                            ) {
                                Icon(Icons.Rounded.VideoLibrary, contentDescription = null, modifier = Modifier.size(18.dp))
                                Spacer(Modifier.width(8.dp))
                                Text(
                                    if (selectedVideoUri != null) "Video Selected ✓" else "Pick from Gallery",
                                    maxLines = 1,
                                    overflow = TextOverflow.Ellipsis
                                )
                            }
                        }
                    }
                }
            }

            // Options Card
            item {
                Card(
                    colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface),
                    border = BorderStroke(1.dp, MaterialTheme.colorScheme.outline.copy(alpha = 0.5f)),
                    shape = RoundedCornerShape(18.dp)
                ) {
                    Column(Modifier.padding(16.dp)) {
                        Text(
                            "Number of Clips",
                            fontSize = 13.sp,
                            color = MaterialTheme.colorScheme.onSurfaceVariant
                        )
                        Spacer(Modifier.height(8.dp))
                        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                            listOf(1, 2, 3, 4, 5).forEach { count ->
                                FilterChip(
                                    selected = numClips == count,
                                    onClick = { numClips = count },
                                    label = { Text("$count") }
                                )
                            }
                        }
                        Spacer(Modifier.height(12.dp))
                        Text(
                            "Clip Length",
                            fontSize = 13.sp,
                            color = MaterialTheme.colorScheme.onSurfaceVariant
                        )
                        Spacer(Modifier.height(8.dp))
                        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                            listOf("15-30s", "30-60s", "45-60s").forEach { len ->
                                FilterChip(
                                    selected = clipLength == len,
                                    onClick = { clipLength = len },
                                    label = { Text(len) }
                                )
                            }
                        }
                        Spacer(Modifier.height(12.dp))
                        Text(
                            "Layout",
                            fontSize = 13.sp,
                            color = MaterialTheme.colorScheme.onSurfaceVariant
                        )
                        Spacer(Modifier.height(8.dp))
                        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                            listOf("Fit + Blur", "Split Top/Bottom", "Center Crop").forEach { mode ->
                                FilterChip(
                                    selected = layout == mode,
                                    onClick = { layout = mode },
                                    label = { Text(mode, fontSize = 12.sp) }
                                )
                            }
                        }
                    }
                }
            }

            // Action Button & Progress
            item {
                val canStart = !isRunning && (youtubeUrl.isNotBlank() || selectedVideoUri != null)
                Box(
                    modifier = Modifier
                        .fillMaxWidth()
                        .height(54.dp)
                        .clip(RoundedCornerShape(16.dp))
                        .background(
                            if (canStart) {
                                Brush.horizontalGradient(listOf(Color(0xFF6366F1), Color(0xFFEC4899)))
                            } else {
                                Brush.horizontalGradient(listOf(Color(0xFF334155), Color(0xFF334155)))
                            }
                        )
                        .clickable(enabled = canStart) {
                            if (apiKey.isBlank()) {
                                showSettings = true
                                Toast.makeText(context, "Add your free Gemini API key first", Toast.LENGTH_SHORT).show()
                                return@clickable
                            }
                            isRunning = true
                            progress = 0.02f
                            errorMessage = null
                            results = emptyList()
                            logs = listOf("Starting pipeline...")

                            scope.launch {
                                try {
                                    val clips = withContext(Dispatchers.IO) {
                                        ClipperPipeline.run(
                                            context = context,
                                            youtubeUrl = youtubeUrl,
                                            localVideoUri = selectedVideoUri,
                                            numClips = numClips,
                                            clipLength = clipLength,
                                            layout = layout,
                                            apiKey = apiKey,
                                            onProgress = { p ->
                                                scope.launch(Dispatchers.Main) { progress = p }
                                            },
                                            onLog = { msg ->
                                                scope.launch(Dispatchers.Main) {
                                                    logs = (logs + msg).takeLast(40)
                                                }
                                            }
                                        )
                                    }
                                    results = clips
                                } catch (e: Exception) {
                                    errorMessage = e.message ?: "Unknown error"
                                    logs = logs + "ERROR: ${e.message}"
                                } finally {
                                    isRunning = false
                                }
                            }
                        },
                    contentAlignment = Alignment.Center
                ) {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        if (isRunning) {
                            CircularProgressIndicator(
                                modifier = Modifier.size(20.dp),
                                color = Color.White,
                                strokeWidth = 2.5.dp
                            )
                            Spacer(Modifier.width(10.dp))
                            Text(
                                "Processing (${(progress * 100).toInt()}%)",
                                color = Color.White,
                                fontWeight = FontWeight.Bold,
                                fontSize = 16.sp
                            )
                        } else {
                            Icon(Icons.Rounded.MovieCreation, contentDescription = null, tint = Color.White)
                            Spacer(Modifier.width(8.dp))
                            Text(
                                "Create Viral Shorts",
                                color = Color.White,
                                fontWeight = FontWeight.Bold,
                                fontSize = 16.sp
                            )
                        }
                    }
                }

                AnimatedVisibility(visible = isRunning || progress > 0f) {
                    LinearProgressIndicator(
                        progress = { progress },
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(top = 10.dp)
                            .height(6.dp)
                            .clip(CircleShape)
                    )
                }

                if (errorMessage != null) {
                    Card(
                        colors = CardDefaults.cardColors(containerColor = Color(0xFF450A0A)),
                        shape = RoundedCornerShape(12.dp),
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(top = 10.dp)
                    ) {
                        Text(
                            errorMessage ?: "",
                            color = Color(0xFFFCA5A5),
                            fontSize = 13.sp,
                            modifier = Modifier.padding(12.dp)
                        )
                    }
                }
            }

            // Live Log Card
            item {
                Card(
                    colors = CardDefaults.cardColors(containerColor = Color(0xFF0B1120)),
                    border = BorderStroke(1.dp, MaterialTheme.colorScheme.outline.copy(alpha = 0.4f)),
                    shape = RoundedCornerShape(14.dp)
                ) {
                    Column(Modifier.padding(12.dp)) {
                        Text(
                            "Live Status",
                            fontSize = 12.sp,
                            fontWeight = FontWeight.SemiBold,
                            color = MaterialTheme.colorScheme.onSurfaceVariant
                        )
                        Spacer(Modifier.height(6.dp))
                        Text(
                            logs.takeLast(6).joinToString("\n"),
                            fontFamily = FontFamily.Monospace,
                            fontSize = 11.sp,
                            lineHeight = 16.sp,
                            color = Color(0xFFCBD5E1)
                        )
                    }
                }
            }

            // Generated Clips
            if (results.isNotEmpty()) {
                item {
                    Text(
                        "Generated Clips (${results.size})",
                        fontWeight = FontWeight.Bold,
                        fontSize = 17.sp,
                        modifier = Modifier.padding(top = 4.dp)
                    )
                }
            }

            items(results) { clip ->
                ClipResultCard(clip = clip, context = context)
            }
        }
    }

    if (showSettings) {
        SettingsBottomSheet(
            currentKey = apiKey,
            onDismiss = { showSettings = false },
            onSave = { newKey ->
                apiKey = newKey.trim()
                prefs.edit().putString("gemini_api_key", apiKey).apply()
                showSettings = false
                Toast.makeText(context, "Gemini API key saved", Toast.LENGTH_SHORT).show()
            }
        )
    }

    if (!isRegistered) {
        OnboardingDialog(
            onUnlocked = {
                isRegistered = true
                showRewardSuccess = true
            }
        )
    }

    if (showRewardSuccess) {
        AlertDialog(
            onDismissRequest = { showRewardSuccess = false },
            title = { Text("🎉 Reward Unlocked!") },
            text = {
                Text("Thank you for signing in and supporting SS-Video Clipper. You now have full access!")
            },
            confirmButton = {
                Button(onClick = { showRewardSuccess = false }) {
                    Text("Start Clipping")
                }
            }
        )
    }

    updateInfo?.let { info ->
        AlertDialog(
            onDismissRequest = {
                if (!info.isForced) updateInfo = null
            },
            title = {
                Text(
                    if (info.isForced) "Update Required (${info.latestVersion})"
                    else "New Update: ${info.latestVersion}"
                )
            },
            text = {
                Column {
                    Text(
                        if (info.isForced) {
                            "Your 3-day grace period has ended. Please update to continue using SS-Video Clipper."
                        } else {
                            "Current: v${UserSystem.APP_VERSION} · You can skip for ${info.daysRemaining} more day(s)."
                        },
                        fontSize = 13.sp,
                        color = MaterialTheme.colorScheme.onSurfaceVariant
                    )
                    Spacer(Modifier.height(8.dp))
                    Text(info.releaseNotes, fontSize = 12.sp)
                }
            },
            confirmButton = {
                Button(onClick = {
                    val intent = Intent(Intent.ACTION_VIEW, Uri.parse(info.downloadUrl))
                    context.startActivity(intent)
                    if (!info.isForced) updateInfo = null
                }) {
                    Text("Update Now")
                }
            },
            dismissButton = if (!info.isForced) {
                {
                    TextButton(onClick = { updateInfo = null }) {
                        Text("Later (${info.daysRemaining}d)")
                    }
                }
            } else null
        )
    }
}

@Composable
fun OnboardingDialog(onUnlocked: () -> Unit) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var name by remember { mutableStateOf("") }
    var email by remember { mutableStateOf("") }
    var rating by remember { mutableIntStateOf(5) }
    var comment by remember { mutableStateOf("") }
    var starredClicked by remember { mutableStateOf(false) }
    var submitting by remember { mutableStateOf(false) }
    var err by remember { mutableStateOf<String?>(null) }

    AlertDialog(
        onDismissRequest = {},
        title = {
            Text("Welcome! Unlock Free Access", fontWeight = FontWeight.Bold, fontSize = 18.sp)
        },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Text(
                    "Sign in once, star us on GitHub, and leave a rating to unlock your reward.",
                    fontSize = 12.sp,
                    color = MaterialTheme.colorScheme.onSurfaceVariant
                )
                OutlinedTextField(
                    value = name,
                    onValueChange = { name = it },
                    label = { Text("Your Name") },
                    singleLine = true,
                    modifier = Modifier.fillMaxWidth()
                )
                OutlinedTextField(
                    value = email,
                    onValueChange = { email = it },
                    label = { Text("Your Email") },
                    singleLine = true,
                    modifier = Modifier.fillMaxWidth()
                )
                FilledTonalButton(
                    onClick = {
                        starredClicked = true
                        context.startActivity(
                            Intent(Intent.ACTION_VIEW, Uri.parse(UserSystem.GITHUB_REPO_URL))
                        )
                    },
                    modifier = Modifier.fillMaxWidth()
                ) {
                    Icon(Icons.Rounded.Star, contentDescription = null, modifier = Modifier.size(18.dp))
                    Spacer(Modifier.width(6.dp))
                    Text(if (starredClicked) "Starred on GitHub ✓" else "Star on GitHub ⭐")
                }
                Row(
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(4.dp)
                ) {
                    Text("Rating:", fontSize = 13.sp)
                    (1..5).forEach { s ->
                        IconButton(
                            onClick = { rating = s },
                            modifier = Modifier.size(30.dp)
                        ) {
                            Icon(
                                Icons.Rounded.Star,
                                contentDescription = "$s",
                                tint = if (s <= rating) Color(0xFFFACC15) else Color(0xFF475569)
                            )
                        }
                    }
                }
                OutlinedTextField(
                    value = comment,
                    onValueChange = { comment = it },
                    label = { Text("Comment (optional)") },
                    maxLines = 2,
                    modifier = Modifier.fillMaxWidth()
                )
                if (err != null) {
                    Text(err ?: "", color = MaterialTheme.colorScheme.error, fontSize = 12.sp)
                }
            }
        },
        confirmButton = {
            Button(
                enabled = !submitting,
                onClick = {
                    submitting = true
                    err = null
                    scope.launch {
                        val res = withContext(Dispatchers.IO) {
                            UserSystem.registerUser(context, name, email, rating, comment, starredClicked)
                        }
                        submitting = false
                        res.onSuccess { onUnlocked() }
                            .onFailure { e -> err = e.message ?: "Registration failed" }
                    }
                }
            ) {
                Text(if (submitting) "Unlocking..." else "Claim Reward")
            }
        }
    )
}

@Composable
fun ClipResultCard(clip: RenderedClip, context: Context) {
    Card(
        colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface),
        border = BorderStroke(1.dp, MaterialTheme.colorScheme.outline.copy(alpha = 0.6f)),
        shape = RoundedCornerShape(18.dp)
    ) {
        Column(Modifier.padding(16.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Surface(
                    color = MaterialTheme.colorScheme.primary.copy(alpha = 0.2f),
                    shape = RoundedCornerShape(8.dp)
                ) {
                    Text(
                        "Clip #${clip.index}",
                        color = MaterialTheme.colorScheme.primary,
                        fontWeight = FontWeight.Bold,
                        fontSize = 12.sp,
                        modifier = Modifier.padding(horizontal = 8.dp, vertical = 4.dp)
                    )
                }
                Spacer(Modifier.width(8.dp))
                Text(
                    "${"%.1f".format(clip.spec.start)}s – ${"%.1f".format(clip.spec.end)}s · Saved to Gallery",
                    fontSize = 12.sp,
                    color = Color(0xFF4ADE80)
                )
            }

            Spacer(Modifier.height(10.dp))
            Text(
                clip.spec.title,
                fontWeight = FontWeight.Bold,
                fontSize = 16.sp
            )
            Spacer(Modifier.height(6.dp))
            Text(
                "Hook (0–2s): ${clip.spec.hookText}",
                fontSize = 13.sp,
                color = Color(0xFFFACC15),
                fontWeight = FontWeight.Medium
            )
            Spacer(Modifier.height(6.dp))
            Text(
                clip.spec.description,
                fontSize = 13.sp,
                color = MaterialTheme.colorScheme.onSurfaceVariant
            )
            Spacer(Modifier.height(8.dp))
            Text(
                "Tags: ${clip.spec.tags.joinToString(", ")}",
                fontSize = 12.sp,
                color = Color(0xFF64748B)
            )

            Spacer(Modifier.height(14.dp))
            Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                OutlinedButton(
                    onClick = {
                        val fullText = buildString {
                            appendLine(clip.spec.title)
                            appendLine()
                            appendLine(clip.spec.description)
                            appendLine()
                            appendLine(clip.spec.tags.joinToString(", "))
                        }
                        val cb = context.getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
                        cb.setPrimaryClip(ClipData.newPlainText("Clip Metadata", fullText))
                        Toast.makeText(context, "Copied title, description & tags!", Toast.LENGTH_SHORT).show()
                    },
                    shape = RoundedCornerShape(12.dp),
                    modifier = Modifier.weight(1f)
                ) {
                    Icon(Icons.Rounded.ContentCopy, contentDescription = null, modifier = Modifier.size(16.dp))
                    Spacer(Modifier.width(6.dp))
                    Text("Copy Meta")
                }

                Button(
                    onClick = {
                        val uri = FileProvider.getUriForFile(
                            context,
                            "${context.packageName}.fileprovider",
                            clip.localFile
                        )
                        val shareIntent = Intent(Intent.ACTION_SEND).apply {
                            type = "video/mp4"
                            putExtra(Intent.EXTRA_STREAM, uri)
                            addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                        }
                        context.startActivity(Intent.createChooser(shareIntent, "Share Short"))
                    },
                    shape = RoundedCornerShape(12.dp),
                    modifier = Modifier.weight(1f)
                ) {
                    Icon(Icons.Rounded.Share, contentDescription = null, modifier = Modifier.size(16.dp))
                    Spacer(Modifier.width(6.dp))
                    Text("Share MP4")
                }
            }
        }
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun SettingsBottomSheet(
    currentKey: String,
    onDismiss: () -> Unit,
    onSave: (String) -> Unit
) {
    val context = LocalContext.current
    var keyInput by remember { mutableStateOf(currentKey) }
    var showKey by remember { mutableStateOf(false) }

    ModalBottomSheet(
        onDismissRequest = onDismiss,
        containerColor = MaterialTheme.colorScheme.surface
    ) {
        Column(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 20.dp)
                .padding(bottom = 28.dp)
        ) {
            Text(
                "Gemini API Key (Free Tier)",
                fontWeight = FontWeight.Bold,
                fontSize = 18.sp
            )
            Spacer(Modifier.height(6.dp))
            Text(
                "Stored privately on your phone. Get a free key from Google AI Studio.",
                fontSize = 13.sp,
                color = MaterialTheme.colorScheme.onSurfaceVariant
            )
            Spacer(Modifier.height(14.dp))
            OutlinedTextField(
                value = keyInput,
                onValueChange = { keyInput = it },
                modifier = Modifier.fillMaxWidth(),
                label = { Text("Paste API Key (AIza...)") },
                singleLine = true,
                visualTransformation = if (showKey) VisualTransformation.None else PasswordVisualTransformation(),
                trailingIcon = {
                    IconButton(onClick = { showKey = !showKey }) {
                        Icon(
                            if (showKey) Icons.Rounded.VisibilityOff else Icons.Rounded.Visibility,
                            contentDescription = "Toggle visibility"
                        )
                    }
                },
                shape = RoundedCornerShape(14.dp)
            )
            Spacer(Modifier.height(14.dp))
            Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                OutlinedButton(
                    onClick = {
                        val intent = Intent(Intent.ACTION_VIEW, Uri.parse("https://aistudio.google.com/apikey"))
                        context.startActivity(intent)
                    },
                    modifier = Modifier.weight(1f),
                    shape = RoundedCornerShape(12.dp)
                ) {
                    Text("Get Free Key")
                }
                Button(
                    onClick = { onSave(keyInput) },
                    modifier = Modifier.weight(1f),
                    shape = RoundedCornerShape(12.dp)
                ) {
                    Text("Save Key")
                }
            }
        }
    }
}
