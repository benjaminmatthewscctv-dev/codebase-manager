package com.cyberdeck.dispatch

import android.annotation.SuppressLint
import android.content.Context
import android.content.SharedPreferences
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import java.security.KeyStore
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

/**
 * The PC this phone is paired with: where it is and the device token that proves who the phone is.
 *
 * The same shape says where one request goes when the PC is reached by another of its routes (see [Routes.target]):
 * baseUrl is then that route's address, and pin, for the PC on the home network, is the SHA-256 its certificate must
 * have. A pairing as stored never has a pin.
 */
class Pairing(val baseUrl: String, val token: String, val pin: String? = null) {
    /** "100.x.y.z:8766", for showing to the user. */
    val host: String get() = baseUrl.substringAfter("://")
}

/**
 * Where the pairing lives: this app's private SharedPreferences (only this app can read them, and the manifest keeps
 * them out of backups and device transfers). The token is not stored as text: it is encrypted with an AES-GCM key
 * that is generated in, and never leaves, the Android Keystore, so a copy of the preferences file is useless
 * without this phone.
 */
object PairStore {
    private const val PREFS = "pairing"
    private const val KEY_ALIAS = "dispatch_pairing"
    private const val K_BASE = "base"
    private const val K_TOKEN = "token"
    private const val K_WATCH = "watch"
    private const val K_ALERTED = "alerted"
    private const val K_PERSONA = "persona"
    private const val K_ENDED = "ended"
    private const val K_ADMIN_ALERTED = "admin_alerted"
    private const val K_ASK_ALERTED = "ask_alerted"
    private const val K_ROUTES = "routes"
    private const val K_LAST_ROUTE = "last_route"
    private const val K_COOKIED = "cookied"
    private const val K_UPDATE_ALERTED = "update_alerted"
    private const val K_OWNER_LINE = "owner_line_seen"

    private fun prefs(ctx: Context): SharedPreferences =
        ctx.applicationContext.getSharedPreferences(PREFS, Context.MODE_PRIVATE)

    fun load(ctx: Context): Pairing? {
        val p = prefs(ctx)
        val base = p.getString(K_BASE, null) ?: return null
        val token = open(p.getString(K_TOKEN, null) ?: return null) ?: return null
        return Pairing(base, token)
    }

    /** -> false when the Keystore could not seal the token; nothing is stored in that case. */
    @SuppressLint("ApplySharedPref")   // the pairing must be on disk before the next screen relies on it
    fun save(ctx: Context, pairing: Pairing): Boolean {
        val sealed = seal(pairing.token) ?: return false
        // Everything learnt from the PC before belongs to that pairing, the routes and their pin included.
        return prefs(ctx).edit().putString(K_BASE, pairing.baseUrl).putString(K_TOKEN, sealed).remove(K_ALERTED)
            .remove(K_PERSONA).remove(K_ENDED).remove(K_ADMIN_ALERTED).remove(K_ASK_ALERTED)
            .remove(K_ROUTES).remove(K_LAST_ROUTE).remove(K_COOKIED).commit()
    }

    @SuppressLint("ApplySharedPref")
    fun clear(ctx: Context) {
        prefs(ctx).edit().clear().commit()
        try {
            keyStore().deleteEntry(KEY_ALIAS)
        } catch (e: Exception) {
            // The encrypted token is already gone; a leftover key protects nothing.
        }
    }

    /** Whether the user has turned "Watch for approvals" on. Off until they do. */
    fun watch(ctx: Context): Boolean = prefs(ctx).getBoolean(K_WATCH, false)

    fun setWatch(ctx: Context, on: Boolean) {
        prefs(ctx).edit().putBoolean(K_WATCH, on).apply()
    }

    /** Ids of the tasks the watcher has already raised an alert for and that are still waiting. */
    fun alerted(ctx: Context): Set<String> = prefs(ctx).getStringSet(K_ALERTED, null)?.toSet() ?: emptySet()

    fun setAlerted(ctx: Context, ids: Set<String>) {
        prefs(ctx).edit().putStringSet(K_ALERTED, HashSet(ids)).apply()
    }

    /** The name of the Dispatcher's persona, as the PC last gave it. Null until the PC has said. */
    fun personaName(ctx: Context): String? = prefs(ctx).getString(K_PERSONA, null)

    fun setPersonaName(ctx: Context, name: String) {
        prefs(ctx).edit().putString(K_PERSONA, name).apply()
    }

    /** Ids of this phone's ended tasks the watcher has already seen. Null before its first look. */
    fun ended(ctx: Context): Set<String>? = prefs(ctx).getStringSet(K_ENDED, null)?.toSet()

    fun setEnded(ctx: Context, ids: Set<String>) {
        prefs(ctx).edit().putStringSet(K_ENDED, HashSet(ids)).apply()
    }

    /** Ids of the admin requests the watcher has already raised an alert for and that are still waiting. */
    fun adminAlerted(ctx: Context): Set<String> = prefs(ctx).getStringSet(K_ADMIN_ALERTED, null)?.toSet() ?: emptySet()

    fun setAdminAlerted(ctx: Context, ids: Set<String>) {
        prefs(ctx).edit().putStringSet(K_ADMIN_ALERTED, HashSet(ids)).apply()
    }

    /** Ids of the program requests (an agent asking to use a Windows program) already alerted and still waiting. */
    fun askAlerted(ctx: Context): Set<String> = prefs(ctx).getStringSet(K_ASK_ALERTED, null)?.toSet() ?: emptySet()

    fun setAskAlerted(ctx: Context, ids: Set<String>) {
        prefs(ctx).edit().putStringSet(K_ASK_ALERTED, HashSet(ids)).apply()
    }

    /**
     * The PC's routes and the pin for its home-network certificate, as [Routes.write] wrote them. They are stored
     * only by [Link], and only when they arrived over a route that was itself checked. Null until the PC has listed
     * any, and again after pairing anew or forgetting the PC.
     */
    fun routes(ctx: Context): String? = prefs(ctx).getString(K_ROUTES, null)

    fun setRoutes(ctx: Context, routes: String?) {
        prefs(ctx).edit().apply { if (routes == null) remove(K_ROUTES) else putString(K_ROUTES, routes) }.apply()
    }

    /** The address of the route that worked last, so it is the first of its kind to be tried next time. */
    fun lastRoute(ctx: Context): String? = prefs(ctx).getString(K_LAST_ROUTE, null)

    fun setLastRoute(ctx: Context, url: String) {
        prefs(ctx).edit().putString(K_LAST_ROUTE, url).apply()
    }

    /**
     * The route addresses the WebView was given the token cookie for. Kept so the cookie can be taken away again
     * from every address but the one in use, also from one the PC no longer lists.
     */
    fun cookied(ctx: Context): Set<String> = prefs(ctx).getStringSet(K_COOKIED, null)?.toSet() ?: emptySet()

    fun setCookied(ctx: Context, urls: Set<String>) {
        prefs(ctx).edit().putStringSet(K_COOKIED, HashSet(urls)).apply()
    }

    /** The version code of the newest update the watcher has raised an alert for; 0 before the first. */
    fun updateAlerted(ctx: Context): Long = prefs(ctx).getLong(K_UPDATE_ALERTED, 0)

    fun setUpdateAlerted(ctx: Context, code: Long) {
        prefs(ctx).edit().putLong(K_UPDATE_ALERTED, code).apply()
    }

    /**
     * The time (the PC's clock, seconds) of the newest line an agent addressed to the owner that has been seen:
     * announced by the watcher, or shown by the assistant. Null before the watcher's first look.
     */
    fun ownerLineSeen(ctx: Context): Double? =
        prefs(ctx).getString(K_OWNER_LINE, null)?.toDoubleOrNull()

    fun setOwnerLineSeen(ctx: Context, at: Double) {
        prefs(ctx).edit().putString(K_OWNER_LINE, at.toString()).apply()
    }

    private fun keyStore(): KeyStore = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }

    private fun key(): SecretKey {
        (keyStore().getKey(KEY_ALIAS, null) as? SecretKey)?.let { return it }
        val gen = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore")
        gen.init(
            KeyGenParameterSpec.Builder(KEY_ALIAS, KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT)
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                .setKeySize(256)
                .build()
        )
        return gen.generateKey()
    }

    private fun seal(text: String): String? = try {
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.ENCRYPT_MODE, key())
        val body = cipher.doFinal(text.toByteArray(Charsets.UTF_8))
        Base64.encodeToString(cipher.iv, Base64.NO_WRAP) + "." + Base64.encodeToString(body, Base64.NO_WRAP)
    } catch (e: Exception) {
        null
    }

    /** -> the token, or null when it cannot be decrypted (for example the key was lost); the app then asks to pair again. */
    private fun open(sealed: String): String? = try {
        val iv = Base64.decode(sealed.substringBefore('.'), Base64.NO_WRAP)
        val body = Base64.decode(sealed.substringAfter('.'), Base64.NO_WRAP)
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.DECRYPT_MODE, key(), GCMParameterSpec(128, iv))
        String(cipher.doFinal(body), Charsets.UTF_8)
    } catch (e: Exception) {
        null
    }
}
