package com.cyberdeck.dispatch

import android.Manifest
import android.annotation.SuppressLint
import android.app.Activity
import android.app.AlertDialog
import android.app.Dialog
import android.app.NotificationManager
import android.content.ActivityNotFoundException
import android.content.Intent
import android.content.pm.PackageManager
import android.content.res.ColorStateList
import android.content.res.Configuration
import android.graphics.Color
import android.graphics.drawable.ColorDrawable
import android.view.Gravity
import android.view.WindowManager
import android.net.Uri
import android.net.http.SslCertificate
import android.net.http.SslError
import android.os.Build
import android.os.Bundle
import android.provider.Settings
import android.speech.RecognizerIntent
import android.view.HapticFeedbackConstants
import android.view.View
import android.webkit.CookieManager
import android.webkit.PermissionRequest
import android.webkit.RenderProcessGoneDetail
import android.webkit.SslErrorHandler
import android.webkit.ValueCallback
import android.webkit.WebChromeClient
import android.webkit.WebResourceError
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import android.webkit.WebSettings
import android.webkit.WebStorage
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.Button
import android.widget.EditText
import android.widget.PopupMenu
import android.widget.TextView
import android.widget.Toast
import android.window.OnBackInvokedCallback
import android.window.OnBackInvokedDispatcher
import org.json.JSONObject
import java.io.ByteArrayInputStream
import java.util.concurrent.Executors
import java.util.concurrent.RejectedExecutionException

/**
 * The PC's own pages (Dispatcher, Map, Studio) in a full-screen WebView, plus what a page cannot do on a phone:
 * a bottom bar, the microphone and voice for talking with the Dispatcher (TalkBridge), and the approval watcher.
 * Approving an administrator command by fingerprint has screens of its own (AdminActivity, AdminKeyActivity), and
 * so has the language model that runs on the phone itself (LocalAiActivity, "Offline").
 *
 * The page is loaded from whichever of the PC's routes is in use (Link): the home network, Tailscale or a website.
 * When the route changes the page is loaded again from the new address, at the same place. Only an address that
 * Link has verified in this run of the app counts as the PC's: for the page, for the bridge, for the microphone.
 */
class MainActivity : Activity() {
    private enum class Screen { PAGE, CONNECTING, OFFLINE, UNPAIRED }

    private val io = Executors.newCachedThreadPool()
    private lateinit var pairing: Pairing
    private lateinit var web: WebView
    private lateinit var talk: TalkBridge
    private lateinit var stateBox: View
    private lateinit var stateGlob: GlobView
    private lateinit var stateProgress: View
    private lateinit var stateTitle: TextView
    private lateinit var stateMessage: TextView
    private lateinit var statePrimary: Button
    private lateinit var stateSecondary: Button
    private lateinit var tabs: Map<String, View>

    private var wanted = HASH_OFFICE        // default to the Claude Code 4-agent Office dashboard
    private var route: Routes.Route? = null // the route of the PC the page was last loaded over
    private var screen = Screen.CONNECTING  // what is on show
    private var started = false             // between onStart and onStop
    private var shownOnce = false           // the first onStart is the start itself, not a return to the front
    private var pinAtLoad: String? = null   // the home-network pin when the page was last loaded
    private var pinKnown = false
    private var loads = 0                   // counts page loads; the cookie steps of an overtaken one stop
    private var pageReady = false           // the PC's page is loaded and showing
    private var connecting = false          // a reachability check is in flight
    private var loadFailed = false          // the current main-frame load ended in an error
    private var freshLoad = false           // drop older history once the next page load finishes
    private var afterBlank: String? = null  // the URL to load once the blank document is in place
    private var verifying = false           // a pairing check after a 401 is in flight
    private var pendingMic: PermissionRequest? = null
    private var pendingFile: ValueCallback<Array<Uri>>? = null   // the page's file box, waiting for the picker's answer
    private var backCallback: OnBackInvokedCallback? = null

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val stored = PairStore.load(this)
        if (stored == null) {
            // Not paired yet. Text shared to the app (the pairing link from the PC) goes on to the pairing
            // screen, which fills its field with it; it is that screen which tells the user to share the link.
            // A pairing screen that is already open (with a link in its field) is brought forward as it is;
            // a second one on top of it would be empty.
            startActivity(PairActivity.intentFor(this, intent).addFlags(Intent.FLAG_ACTIVITY_REORDER_TO_FRONT))
            finish()
            return
        }
        pairing = stored
        setContentView(R.layout.activity_main)

        web = findViewById(R.id.web)
        stateBox = findViewById(R.id.state)
        stateGlob = findViewById(R.id.state_glob)
        stateProgress = findViewById(R.id.state_progress)
        stateTitle = findViewById(R.id.state_title)
        stateMessage = findViewById(R.id.state_message)
        statePrimary = findViewById(R.id.state_primary)
        stateSecondary = findViewById(R.id.state_secondary)
        tabs = mapOf(
            HASH_OFFICE to findViewById(R.id.tab_office),
            HASH_WORLD to findViewById(R.id.tab_world),
            HASH_DISPATCH to findViewById(R.id.tab_dispatch),
            HASH_TOOLBOX to findViewById(R.id.tab_toolbox),
            HASH_AGENTS to findViewById(R.id.tab_agents),
        )
        for ((hash, tab) in tabs) tab.setOnClickListener {
            it.performHapticFeedback(HapticFeedbackConstants.KEYBOARD_TAP)
            navigate(hash)
        }

        // The keyboard takes the bar's place while the user types into the page. This runs once per opening or
        // closing (see fitSystemBars). The page must keep the focus through it, or the keyboard would close again:
        // a hidden view gives its focus away, so if the bar holds it (keyboard or switch navigation), the page
        // gets it first.
        val bar = findViewById<View>(R.id.bar)
        fitSystemBars(findViewById(R.id.root)) { keyboardOpen ->
            if (keyboardOpen && bar.hasFocus()) web.requestFocus()
            bar.visibility = if (keyboardOpen) View.GONE else View.VISIBLE
        }

        // The microphone button talks to the page, which records through the app; the phone's own speech recogniser
        // is only the fallback, so the button is there whenever the phone has a microphone.
        findViewById<View>(R.id.mic).apply {
            visibility = if (packageManager.hasSystemFeature(PackageManager.FEATURE_MICROPHONE)) View.VISIBLE else View.GONE
            setOnClickListener {
                it.performHapticFeedback(HapticFeedbackConstants.KEYBOARD_TAP)
                micPressed()
            }
        }
        namePersona()
        findViewById<View>(R.id.more).setOnClickListener { showMenu(it) }

        setUpWebView()
        setUpBack()

        wanted = savedInstanceState?.getString(STATE_HASH) ?: placeHash(intent) ?: HASH_OFFICE
        applySavedAccent()
        selectTab(wanted)
        connect()
        if (intent?.action == Intent.ACTION_ASSIST) {
            window.decorView.postDelayed({ micPressed() }, 450)
        } else {
            handleSpecialIntent(intent)
        }

        // The watcher does not survive a reboot or a force stop; opening the app brings it back if it is turned on.
        if (PairStore.watch(this)) ApprovalWatchService.start(this)
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        placeHash(intent)?.let { navigate(it) }
        handleSpecialIntent(intent)
    }

    private fun handleSpecialIntent(intent: Intent?) {
        if (intent == null) return
        when (intent.action) {
            ACTION_OPEN_DEBRIEF -> window.decorView.postDelayed({ showAgentDebrief() }, 300)
            ACTION_OPEN_OFFLINE -> openLocalAi()
            ACTION_WIDGET_VOICE -> window.decorView.postDelayed({ micPressed() }, 350)
            ACTION_WIDGET_CHAT_AGENT -> window.decorView.postDelayed({ showWidgetChatDialog(isDispatcher = false) }, 250)
            ACTION_WIDGET_CHAT_DISPATCH -> window.decorView.postDelayed({ showWidgetChatDialog(isDispatcher = true) }, 250)
            Intent.ACTION_SEND -> {
                val shared = intent.getStringExtra(Intent.EXTRA_TEXT)?.trim().orEmpty()
                if (shared.isEmpty()) return
                if (shared.contains("codemap://", ignoreCase = true) || shared.contains("/pair?t=", ignoreCase = true)) {
                    startActivity(Intent(this, PairActivity::class.java).apply {
                        action = Intent.ACTION_SEND
                        type = "text/plain"
                        putExtra(Intent.EXTRA_TEXT, shared)
                    })
                    return
                }
                showShareDialog(shared)
            }
        }
    }

    /** Quick-send dialog launched when tapping the Agent Office or Dispatcher chatbox on the home-screen widget. */
    private fun showWidgetChatDialog(isDispatcher: Boolean) {
        val box = android.widget.LinearLayout(this).apply {
            orientation = android.widget.LinearLayout.VERTICAL
            val pad = (16 * resources.displayMetrics.density).toInt()
            setPadding(pad, pad / 2, pad, 0)
        }
        val laneValues = arrayOf("auto", "research", "code", "crew", "chat")
        val laneLabels = arrayOf("⚡ Auto Lane", "🔎 Deep Research", "💻 Claude Code Build", "👥 All 4 Agents", "💬 Direct Chat")
        var laneSpinner: android.widget.Spinner? = null
        if (isDispatcher) {
            laneSpinner = android.widget.Spinner(this).apply {
                adapter = android.widget.ArrayAdapter(this@MainActivity, android.R.layout.simple_spinner_dropdown_item, laneLabels)
            }
            box.addView(laneSpinner)
        }
        // To the whole Office, or to one agent by name: that agent then answers.
        val agents = arrayOf("Atlas", "Nova", "Koda", "Vega")
        var agentSpinner: android.widget.Spinner? = null
        if (!isDispatcher) {
            agentSpinner = android.widget.Spinner(this).apply {
                adapter = android.widget.ArrayAdapter(
                    this@MainActivity, android.R.layout.simple_spinner_dropdown_item,
                    arrayOf(getString(R.string.office_chat_everyone)) + agents,
                )
            }
            box.addView(agentSpinner)
        }
        val input = EditText(this).apply {
            hint = if (isDispatcher) getString(R.string.assist_hint) else getString(R.string.assist_hint_office)
            setSingleLine(false)
            maxLines = 4
        }
        box.addView(input)
        AlertDialog.Builder(this)
            .setTitle(if (isDispatcher) "❯ Dispatch · Claude-Style Lanes" else "💬 Agent Office Chat")
            .setView(box)
            .setPositiveButton(if (isDispatcher) "Send" else "Post") { _, _ ->
                val txt = input.text?.toString()?.trim().orEmpty()
                if (txt.isEmpty()) return@setPositiveButton
                val pickedLane = laneSpinner?.selectedItemPosition?.let { laneValues.getOrNull(it) } ?: "auto"
                val pickedAgent = agentSpinner?.selectedItemPosition?.let { agents.getOrNull(it - 1) }
                val app = applicationContext
                io.execute {
                    val reply = if (isDispatcher) {
                        val payload = JSONObject().put("text", txt).put("source", "text")
                        if (pickedLane != "auto") payload.put("lane", pickedLane)
                        Link.post(app, pairing, "/api/dispatch", payload)
                    } else if (pickedAgent != null) {
                        Link.post(app, pairing, "/api/office/lounge",
                            JSONObject().put("action", "talk").put("agent", pickedAgent).put("text", txt))
                    } else {
                        Link.post(app, pairing, "/api/office/note", JSONObject().put("text", txt))
                    }
                    runOnUiThread {
                        if (isDestroyed) return@runOnUiThread
                        if (reply.code in 200..299) {
                            toast(if (isDispatcher) "Sent to Dispatch ($pickedLane)" else "Sent to ${pickedAgent ?: "Agent Office"}")
                            navigate(if (isDispatcher) HASH_DISPATCH else HASH_OFFICE)
                            DispatchOfficeWidget.refreshAll(this)
                        } else {
                            toast(getString(R.string.voice_failed_unreachable))
                        }
                    }
                }
            }
            .setNeutralButton("🎙 Voice") { _, _ -> micPressed() }
            .setNegativeButton(android.R.string.cancel, null)
            .show()
    }

    /** Native Share-to-Dispatch sheet: dispatch a task, share with Office agents, or teach Personal Context. */
    private fun showShareDialog(shared: String) {
        val input = EditText(this).apply {
            setText(shared)
            setSelection(text.length)
        }
        AlertDialog.Builder(this)
            .setTitle(R.string.share_title)
            .setView(input)
            .setPositiveButton("🚀 Dispatch") { _, _ ->
                val txt = input.text?.toString()?.trim().orEmpty()
                if (txt.isEmpty()) return@setPositiveButton
                io.execute {
                    val r = Link.post(applicationContext, pairing, "/api/dispatch", JSONObject().put("text", txt).put("source", "text"))
                    runOnUiThread {
                        Toast.makeText(this, if (r.code in 200..299) "Dispatched to Qwen 4" else getString(R.string.voice_failed_unreachable), Toast.LENGTH_SHORT).show()
                        navigate(HASH_DISPATCH)
                    }
                }
            }
            .setNeutralButton("💬 Office") { _, _ ->
                val txt = input.text?.toString()?.trim().orEmpty()
                if (txt.isEmpty()) return@setNeutralButton
                io.execute {
                    val r = Link.post(applicationContext, pairing, "/api/office/note", JSONObject().put("text", txt))
                    runOnUiThread {
                        Toast.makeText(this, if (r.code in 200..299) "Shared with Office agents" else getString(R.string.voice_failed_unreachable), Toast.LENGTH_SHORT).show()
                        navigate(HASH_OFFICE)
                    }
                }
            }
            .setNegativeButton("🧠 Save Context") { _, _ ->
                val txt = input.text?.toString()?.trim().orEmpty()
                if (txt.isEmpty()) return@setNegativeButton
                val label = txt.take(28).replace(Regex("\\s+"), " ")
                io.execute {
                    val r = Link.post(applicationContext, pairing, "/api/context/teach",
                        JSONObject().put("label", label).put("meaning", txt).put("kind", "topic"))
                    runOnUiThread {
                        Toast.makeText(this, if (r.code in 200..299) "Saved to Personal Context" else getString(R.string.voice_failed_unreachable), Toast.LENGTH_SHORT).show()
                    }
                }
            }
            .show()
    }

    override fun onSaveInstanceState(outState: Bundle) {
        super.onSaveInstanceState(outState)
        outState.putString(STATE_HASH, wanted)
    }

    override fun onStart() {
        super.onStart()
        visible = true
        ApprovalWatchService.clearAnswers(this)
        if (::web.isInitialized) web.onResume()
        if (::talk.isInitialized) talk.onShown()
        if (::web.isInitialized) {
            started = true
            Link.attach(this, routeListener)
            // Back at the front: the phone may have moved to another network meanwhile, so look for the route again.
            if (shownOnce) lookAgain()
            shownOnce = true
        }
    }

    override fun onStop() {
        // Off screen: a recording in progress is stopped and thrown away, and the microphone is released.
        if (::talk.isInitialized) talk.onHidden()
        if (::web.isInitialized) web.onPause()
        started = false
        Link.detach(routeListener)
        visible = false
        super.onStop()
    }

    override fun onDestroy() {
        if (::talk.isInitialized) talk.shutdown()
        io.shutdownNow()
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            backCallback?.let { onBackInvokedDispatcher.unregisterOnBackInvokedCallback(it) }
        }
        if (::web.isInitialized) {
            pendingMic?.deny()
            pendingMic = null
            pendingFile?.onReceiveValue(null)
            pendingFile = null
            web.removeCallbacks(letSleep)
            web.stopLoading()
            (web.parent as? android.view.ViewGroup)?.removeView(web)
            web.destroy()
        }
        super.onDestroy()
    }

    // ------------------------------------------------------------------ the page

    @SuppressLint("SetJavaScriptEnabled")
    private fun setUpWebView() {
        web.settings.apply {
            javaScriptEnabled = true
            domStorageEnabled = true
            // The Dispatcher may speak a status report without a tap, and Studio starts its video (a file or a
            // WebRTC stream from the PC's media port) as soon as the tab opens.
            mediaPlaybackRequiresUserGesture = false
            allowFileAccess = false
            allowContentAccess = false
            setSupportMultipleWindows(false)           // target=_blank links load here and go through the origin check
            setGeolocationEnabled(false)
            // Disable browser pinch-zoom so dual-thumb 3D World analog joystick + camera look never conflict!
            builtInZoomControls = false
            displayZoomControls = false
            // Android 13+ gives the page prefers-color-scheme from the app theme. Android 10 to 12 can only darken
            // the page itself, which is still better than a white page in a dark app.
            if (Build.VERSION.SDK_INT in Build.VERSION_CODES.Q..Build.VERSION_CODES.S_V2) {
                val night = resources.configuration.uiMode and Configuration.UI_MODE_NIGHT_MASK == Configuration.UI_MODE_NIGHT_YES
                @Suppress("DEPRECATION")
                forceDark = if (night) WebSettings.FORCE_DARK_ON else WebSettings.FORCE_DARK_OFF
            }
        }
        // Dark until the page has painted, so there is never a white flash. The WebView is drawn by the GPU
        // (hardwareAccelerated in the manifest), which the glob canvases and video need.
        web.setBackgroundColor(getColor(R.color.bg))
        // Ensure GPU hardware layer for smooth 60 FPS Three.js 1km² 3D World rendering
        web.setLayerType(View.LAYER_TYPE_HARDWARE, null)
        // The keyboard only opens for a view that holds the focus. A WebView can take it by default; this says so
        // outright, and show() hands it over when the page appears.
        web.isFocusable = true
        web.isFocusableInTouchMode = true
        CookieManager.getInstance().setAcceptCookie(true)
        CookieManager.getInstance().setAcceptThirdPartyCookies(web, false)

        // window.CBMNative for the page: the phone's microphone and voice, and the way to the native screens for
        // approving an admin command. WebView offers the object to every document it loads, so each of its methods
        // checks that the page on show is the PC's own, at an address Link has verified (see TalkBridge).
        talk = TalkBridge(this, pairing, io, talkHost)
        web.addJavascriptInterface(talk, "CBMNative")

        web.webViewClient = object : WebViewClient() {
            /**
             * Navigation stays on the PC, on any of its ports (Studio's media comes from another port of the same
             * machine). Only a top-level link that leaves the PC opens in the browser.
             */
            override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean {
                if (onPc(request.url)) return false
                if (request.isForMainFrame) openOutside(request.url)
                return true
            }

            /**
             * Cleartext HTTP is permitted app-wide only so the tailnet address can be reached (see
             * network_security_config.xml). Nothing else may use it: plain-http requests to any other host are
             * refused. The PC may be asked over plain http on any port, but only at its tailnet address.
             */
            override fun shouldInterceptRequest(view: WebView, request: WebResourceRequest): WebResourceResponse? {
                val url = request.url
                if (url.scheme.equals("http", true) && !onPc(url)) {
                    return WebResourceResponse("text/plain", "utf-8", 403, "Blocked", emptyMap(), ByteArrayInputStream(ByteArray(0)))
                }
                return null
            }

            override fun onPageFinished(view: WebView, url: String) {
                if (url == BLANK) {
                    afterBlank?.let { view.loadUrl(it) }
                    afterBlank = null
                    return
                }
                if (loadFailed || !inOrigin(Uri.parse(url))) return
                if (freshLoad) {
                    freshLoad = false
                    view.clearHistory()
                }
                pageReady = true
                show(Screen.PAGE)
                noteRoute(url)
            }

            override fun doUpdateVisitedHistory(view: WebView, url: String, isReload: Boolean) {
                if (pageReady) noteRoute(url)
            }

            /**
             * The PC's certificate on the home network is one it made itself, so the WebView cannot vouch for it and
             * asks here. The answer is yes only for the exact address of a stored home-network route, and only when
             * the certificate shown is the pinned one. Every other certificate error, anywhere, ends the request.
             */
            @SuppressLint("WebViewClientOnReceivedSslError")   // proceeds for the pinned certificate alone, never for "any"
            override fun onReceivedSslError(view: WebView, handler: SslErrorHandler, error: SslError) {
                val uri = try {
                    Uri.parse(error.url)
                } catch (e: Exception) {
                    null
                }
                if (uri != null && Link.certificateOk(uri.scheme, uri.host, uri.port, encoded(error.certificate))) {
                    handler.proceed()
                } else {
                    handler.cancel()
                }
            }

            override fun onReceivedError(view: WebView, request: WebResourceRequest, error: WebResourceError) {
                if (!request.isForMainFrame) return
                loadFailed = true
                pageReady = false
                show(Screen.OFFLINE)
            }

            override fun onReceivedHttpError(view: WebView, request: WebResourceRequest, response: WebResourceResponse) {
                if (request.isForMainFrame) {
                    loadFailed = true
                    pageReady = false
                    show(if (response.statusCode == 401) Screen.UNPAIRED else Screen.OFFLINE)
                } else if (response.statusCode == 401 && inOrigin(request.url)) {
                    // One of the page's own requests was refused: find out whether the device was revoked on the PC.
                    verifyPairing()
                }
            }

            /** The WebView's renderer died (usually low memory): rebuild the screen instead of crashing the app. */
            override fun onRenderProcessGone(view: WebView, detail: RenderProcessGoneDetail): Boolean {
                recreate()
                return true
            }
        }

        web.webChromeClient = object : WebChromeClient() {
            /**
             * The Dispatcher page records voice commands with MediaRecorder. Only the PC's own origin may have the
             * microphone, and only after Android's RECORD_AUDIO permission is granted. (WebView offers getUserMedia
             * to secure origins only, so over plain http the page may never ask; the bar's microphone button does
             * not depend on this.)
             */
            override fun onPermissionRequest(request: PermissionRequest) {
                val wantsMic = PermissionRequest.RESOURCE_AUDIO_CAPTURE in request.resources
                if (!wantsMic || !inOrigin(request.origin)) {
                    request.deny()
                    return
                }
                if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED) {
                    request.grant(arrayOf(PermissionRequest.RESOURCE_AUDIO_CAPTURE))
                } else {
                    pendingMic?.deny()
                    pendingMic = request
                    requestPermissions(arrayOf(Manifest.permission.RECORD_AUDIO), REQ_MIC)
                }
            }

            override fun onPermissionRequestCanceled(request: PermissionRequest) {
                if (pendingMic === request) pendingMic = null
            }

            /**
             * A file box on the page was tapped (Studio's "Upload a file as a take"). Android's own picker is put
             * up, offering the kinds of file the box asks for, and what the user chooses there is handed to the
             * page. Only the PC's own page gets a picker. The app asks for no storage permission: it can read the
             * chosen file and nothing else, and only while this screen lives.
             */
            override fun onShowFileChooser(
                view: WebView, callback: ValueCallback<Array<Uri>>, params: WebChromeClient.FileChooserParams
            ): Boolean {
                if (!onPcPage()) return false           // not handled: for any other page the box does nothing
                pendingFile?.onReceiveValue(null)
                pendingFile = callback
                val types = FilePick.types(params.acceptTypes)
                val intent = Intent(Intent.ACTION_GET_CONTENT)
                    .addCategory(Intent.CATEGORY_OPENABLE)
                    .setType(if (types.size == 1) types[0] else FilePick.ANY)
                if (types.size > 1) intent.putExtra(Intent.EXTRA_MIME_TYPES, types.toTypedArray())
                if (params.mode == WebChromeClient.FileChooserParams.MODE_OPEN_MULTIPLE) {
                    intent.putExtra(Intent.EXTRA_ALLOW_MULTIPLE, true)
                }
                try {
                    @Suppress("DEPRECATION")
                    startActivityForResult(intent, REQ_FILE)
                } catch (e: ActivityNotFoundException) {
                    pendingFile = null
                    callback.onReceiveValue(null)
                    toast(getString(R.string.file_picker_unavailable))
                }
                return true
            }
        }
    }

    /** The certificate behind a certificate error, DER-encoded, or null when Android will not hand it over. */
    private fun encoded(certificate: SslCertificate?): ByteArray? = try {
        when {
            certificate == null -> null
            Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q -> certificate.x509Certificate?.encoded
            // Before Android 10 the only way to the certificate itself is through its saved state.
            else -> SslCertificate.saveState(certificate)?.getByteArray("x509-certificate")
        }
    } catch (e: Exception) {
        null
    }

    /** The route whose pages this address belongs to: one Link has verified in this run of the app, or null. */
    private fun routeOf(uri: Uri?): Routes.Route? =
        if (uri == null) null else Link.pageRoute(uri.scheme, uri.host, uri.port)?.takeIf { it.holds(uri.path) }

    /** True for the PC's own pages and API at a verified address, and for nothing else. */
    private fun inOrigin(uri: Uri?): Boolean = routeOf(uri) != null

    /** The PC on any port: the manager itself (inOrigin) or another of its servers, such as Studio's media. */
    private fun onPc(uri: Uri?): Boolean = uri != null && Link.onPc(uri.scheme, uri.host)

    private fun openOutside(uri: Uri) {
        try {
            startActivity(Intent(Intent.ACTION_VIEW, uri).addCategory(Intent.CATEGORY_BROWSABLE))
        } catch (e: ActivityNotFoundException) {
            // No app handles this link; staying on the page is the right outcome.
        }
    }

    /**
     * Find a route to the PC that answers (a WebView alone can hang for minutes on an unreachable address), check
     * that the PC accepts this phone over it, then load the page from it.
     */
    private fun connect() {
        if (connecting) return
        connecting = true
        pageReady = false
        show(Screen.CONNECTING)
        val app = applicationContext
        try {
            io.execute {
                val found = Link.choose(app, pairing)
                val reply = if (found is Link.Outcome.Ok) Link.get(app, pairing, "/api/state", 7000) else null
                runOnUiThread {
                    connecting = false
                    if (isDestroyed) return@runOnUiThread
                    when {
                        found === Link.Outcome.Refused -> show(Screen.UNPAIRED)
                        reply == null -> show(Screen.OFFLINE)
                        reply.code == 200 -> {
                            Persona.name(reply.json())?.let {
                                PairStore.setPersonaName(this, it)
                                namePersona()
                            }
                            load()
                        }
                        reply.code == 401 || reply.code == 403 -> show(Screen.UNPAIRED)
                        else -> show(Screen.OFFLINE)
                    }
                }
            }
        } catch (e: RejectedExecutionException) {
            connecting = false      // the screen is closing
        }
    }

    /** The app is back at the front: choose the route again, and move the page if it is now another one. */
    private fun lookAgain() {
        if (connecting) return
        val app = applicationContext
        try {
            io.execute {
                val found = Link.choose(app, pairing)
                if (found is Link.Outcome.Ok) runOnUiThread { follow(found.route) }
            }
        } catch (e: RejectedExecutionException) {
            // The screen is closing.
        }
    }

    private val routeListener = object : Link.Listener {
        override fun onRoute(route: Routes.Route?) = follow(route)
    }

    /**
     * The route in use is `now`. If the page was loaded over another one, load it again from the new address, at the
     * same place (the hash). If the offline screen is up, this is the moment to try again. With no route at all the
     * page is left as it is: it may only be a moment without network.
     */
    private fun follow(now: Routes.Route?) {
        if (isDestroyed || !started || connecting || now == null) return
        when (screen) {
            // CONNECTING here is a page on its way in (the choosing itself returned above): it is started again too.
            Screen.PAGE, Screen.CONNECTING -> if (now != route) {
                if (Link.shown() != null) toast(getString(R.string.route_switched, Link.label(this, now.kind)))
                pageReady = false
                show(Screen.CONNECTING)
                load()
            }
            Screen.OFFLINE -> connect()
            Screen.UNPAIRED -> Unit
        }
    }

    /** The Dispatcher's persona has a name the owner chose on the PC; the microphone button is labelled with it. */
    private fun personaName(): String = PairStore.personaName(this) ?: getString(R.string.persona_default_object)

    private fun namePersona() {
        findViewById<View>(R.id.mic)?.contentDescription = getString(R.string.voice_button_named, personaName())
    }

    /**
     * Load the page from the route in use. The page is authenticated by the same cookie the PC's /pair link would
     * set, so the WebView is given it for that address first (Secure on https), and it is taken away from every
     * other address that was given it before: the token cookie sits at the one address in use and nowhere else.
     */
    private fun load() {
        val to = Link.route()
        if (to == null) {
            show(Screen.OFFLINE)
            return
        }
        loadFailed = false
        freshLoad = true
        route = to
        // The WebView remembers a certificate it was once told to go on with. That answer was for the pin of the
        // time: after a change of pin (or with none known yet) it has to ask again.
        val pin = Link.pin()
        if (!pinKnown || pin != pinAtLoad) {
            web.clearSslPreferences()
            pinAtLoad = pin
            pinKnown = true
        }
        val mine = ++loads
        val cookies = CookieManager.getInstance()
        // Up to 1.4 the cookie was set for the paired address without a note of it, so that address is always assumed.
        val had = PairStore.cookied(this) + pairing.baseUrl
        // An address is on the list before it is given the cookie, so a load that is overtaken leaves none unlisted.
        PairStore.setCookied(this, had + to.url)
        dropCookies(cookies, (had - to.url).toList(), 0) {
            if (isDestroyed || mine != loads) return@dropCookies
            cookies.setCookie(to.url, "cbm_token=${pairing.token}; Max-Age=31536000; " + cookieRest(to.url)) {
                if (isDestroyed || mine != loads) return@setCookie
                PairStore.setCookied(this, setOf(to.url))
                cookies.flush()
                val target = to.url + "/" + wanted
                if (web.url == null) {
                    web.loadUrl(target)
                } else {
                    // Go through a blank document so a retry after an error page is a full load, never just a hash change.
                    afterBlank = target
                    web.loadUrl(BLANK)
                }
            }
        }
    }

    /** One after another, so the cookie for the address in use is set after the others have gone, never before. */
    private fun dropCookies(cookies: CookieManager, urls: List<String>, i: Int, then: () -> Unit) {
        if (i >= urls.size) {
            then()
            return
        }
        cookies.setCookie(urls[i], "cbm_token=; Max-Age=0; " + cookieRest(urls[i])) { dropCookies(cookies, urls, i + 1, then) }
    }

    /** The cookie's attributes for an address: its folder on a website, and Secure whenever the address is https. */
    private fun cookieRest(url: String): String {
        val path = Uri.parse(url).path.orEmpty().ifEmpty { "/" }
        return "Path=$path; HttpOnly; SameSite=Strict" + if (url.startsWith("https://")) "; Secure" else ""
    }

    /** Ask the PC directly whether it still accepts this phone; only a 401 from /api/state means it does not. */
    private fun verifyPairing() {
        if (verifying) return
        verifying = true
        val app = applicationContext
        io.execute {
            val reply = Link.get(app, pairing, "/api/state", 7000)
            runOnUiThread {
                verifying = false
                if (!isDestroyed && reply.code == 401) {
                    pageReady = false
                    show(Screen.UNPAIRED)
                }
            }
        }
    }

    /** Show a place in the page: by changing the hash when the page is up (no reload), otherwise by loading it. */
    private fun navigate(hash: String) {
        wanted = hash
        selectTab(hash)
        val loaded = route
        when {
            pageReady && onAppPage() -> web.evaluateJavascript("location.hash=" + JSONObject.quote(hash) + ";", null)
            pageReady && loaded != null -> web.loadUrl(loaded.url + "/" + hash)
            else -> connect()
        }
    }

    /** True while the WebView shows the single-page app itself (not, say, a media file opened from Studio). */
    private fun onAppPage(): Boolean {
        val uri = Uri.parse(web.url ?: return false)
        return routeOf(uri)?.isApp(uri.path) == true
    }

    /** Remember where the page is, so Retry, rotation and a change of route return to it, and light the matching tab. */
    private fun noteRoute(url: String) {
        val uri = Uri.parse(url)
        if (routeOf(uri)?.isApp(uri.path) != true) return
        wanted = "#" + (uri.encodedFragment ?: "")
        selectTab(wanted)
    }

    private fun selectTab(hash: String) {
        val mode = hash.removePrefix("#").split('&').firstOrNull { it.startsWith("m=") }?.substring(2) ?: ""
        val current = when (mode) {
            "office" -> HASH_OFFICE
            "world" -> HASH_WORLD
            "dispatch" -> HASH_DISPATCH
            "toolbox" -> HASH_TOOLBOX
            "crew" -> HASH_AGENTS
            else -> null              // secondary pages (Map, Studio, Search, Security)
        }
        for ((key, tab) in tabs) tab.isSelected = key == current
    }

    private fun show(screen: Screen) {
        this.screen = screen
        web.visibility = if (screen == Screen.PAGE) View.VISIBLE else View.INVISIBLE
        stateBox.visibility = if (screen == Screen.PAGE) View.GONE else View.VISIBLE
        if (screen == Screen.PAGE) {
            // The page takes the focus as it appears, so a tap on one of its text boxes opens the keyboard.
            if (!web.hasFocus()) web.requestFocus()
        } else {
            talk.rest()     // a covered page neither listens nor speaks
        }
        stateProgress.visibility = if (screen == Screen.CONNECTING) View.VISIBLE else View.GONE
        statePrimary.visibility = if (screen == Screen.OFFLINE || screen == Screen.UNPAIRED) View.VISIBLE else View.GONE
        stateSecondary.visibility = if (screen == Screen.OFFLINE || screen == Screen.UNPAIRED) View.VISIBLE else View.GONE
        // The glob says the same thing: its threads are busy while connecting, and it wears spikes when it needs the user.
        stateGlob.spikes = screen == Screen.OFFLINE || screen == Screen.UNPAIRED
        stateGlob.energy = if (screen == Screen.CONNECTING) 0.9f else 0.2f
        when (screen) {
            Screen.PAGE -> Unit
            Screen.CONNECTING -> {
                stateTitle.setText(R.string.state_connecting)
                stateMessage.text = connectingMessage()
            }
            Screen.OFFLINE -> {
                stateTitle.setText(R.string.state_offline)
                stateMessage.text = offlineMessage()
                statePrimary.setText(R.string.retry)
                statePrimary.setOnClickListener { connect() }
                // With the PC out of reach, the model on the phone itself is the one thing that still answers.
                stateSecondary.setText(R.string.state_use_local)
                stateSecondary.setOnClickListener { openLocalAi() }
            }
            Screen.UNPAIRED -> {
                stateTitle.setText(R.string.state_unpaired)
                stateMessage.setText(R.string.state_unpaired_message)
                statePrimary.setText(R.string.pair_again)
                statePrimary.setOnClickListener { startActivity(Intent(this, PairActivity::class.java)) }
                stateSecondary.setText(R.string.retry)
                stateSecondary.setOnClickListener { connect() }
            }
        }
    }

    /** With one address there is only that to name, as before. With several, the kinds that are about to be tried. */
    private fun connectingMessage(): String {
        if (Link.onlyPaired(this)) return getString(R.string.state_connecting_message, pairing.host)
        val kinds = Link.kinds(this, pairing).map { Link.label(this, it) }
        return getString(R.string.state_connecting_routes, kinds.joinToString(getString(R.string.route_list_join)))
    }

    /** With several routes, the offline screen says which were tried and how each ended. */
    private fun offlineMessage(): String {
        val tried = Link.tried()
        if (Link.onlyPaired(this) || tried.isEmpty()) return getString(R.string.state_offline_message, pairing.host)
        val lines = ArrayList<String>()
        // The home network's addresses share one label, and when none was tried one line says so for all of them.
        if (tried.any { it.verdict == Routes.Verdict.SKIPPED }) lines.add(getString(R.string.tried_skipped_lan))
        for (t in tried) {
            val how = when (t.verdict) {
                Routes.Verdict.SKIPPED -> continue
                Routes.Verdict.WORKS -> getString(R.string.tried_works)
                Routes.Verdict.NO_ANSWER -> getString(R.string.tried_no_answer)
                Routes.Verdict.NOT_TRUSTED -> getString(R.string.tried_not_trusted)
                Routes.Verdict.REFUSED -> getString(R.string.tried_refused)
                Routes.Verdict.WRONG_REPLY -> getString(R.string.tried_wrong_reply, t.code)
            }
            lines.add(getString(R.string.tried_line, Link.label(this, t.route.kind), t.route.address, how))
        }
        return getString(R.string.state_offline_routes, lines.joinToString("\n"))
    }

    // ------------------------------------------------------------------ back

    /** Back steps through the page's own history first, then leaves the app. */
    private fun setUpBack() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            val callback = OnBackInvokedCallback { goBack() }
            backCallback = callback
            onBackInvokedDispatcher.registerOnBackInvokedCallback(OnBackInvokedDispatcher.PRIORITY_DEFAULT, callback)
        }
    }

    private fun goBack() {
        if (pageReady && web.canGoBack()) web.goBack() else finish()
    }

    @SuppressLint("GestureBackNavigation")   // Android 13+ uses the callback registered in setUpBack
    @Deprecated("Android 12 and older deliver Back here; newer versions use the callback above.")
    override fun onBackPressed() {
        goBack()
    }

    // ------------------------------------------------------------------ menu

    /** Dispatch 3.0 native Command Center bottom sheet (replaces cramped overflow PopupMenu). */
    private fun showMenu(anchor: View) {
        val dlg = Dialog(this)
        val view = layoutInflater.inflate(R.layout.sheet_menu, null)
        dlg.setContentView(view)
        dlg.window?.apply {
            setBackgroundDrawable(ColorDrawable(Color.TRANSPARENT))
            setGravity(Gravity.BOTTOM)
            setLayout(WindowManager.LayoutParams.MATCH_PARENT, WindowManager.LayoutParams.WRAP_CONTENT)
        }
        val shown = Link.shown()
        val routeText = if (shown != null) "${Link.label(this, shown.kind)} · ${shown.address}" else getString(R.string.menu_route_none)
        view.findViewById<TextView>(R.id.sheet_host).text = "${pairing.host}  •  $routeText"
        view.findViewById<TextView>(R.id.sheet_title).setTextColor(savedAccentColor())
        val watchBtn = view.findViewById<Button>(R.id.act_watch)
        watchBtn.text = if (PairStore.watch(this)) "Watcher: ON" else "Watcher: OFF"

        fun bind(id: Int, fn: () -> Unit) {
            view.findViewById<View>(id).setOnClickListener {
                it.performHapticFeedback(HapticFeedbackConstants.KEYBOARD_TAP)
                dlg.dismiss()
                fn()
            }
        }
        bind(R.id.act_mission) { promptIdleMission() }
        bind(R.id.act_debrief) { showAgentDebrief() }
        bind(R.id.act_craft) { promptCraftItem() }
        bind(R.id.act_wild) { toggleTomagyattchi() }
        bind(R.id.act_world) { showWorldControlDialog() }
        bind(R.id.act_rewards) { judgePendingRewards() }
        bind(R.id.act_context) { showContextUsers() }
        bind(R.id.act_theme) { promptAccentTheme() }
        bind(R.id.act_assistant) { openAssistantSettings() }
        bind(R.id.act_offline) { openLocalAi() }
        bind(R.id.act_watch) { if (PairStore.watch(this)) stopWatching() else askToWatch() }
        bind(R.id.act_map) { navigate(HASH_MAP) }
        bind(R.id.act_key) { startActivity(Intent(this, AdminKeyActivity::class.java)) }
        bind(R.id.act_update) { startActivity(UpdateActivity.intent(this)) }
        bind(R.id.act_reload) { connect() }
        bind(R.id.act_forget) { confirmForget() }
        dlg.show()
    }

    /** Native 1km² 3D City & Sims quick-control dialog: send agents across all 5 districts, step Sims AI, or cycle weather. */
    private fun showWorldControlDialog() {
        val agents = arrayOf("all", "Atlas", "Nova", "Koda", "Vega")
        val agentLabels = arrayOf("All Idle Agents", "Atlas", "Nova", "Koda", "Vega")
        val zones = arrayOf(
            "social_plaza", "marina", "home", "store", "gym", "pool",
            "data_center", "emergency_services", "robotics_lab", "coffee_roastery", "observatory", "office"
        )
        val zoneLabels = arrayOf(
            "🌐 Vice Social Plaza (Visitor Hub)",
            "🛥️ Vice Yacht Marina",
            "🏡 Sunset Suburbs (Owned Homes)",
            "🛒 CyberMart Plaza",
            "🏋️ IronWorks Gym",
            "🏊 Palm Coast · SunDeck Pool",
            "🖥️ Quantum Data Center",
            "🚨 Emergency Services HQ",
            "🤖 ScrapWired Robotics Lab",
            "☕ Bean & Byte Roastery",
            "🔭 Starlight Observatory",
            "🏢 Dispatch Office HQ"
        )

        val box = android.widget.LinearLayout(this).apply {
            orientation = android.widget.LinearLayout.VERTICAL
            val pad = (16 * resources.displayMetrics.density).toInt()
            setPadding(pad, pad / 2, pad, 0)
        }
        val agentSpin = android.widget.Spinner(this).apply {
            adapter = android.widget.ArrayAdapter(this@MainActivity, android.R.layout.simple_spinner_dropdown_item, agentLabels)
        }
        val zoneSpin = android.widget.Spinner(this).apply {
            adapter = android.widget.ArrayAdapter(this@MainActivity, android.R.layout.simple_spinner_dropdown_item, zoneLabels)
        }
        box.addView(agentSpin)
        box.addView(zoneSpin)

        AlertDialog.Builder(this)
            .setTitle("🌍 3D City · 1km² Sims Controls")
            .setView(box)
            .setPositiveButton("Send Agent") { _, _ ->
                val who = agents[agentSpin.selectedItemPosition]
                val loc = zones[zoneSpin.selectedItemPosition]
                val app = applicationContext
                io.execute {
                    val r = Link.post(app, pairing, "/api/office/lounge", JSONObject().put("action", "world_move").put("agent", who).put("location", loc))
                    runOnUiThread {
                        if (isDestroyed) return@runOnUiThread
                        toast(if (r.code in 200..299) "🌍 Sent $who → ${zoneLabels[zoneSpin.selectedItemPosition]}" else getString(R.string.voice_failed_unreachable))
                        navigate(HASH_WORLD)
                        DispatchOfficeWidget.refreshAll(this)
                    }
                }
            }
            .setNeutralButton("⚡ Sims Step") { _, _ ->
                val app = applicationContext
                io.execute {
                    val r = Link.post(app, pairing, "/api/office/lounge", JSONObject().put("action", "world_sim_tick"))
                    runOnUiThread {
                        if (isDestroyed) return@runOnUiThread
                        toast(if (r.code in 200..299) "🧠 Agents made new autonomous Sims decisions!" else getString(R.string.voice_failed_unreachable))
                        navigate(HASH_WORLD)
                    }
                }
            }
            .setNegativeButton("🌤️ Weather") { _, _ ->
                val app = applicationContext
                io.execute {
                    val r = Link.post(app, pairing, "/api/office/lounge", JSONObject().put("action", "world_weather"))
                    val mode = r.json()?.optString("weather") ?: ""
                    runOnUiThread {
                        if (isDestroyed) return@runOnUiThread
                        toast(if (r.code in 200..299) "🌤️ City Weather: ${mode.uppercase()}" else getString(R.string.voice_failed_unreachable))
                        navigate(HASH_WORLD)
                    }
                }
            }
            .show()
    }

    /** Trigger Dispatcher Trophy Judge on all pending award nominations. */
    private fun judgePendingRewards() {
        val app = applicationContext
        io.execute {
            val r = Link.post(app, pairing, "/api/office/lounge", JSONObject().put("action", "judge_all_rewards"))
            val j = r.json()
            runOnUiThread {
                if (isDestroyed) return@runOnUiThread
                if (r.code in 200..299 && j != null) {
                    val appN = j.optInt("approved", 0)
                    val denN = j.optInt("denied", 0)
                    toast(if (appN + denN > 0) "⚖️ Dispatcher judged: $appN approved, $denN denied" else "No pending awards to judge")
                    DispatchOfficeWidget.refreshAll(this)
                } else {
                    toast(getString(R.string.voice_failed_unreachable))
                }
            }
        }
    }

    private fun savedAccentColor(): Int {
        val hex = getSharedPreferences("dispatch_ui", MODE_PRIVATE).getString("accent", "#D97757") ?: "#D97757"
        return try { Color.parseColor(hex) } catch (_: Exception) { Color.parseColor("#D97757") }
    }

    private fun applySavedAccent() {
        val accent = savedAccentColor()
        val muted = getColor(R.color.muted)
        val states = arrayOf(intArrayOf(android.R.attr.state_selected), intArrayOf())
        val csl = ColorStateList(states, intArrayOf(accent, muted))
        findViewById<View>(R.id.mic)?.backgroundTintList = ColorStateList.valueOf(accent)
        for (v in tabs.values) {
            if (v is TextView) {
                v.setTextColor(csl)
                v.compoundDrawableTintList = csl
            }
        }
    }

    /** Let the user customize the native Dispatch 3.0 accent color on the fly. */
    private fun promptAccentTheme() {
        val names = arrayOf("Terracotta (Default)", "Cyber Cyan", "Emerald Green", "Neon Violet", "Amber Gold")
        val hexes = arrayOf("#D97757", "#38BDF8", "#3FB950", "#A371F7", "#E3B341")
        AlertDialog.Builder(this)
            .setTitle("Choose Dispatch Accent Theme")
            .setItems(names) { _, which ->
                getSharedPreferences("dispatch_ui", MODE_PRIVATE).edit().putString("accent", hexes[which]).apply()
                applySavedAccent()
                Toast.makeText(this, "Theme: ${names[which]}", Toast.LENGTH_SHORT).show()
            }
            .setNegativeButton(android.R.string.cancel, null)
            .show()
    }

    /** Prompt for a custom Idle Mission so all 4 Office agents pivot onto that focus during downtime. */
    private fun promptIdleMission() {
        val input = EditText(this).apply {
            hint = "e.g. Research AI hardware enclosure & battery options…"
            setSingleLine(false)
            maxLines = 3
        }
        AlertDialog.Builder(this)
            .setTitle("🎯 Set Agent Idle Mission")
            .setView(input)
            .setPositiveButton("Set Mission") { _, _ ->
                val mission = input.text?.toString()?.trim().orEmpty()
                io.execute {
                    val r = Link.post(applicationContext, pairing, "/api/office/lounge",
                        JSONObject().put("action", "mission").put("mission", mission))
                    runOnUiThread {
                        if (r.code in 200..299) {
                            Toast.makeText(this, if (mission.isEmpty()) "Idle Mission reset to default" else "🎯 Mission updated!", Toast.LENGTH_SHORT).show()
                            navigate(HASH_OFFICE)
                        } else {
                            Toast.makeText(this, getString(R.string.voice_failed_unreachable), Toast.LENGTH_SHORT).show()
                        }
                    }
                }
            }
            .setNeutralButton("Reset Default") { _, _ ->
                io.execute {
                    Link.post(applicationContext, pairing, "/api/office/lounge", JSONObject().put("action", "mission").put("mission", ""))
                    runOnUiThread { Toast.makeText(this, "Idle Mission reset to default", Toast.LENGTH_SHORT).show(); navigate(HASH_OFFICE) }
                }
            }
            .setNegativeButton(android.R.string.cancel, null)
            .show()
    }

    /** The "Offline" screen: a language model on the phone itself, which needs neither the PC nor a network. */
    private fun openLocalAi() = startActivity(Intent(this, LocalAiActivity::class.java))

    /** Toggle Tomagyattchi wild leisure & comedy mode in the PC Agent Office and jump to the Office tab. */
    private fun toggleTomagyattchi() {
        io.execute {
            try {
                val r = Link.post(applicationContext, pairing, "/api/office/lounge", JSONObject().put("action", "tomagyattchi"))
                val on = r.json()?.optBoolean("tomagyattchi") == true
                runOnUiThread {
                    if (r.code in 200..299) {
                        Toast.makeText(this, if (on) "🔥 Tomagyattchi Mode ON" else "Tomagyattchi Mode OFF", Toast.LENGTH_SHORT).show()
                        navigate(HASH_OFFICE)
                    } else {
                        Toast.makeText(this, getString(R.string.voice_failed_unreachable), Toast.LENGTH_SHORT).show()
                    }
                }
            } catch (e: Exception) {
                runOnUiThread { Toast.makeText(this, e.message ?: getString(R.string.voice_failed_unreachable), Toast.LENGTH_SHORT).show() }
            }
        }
    }

    /** Prompt for any custom room object name and have the Office agents build & place it in the 2D room. */
    private fun promptCraftItem() {
        val input = EditText(this).apply {
            hint = getString(R.string.craft_dialog_hint)
            setSingleLine(true)
        }
        AlertDialog.Builder(this)
            .setTitle(R.string.craft_dialog_title)
            .setView(input)
            .setPositiveButton(R.string.craft_dialog_build) { _, _ ->
                val item = input.text?.toString()?.trim().orEmpty()
                if (item.isEmpty()) return@setPositiveButton
                io.execute {
                    try {
                        val body = JSONObject().put("action", "craft").put("item", item)
                        val r = Link.post(applicationContext, pairing, "/api/office/lounge", body)
                        runOnUiThread {
                            if (r.code in 200..299) {
                                Toast.makeText(this, "🔨 Agents are building \"$item\"…", Toast.LENGTH_SHORT).show()
                                navigate(HASH_OFFICE)
                            } else {
                                Toast.makeText(this, getString(R.string.voice_failed_unreachable), Toast.LENGTH_SHORT).show()
                            }
                        }
                    } catch (e: Exception) {
                        runOnUiThread { Toast.makeText(this, e.message ?: getString(R.string.voice_failed_unreachable), Toast.LENGTH_SHORT).show() }
                    }
                }
            }
            .setNegativeButton(android.R.string.cancel, null)
            .show()
    }

    /** Fetch a live structured debrief of current agent tasks & business ideas from the PC. */
    private fun showAgentDebrief() {
        io.execute {
            try {
                val r = Link.get(applicationContext, pairing, "/api/office/debrief")
                val text = r.json()?.optString("text")?.ifBlank { null }
                    ?: r.json()?.optJSONObject("latest")?.optString("summary")
                    ?: "No active agent updates yet."
                runOnUiThread {
                    if (r.code in 200..299) {
                        AlertDialog.Builder(this)
                            .setTitle(R.string.debrief_title)
                            .setMessage(text)
                            .setPositiveButton(android.R.string.ok, null)
                            .setNeutralButton(R.string.assist_open) { _, _ -> navigate(HASH_OFFICE) }
                            .show()
                    } else {
                        Toast.makeText(this, getString(R.string.voice_failed_unreachable), Toast.LENGTH_SHORT).show()
                    }
                }
            } catch (e: Exception) {
                runOnUiThread { Toast.makeText(this, e.message ?: getString(R.string.voice_failed_unreachable), Toast.LENGTH_SHORT).show() }
            }
        }
    }

    /** Show the Personal Context Engine's active user profile & allow switching or adding a user. */
    private fun showContextUsers() {
        io.execute {
            try {
                val r = Link.get(applicationContext, pairing, "/api/context")
                val j = r.json()
                val active = j?.optString("active_user") ?: "owner"
                val usersArr = j?.optJSONArray("users")
                val ids = mutableListOf<String>()
                val labels = mutableListOf<String>()
                if (usersArr != null) {
                    for (i in 0 until usersArr.length()) {
                        val u = usersArr.optJSONObject(i) ?: continue
                        val uid = u.optString("id")
                        val nm = u.optString("name", uid)
                        ids.add(uid)
                        labels.add(if (uid == active) "● $nm ($uid)" else "$nm ($uid)")
                    }
                }
                val counts = j?.optJSONObject("profile")?.optJSONObject("counts")
                val cCount = counts?.optInt("concepts") ?: 0
                val pCount = counts?.optInt("preferences") ?: 0
                runOnUiThread {
                    if (r.code !in 200..299) {
                        Toast.makeText(this, getString(R.string.voice_failed_unreachable), Toast.LENGTH_SHORT).show()
                        return@runOnUiThread
                    }
                    AlertDialog.Builder(this)
                        .setTitle("${getString(R.string.context_title)} ($cCount concepts · $pCount prefs)")
                        .setItems(labels.toTypedArray()) { _, which ->
                            val target = ids.getOrNull(which) ?: return@setItems
                            io.execute {
                                Link.post(applicationContext, pairing, "/api/context/user",
                                    JSONObject().put("action", "switch").put("user_id", target))
                                runOnUiThread { Toast.makeText(this, "Active context: $target", Toast.LENGTH_SHORT).show() }
                            }
                        }
                        .setPositiveButton("+ Add User") { _, _ ->
                            val inp = EditText(this).apply { hint = "New user name"; setSingleLine(true) }
                            AlertDialog.Builder(this)
                                .setTitle("Add Context User")
                                .setView(inp)
                                .setPositiveButton("Add") { _, _ ->
                                    val nm = inp.text?.toString()?.trim().orEmpty()
                                    if (nm.isEmpty()) return@setPositiveButton
                                    io.execute {
                                        Link.post(applicationContext, pairing, "/api/context/user",
                                            JSONObject().put("action", "add").put("name", nm).put("activate", true))
                                        runOnUiThread { Toast.makeText(this, "Added & switched to $nm", Toast.LENGTH_SHORT).show() }
                                    }
                                }
                                .setNegativeButton(android.R.string.cancel, null)
                                .show()
                        }
                        .setNegativeButton(android.R.string.cancel, null)
                        .show()
                }
            } catch (e: Exception) {
                runOnUiThread { Toast.makeText(this, e.message ?: getString(R.string.voice_failed_unreachable), Toast.LENGTH_SHORT).show() }
            }
        }
    }

    /** Open Android's Digital Assistant settings so the user can choose Dispatch as their device assistant. */
    private fun openAssistantSettings() {
        for (action in listOf(Settings.ACTION_VOICE_INPUT_SETTINGS, Settings.ACTION_MANAGE_DEFAULT_APPS_SETTINGS)) {
            try {
                startActivity(Intent(action))
                return
            } catch (_: ActivityNotFoundException) {
            }
        }
        Toast.makeText(this, getString(R.string.assist_settings_missing), Toast.LENGTH_LONG).show()
    }

    private fun confirmForget() {
        // The fingerprint key is not part of the pairing (the PC trusts it separately), so forgetting leaves it alone.
        val message = getString(R.string.forget_message) +
            if (AdminKey.has()) "\n\n" + getString(R.string.forget_key_note) else ""
        AlertDialog.Builder(this)
            .setTitle(R.string.forget_title)
            .setMessage(message)
            .setNegativeButton(android.R.string.cancel, null)
            .setPositiveButton(R.string.forget_confirm) { _, _ -> forget() }
            .show()
    }

    /**
     * Remove everything this phone holds about the PC: the token, its routes and their pin, the WebView's cookie and
     * storage, pending alerts.
     */
    private fun forget() {
        PairStore.setWatch(this, false)
        ApprovalWatchService.stop(this)
        getSystemService(NotificationManager::class.java).cancelAll()
        PairStore.clear(this)
        Link.forget()
        CookieManager.getInstance().removeAllCookies(null)
        CookieManager.getInstance().flush()
        WebStorage.getInstance().deleteAllData()
        web.clearCache(true)
        web.clearHistory()
        web.clearSslPreferences()
        startActivity(Intent(this, PairActivity::class.java))
        finish()
    }

    // ------------------------------------------------------------------ approval watcher

    /** Turning the watcher on is the moment to ask for the notification permission (Android 13+). */
    private fun askToWatch() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU &&
            checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED
        ) {
            requestPermissions(arrayOf(Manifest.permission.POST_NOTIFICATIONS), REQ_NOTIFICATIONS)
        } else {
            startWatching()
        }
    }

    private fun startWatching() {
        if (!getSystemService(NotificationManager::class.java).areNotificationsEnabled()) {
            toast(getString(R.string.watch_needs_notifications))
            return
        }
        PairStore.setWatch(this, true)
        if (ApprovalWatchService.start(this)) {
            toast(getString(R.string.watch_on))
        } else {
            PairStore.setWatch(this, false)
            toast(getString(R.string.watch_start_failed))
        }
    }

    private fun stopWatching() {
        PairStore.setWatch(this, false)
        ApprovalWatchService.stop(this)
        toast(getString(R.string.watch_off))
    }

    override fun onRequestPermissionsResult(requestCode: Int, permissions: Array<out String>, grantResults: IntArray) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        val granted = grantResults.isNotEmpty() && grantResults[0] == PackageManager.PERMISSION_GRANTED
        when (requestCode) {
            REQ_NOTIFICATIONS -> if (granted) startWatching() else toast(getString(R.string.watch_needs_notifications))
            REQ_MIC -> {
                val request = pendingMic
                pendingMic = null
                if (granted) {
                    request?.grant(arrayOf(PermissionRequest.RESOURCE_AUDIO_CAPTURE))
                } else {
                    request?.deny()
                    toast(getString(R.string.mic_denied))
                }
            }
            // The page's CBMNative.listen asked; the page is told the outcome, so no toast here.
            REQ_TALK_MIC -> if (::talk.isInitialized) talk.onMicrophonePermission(granted)
        }
    }

    // ------------------------------------------------------------------ talking with the page

    /** What TalkBridge (window.CBMNative on the page) needs from this screen. */
    private val talkHost = object : TalkBridge.Host {
        override fun onPcPage(): Boolean = this@MainActivity.onPcPage()

        override fun send(event: JSONObject) = sendToPage(event, null)

        override fun askForMicrophone() = requestPermissions(arrayOf(Manifest.permission.RECORD_AUDIO), REQ_TALK_MIC)

        override fun unpaired() {
            pageReady = false
            show(Screen.UNPAIRED)
        }

        /**
         * A spoken conversation has gaps (the PC thinking, its answer being played) in which nobody touches the
         * screen. If the screen timed out in one of them the app would be stopped and could not listen again, so
         * the screen stays on while the bridge is busy and for a short while after.
         */
        override fun keepAwake(busy: Boolean) {
            if (isDestroyed) return
            web.removeCallbacks(letSleep)
            if (busy) web.keepScreenOn = true else if (web.keepScreenOn) web.postDelayed(letSleep, AWAKE_AFTER_TALK_MS)
        }
    }

    private val letSleep = Runnable { if (::web.isInitialized && !isDestroyed) web.keepScreenOn = false }

    /**
     * True while the WebView's main frame shows the PC's own page at an address verified in this run of the app
     * (any of its routes, and nothing else): the only page the bridge works for.
     */
    private fun onPcPage(): Boolean {
        if (!::web.isInitialized || isDestroyed) return false
        return inOrigin(Uri.parse(web.url ?: return false))
    }

    /**
     * Hand an event to the page: window.CBMNativeEvent(event), if the page has that function. handled hears whether
     * the page took it. Only the PC's own page is ever told anything. The event is always built as a JSONObject, so
     * text from outside (what was heard, an error from the PC) can never become script.
     */
    private fun sendToPage(event: JSONObject, handled: ((Boolean) -> Unit)?) {
        if (!onPcPage()) {
            handled?.invoke(false)
            return
        }
        // Valid JSON is valid JavaScript, except that older engines read these two characters as line ends.
        val json = event.toString().replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")
        web.evaluateJavascript(
            "(function(e){try{return !!(window.CBMNativeEvent&&window.CBMNativeEvent(e))}catch(x){return false}})($json)"
        ) { result -> handled?.invoke(result == "true") }
    }

    /**
     * The bar's microphone button. The page gets it first (it records through CBMNative and can hold a spoken
     * conversation); if the page has nobody listening for it, the phone's own speech recogniser is used as before.
     */
    private fun micPressed() {
        if (!pageReady) {
            startVoice()
            return
        }
        sendToPage(JSONObject().put("type", "mic_button")) { handled ->
            if (!handled && !isDestroyed) startVoice()
        }
    }

    // ------------------------------------------------------------------ voice shortcut (the fallback)

    private fun speechIntent(): Intent = Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH)
        .putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)

    /** The phone's own recogniser turns speech into text; the text goes to the Dispatcher as a voice command. */
    private fun startVoice() {
        try {
            @Suppress("DEPRECATION")
            startActivityForResult(speechIntent().putExtra(RecognizerIntent.EXTRA_PROMPT, getString(R.string.voice_prompt_named, personaName())), REQ_SPEECH)
        } catch (e: ActivityNotFoundException) {
            toast(getString(R.string.voice_unavailable))
        }
    }

    @Deprecated("The framework's result callback; this app uses no AndroidX libraries.")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        @Suppress("DEPRECATION")
        super.onActivityResult(requestCode, resultCode, data)
        if (requestCode == REQ_FILE) {
            filesChosen(if (resultCode == RESULT_OK) data else null)
            return
        }
        if (requestCode != REQ_SPEECH || resultCode != RESULT_OK) return
        val text = data?.getStringArrayListExtra(RecognizerIntent.EXTRA_RESULTS)?.firstOrNull()?.trim()
        if (!text.isNullOrEmpty()) dispatch(text)
    }

    /**
     * The picker has closed. The page's file box is always answered, with the chosen files or with "none"
     * (cancelled, or the page on show is no longer the PC's): until it is answered the box cannot be opened again.
     */
    private fun filesChosen(data: Intent?) {
        val callback = pendingFile ?: return
        pendingFile = null
        val chosen = ArrayList<Uri>()
        if (data != null && onPcPage()) {
            val clip = data.clipData
            if (clip != null) for (i in 0 until clip.itemCount) clip.getItemAt(i).uri?.let { chosen.add(it) }
            if (chosen.isEmpty()) data.data?.let { chosen.add(it) }
        }
        callback.onReceiveValue(if (chosen.isEmpty()) null else chosen.toTypedArray())
    }

    private fun dispatch(text: String) {
        toast(getString(R.string.voice_sending, text))
        val app = applicationContext
        io.execute {
            val reply = Link.post(app, pairing, "/api/dispatch", JSONObject().put("text", text).put("source", "voice"))
            val json = reply.json()
            val id = if (reply.code == 200) json?.optString("id").orEmpty() else ""
            runOnUiThread {
                if (isDestroyed) return@runOnUiThread
                when {
                    TASK_ID.matches(id) -> navigate(taskHash(id))
                    reply.code == 200 -> navigate(HASH_DISPATCH)     // accepted, but no id to open
                    reply.code == 401 -> show(Screen.UNPAIRED)
                    else -> dispatchFailed(text, reply.code, json?.optString("error").orEmpty())
                }
            }
        }
    }

    private fun dispatchFailed(text: String, code: Int, error: String) {
        val reason = if (code == 0) getString(R.string.voice_failed_unreachable)
        else getString(R.string.voice_failed_reply, error.ifEmpty { code.toString() })
        AlertDialog.Builder(this)
            .setTitle(R.string.voice_failed_title)
            .setMessage(getString(R.string.voice_failed_message, reason, text) + "\n\n" + getString(R.string.voice_retry_note))
            .setNegativeButton(android.R.string.cancel, null)
            .setPositiveButton(R.string.retry) { _, _ -> dispatch(text) }
            .show()
    }

    private fun toast(message: String) = Toast.makeText(this, message, Toast.LENGTH_SHORT).show()

    companion object {
        const val ACTION_OPEN_TASK = "com.cyberdeck.dispatch.OPEN_TASK"
        const val EXTRA_TASK = "task"

        /** Open the page on Agents, Desk: where a program an agent asks for is answered. */
        const val ACTION_OPEN_DESK = "com.cyberdeck.dispatch.OPEN_DESK"
        const val ACTION_OPEN_OFFICE = "com.cyberdeck.dispatch.OPEN_OFFICE"
        const val ACTION_OPEN_WORLD = "com.cyberdeck.dispatch.OPEN_WORLD"
        const val ACTION_OPEN_CHAT = "com.cyberdeck.dispatch.OPEN_CHAT"
        const val ACTION_OPEN_DEBRIEF = "com.cyberdeck.dispatch.OPEN_DEBRIEF"
        const val ACTION_OPEN_OFFLINE = "com.cyberdeck.dispatch.OPEN_OFFLINE"
        const val ACTION_WIDGET_CHAT_AGENT = "com.cyberdeck.dispatch.WIDGET_CHAT_AGENT"
        const val ACTION_WIDGET_CHAT_DISPATCH = "com.cyberdeck.dispatch.WIDGET_CHAT_DISPATCH"
        const val ACTION_WIDGET_VOICE = "com.cyberdeck.dispatch.WIDGET_VOICE"

        /** Open the Toolbox permission queue where Severity Index tool approvals wait. */
        const val ACTION_OPEN_TOOLBOX = "com.cyberdeck.dispatch.OPEN_TOOLBOX"

        fun openTaskIntent(context: android.content.Context, taskId: String): Intent =
            Intent(context, MainActivity::class.java)
                .putExtra(EXTRA_TASK, taskId)
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_SINGLE_TOP)

        /** True while this screen is showing: the watcher then leaves the persona's answers to the page. */
        @Volatile
        var visible = false
            private set

        private const val HASH_OFFICE = "#m=office"
        private const val HASH_WORLD = "#m=world"
        private const val HASH_DISPATCH = "#m=dispatch"
        private const val HASH_TOOLBOX = "#m=toolbox"
        private const val HASH_AGENTS = "#m=crew"
        private const val HASH_MAP = "#w=1"
        private const val HASH_STUDIO = "#m=studio"
        private const val HASH_DESK = "#m=crew&x.view=desk"
        private const val STATE_HASH = "hash"
        private const val BLANK = "about:blank"
        private const val REQ_MIC = 1
        private const val REQ_NOTIFICATIONS = 2
        private const val REQ_SPEECH = 3
        private const val REQ_FILE = 5                  // the page's file box (onShowFileChooser)
        private const val REQ_TALK_MIC = 4              // the microphone for CBMNative.listen (REQ_MIC is the page's own request)
        private const val AWAKE_AFTER_TALK_MS = 60_000L

        // This activity is exported (it is the launcher), so a task id from an intent is checked before it reaches a URL.
        private val TASK_ID = Regex("""[A-Za-z0-9_.\-]{1,80}""")

        private fun taskHash(id: String): String = "#m=dispatch&x.task=" + Uri.encode(id)

        private fun taskHash(intent: Intent?): String? =
            intent?.getStringExtra(EXTRA_TASK)?.takeIf { TASK_ID.matches(it) }?.let { taskHash(it) }

        /** The place in the page an intent asks for: a fixed one of this app's own, never a hash from outside. */
        private fun placeHash(intent: Intent?): String? = when (intent?.action) {
            ACTION_OPEN_OFFICE, ACTION_WIDGET_CHAT_AGENT -> HASH_OFFICE
            ACTION_OPEN_WORLD -> HASH_WORLD
            ACTION_OPEN_CHAT, ACTION_WIDGET_CHAT_DISPATCH -> HASH_DISPATCH
            ACTION_OPEN_DESK -> HASH_DESK
            ACTION_OPEN_TOOLBOX -> HASH_TOOLBOX
            Intent.ACTION_ASSIST -> HASH_DISPATCH
            else -> taskHash(intent)
        }
    }
}
