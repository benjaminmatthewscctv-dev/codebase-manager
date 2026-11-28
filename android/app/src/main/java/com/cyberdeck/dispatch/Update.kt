package com.cyberdeck.dispatch

import android.app.PendingIntent
import android.content.Context
import android.content.pm.PackageInfo
import android.content.pm.PackageInstaller
import android.content.pm.PackageManager
import android.os.Build
import org.json.JSONObject
import java.io.File
import java.security.MessageDigest

/**
 * Updating this app from the paired PC.
 *
 * The PC's manager can hold one build of the app "on offer" (cbm/appupdate.py). Its version is part of /api/state,
 * so the watcher and the page hear of it without asking for anything more. When you say so, [UpdateActivity]
 * downloads the file from the PC over the route in use, and it is handed to Android's own installer only if
 * [judge] finds nothing wrong with it:
 *  - its SHA-256 is the one the PC named before the download,
 *  - it is this app (the same package name) and newer than the one installed,
 *  - it is signed with the same key as the one installed.
 * Android then checks the signature itself and asks you to confirm the install. This app never asks to install
 * without that confirmation, and nothing a page says can start a download: a page can only open the update screen.
 */
object Update {
    const val MAX_BYTES = 200L * 1024 * 1024

    /** A build the PC offers, as GET /api/app/latest described it. */
    class Offer(val code: Long, val name: String, val size: Long, val sha256: String, val notes: String)

    enum class Verdict { OK, WRONG_FILE, NOT_THIS_APP, NOT_NEWER, OTHER_SIGNER, UNREADABLE }

    private val HEX64 = Regex("^[0-9a-f]{64}$")

    // ------------------------------------------------------------------ what the PC says (pure)

    /** -> the offer, or null when nothing is on offer or the answer is not one this app will act on. */
    fun offer(json: JSONObject?): Offer? {
        if (json == null) return null
        val code = json.optLong("code", 0)
        val size = json.optLong("size", 0)
        val sha = json.optString("sha256", "").lowercase()
        if (code < 1 || size < 1 || size > MAX_BYTES || !HEX64.matches(sha)) return null
        val name = json.optString("name", "").trim().take(40).ifEmpty { code.toString() }
        val notes = if (json.isNull("notes")) "" else json.optString("notes", "").trim().take(600)
        return Offer(code, name, size, sha, notes)
    }

    /** The version code /api/state says is on offer; 0 when there is none, or the PC's manager has no updates. */
    fun offeredCode(state: JSONObject?): Long = state?.optJSONObject("appupdate")?.optLong("code", 0)?.coerceAtLeast(0) ?: 0

    fun offeredName(state: JSONObject?): String =
        state?.optJSONObject("appupdate")?.optString("name", "")?.trim()?.take(40).orEmpty()

    /**
     * Whether a downloaded file may be handed to the installer. Signers are SHA-256s of signing certificates;
     * null means they could not be read (some Android versions will not say for a file that is not installed), and
     * the check is then left to Android's installer, which refuses another key in any case.
     */
    fun judge(
        offer: Offer, fileSha: String, filePackage: String?, fileCode: Long,
        myPackage: String, myCode: Long, fileSigners: Set<String>?, mySigners: Set<String>?,
    ): Verdict = when {
        !fileSha.equals(offer.sha256, ignoreCase = true) -> Verdict.WRONG_FILE
        filePackage == null -> Verdict.UNREADABLE
        filePackage != myPackage -> Verdict.NOT_THIS_APP
        fileCode != offer.code -> Verdict.WRONG_FILE
        fileCode <= myCode -> Verdict.NOT_NEWER
        fileSigners != null && mySigners != null && fileSigners != mySigners -> Verdict.OTHER_SIGNER
        else -> Verdict.OK
    }

    fun hex(bytes: ByteArray): String = bytes.joinToString("") { "%02x".format(it) }

    fun sha256(file: File): String {
        val md = MessageDigest.getInstance("SHA-256")
        file.inputStream().use { input ->
            val buf = ByteArray(64 * 1024)
            while (true) {
                val n = input.read(buf)
                if (n < 0) break
                md.update(buf, 0, n)
            }
        }
        return hex(md.digest())
    }

    /** "6.5 MB" */
    fun megabytes(bytes: Long): String = "%.1f MB".format(bytes / 1_000_000.0)

    // ------------------------------------------------------------------ this phone

    fun installedCode(ctx: Context): Long = try {
        code(ctx.packageManager.getPackageInfo(ctx.packageName, 0))
    } catch (e: Exception) {
        Long.MAX_VALUE      // cannot tell what is installed: nothing counts as newer
    }

    fun installedName(ctx: Context): String = try {
        ctx.packageManager.getPackageInfo(ctx.packageName, 0).versionName.orEmpty()
    } catch (e: Exception) {
        ""
    }

    private fun code(info: PackageInfo): Long =
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.P) info.longVersionCode else {
            @Suppress("DEPRECATION")
            info.versionCode.toLong()
        }

    private fun signers(info: PackageInfo?): Set<String>? {
        if (info == null) return null
        val certs = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.P) {
            val s = info.signingInfo ?: return null
            if (s.hasMultipleSigners()) s.apkContentsSigners else s.signingCertificateHistory?.takeLast(1)?.toTypedArray()
        } else {
            @Suppress("DEPRECATION")
            info.signatures
        }
        if (certs == null || certs.isEmpty()) return null
        val md = MessageDigest.getInstance("SHA-256")
        return certs.map { hex(md.digest(it.toByteArray())) }.toSet()
    }

    @Suppress("DEPRECATION")
    private val signerFlag: Int
        get() = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.P) PackageManager.GET_SIGNING_CERTIFICATES
        else PackageManager.GET_SIGNATURES

    /** Where a download for this offer is kept: the app's own cache, which nothing else can write. */
    fun file(ctx: Context, offer: Offer): File = File(File(ctx.cacheDir, "update"), "Dispatch-${offer.code}.apk")

    /** Remove what earlier downloads left. Called when the screen opens and after an install. */
    fun tidy(ctx: Context, keep: File? = null) {
        File(ctx.cacheDir, "update").listFiles()?.forEach { if (it != keep) it.delete() }
    }

    /** Read the downloaded file and decide. Blocking (it hashes the file). */
    fun inspect(ctx: Context, file: File, offer: Offer): Verdict {
        val sha = try {
            sha256(file)
        } catch (e: Exception) {
            return Verdict.UNREADABLE
        }
        val pm = ctx.packageManager
        val theirs = try {
            pm.getPackageArchiveInfo(file.path, signerFlag) ?: pm.getPackageArchiveInfo(file.path, 0)
        } catch (e: Exception) {
            null
        }
        val mine = try {
            pm.getPackageInfo(ctx.packageName, signerFlag)
        } catch (e: Exception) {
            null
        }
        return judge(
            offer, sha, theirs?.packageName, theirs?.let { code(it) } ?: 0,
            ctx.packageName, installedCode(ctx), signers(theirs), signers(mine),
        )
    }

    /**
     * Hand the file to Android's installer. Android reports to [done] (first that it wants your confirmation, later
     * how the install ended). -> false when the installer would not take the file at all.
     */
    fun install(ctx: Context, file: File, done: PendingIntent): Boolean {
        val installer = ctx.packageManager.packageInstaller
        var id = -1
        return try {
            val params = PackageInstaller.SessionParams(PackageInstaller.SessionParams.MODE_FULL_INSTALL)
            params.setAppPackageName(ctx.packageName)
            params.setSize(file.length())
            id = installer.createSession(params)
            installer.openSession(id).use { session ->
                session.openWrite("dispatch.apk", 0, file.length()).use { out ->
                    file.inputStream().use { it.copyTo(out, 256 * 1024) }
                    session.fsync(out)
                }
                session.commit(done.intentSender)
            }
            true
        } catch (e: Exception) {
            if (id >= 0) try {
                installer.abandonSession(id)
            } catch (ignored: Exception) {
                // nothing was installed either way
            }
            false
        }
    }
}
