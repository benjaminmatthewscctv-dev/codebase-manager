package com.cyberdeck.dispatch

import android.content.Context
import android.content.pm.PackageManager
import android.hardware.biometrics.BiometricManager
import android.os.Build
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyPermanentlyInvalidatedException
import android.security.keystore.KeyProperties
import android.util.Base64
import org.json.JSONObject
import java.security.InvalidAlgorithmParameterException
import java.security.KeyPairGenerator
import java.security.KeyStore
import java.security.PrivateKey
import java.security.Signature
import java.security.spec.ECGenParameterSpec

/**
 * This phone's key for approving administrator commands on the PC.
 *
 * It is an EC P-256 signing key made inside the Android Keystore (in StrongBox when the phone has one). The private
 * half never leaves that hardware and cannot be read out, by this app or anything else; it is not in any backup.
 * Every single signature needs a fresh fingerprint (or another biometric Android rates as strong): the hardware
 * itself refuses otherwise, whatever this app's code does. Adding or removing a fingerprint on the phone ends the
 * key for good; a new one then has to be set up and enrolled at the PC.
 *
 * The PC learns only the public half, and trusts it only after you have typed the key's number at the PC.
 *
 * Keystore calls can take a moment (they talk to the secure hardware): call from a worker thread where it matters.
 */
object AdminKey {
    const val ALIAS = "dispatch-admin-approve"

    /** Whether this phone can approve by fingerprint at all, and if not, why. */
    enum class Support(val why: Int) {
        READY(0),
        OLD_ANDROID(R.string.adminkey_why_old),
        NO_SENSOR(R.string.adminkey_why_no_sensor),
        NONE_ENROLLED(R.string.adminkey_why_none_enrolled),
        UNAVAILABLE(R.string.adminkey_why_unavailable),
        NEEDS_UPDATE(R.string.adminkey_why_update),
    }

    enum class Created { OK, NONE_ENROLLED, FAILED }

    /** What [signer] found. Ready carries a signature that works once, and only after a fingerprint. */
    sealed class Signer {
        class Ready(val signature: Signature) : Signer()
        object Missing : Signer()
        object Invalidated : Signer()
        object Failed : Signer()
    }

    fun support(ctx: Context): Support = when {
        // The system's own fingerprint dialog, which a key can be tied to, arrived with Android 9.
        Build.VERSION.SDK_INT < Build.VERSION_CODES.P -> Support.OLD_ANDROID
        Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q -> ask(ctx)
        // Android 9 cannot be asked whether a fingerprint is set up; making the key, or the dialog, says so instead.
        ctx.packageManager.hasSystemFeature(PackageManager.FEATURE_FINGERPRINT) -> Support.READY
        else -> Support.NO_SENSOR
    }

    private fun ask(ctx: Context): Support {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.Q) return Support.UNAVAILABLE
        val manager = ctx.getSystemService(BiometricManager::class.java) ?: return Support.NO_SENSOR
        val answer = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            manager.canAuthenticate(BiometricManager.Authenticators.BIOMETRIC_STRONG)
        } else {
            @Suppress("DEPRECATION")
            manager.canAuthenticate()
        }
        return when (answer) {
            BiometricManager.BIOMETRIC_SUCCESS -> Support.READY
            BiometricManager.BIOMETRIC_ERROR_NONE_ENROLLED -> Support.NONE_ENROLLED
            BiometricManager.BIOMETRIC_ERROR_NO_HARDWARE -> Support.NO_SENSOR
            BiometricManager.BIOMETRIC_ERROR_SECURITY_UPDATE_REQUIRED -> Support.NEEDS_UPDATE
            else -> Support.UNAVAILABLE
        }
    }

    /** The reason in plain words; empty when the phone is ready. */
    fun why(ctx: Context, support: Support): String = if (support == Support.READY) "" else ctx.getString(support.why)

    /** The public half as X.509 SubjectPublicKeyInfo bytes, or null when this phone has no key. */
    fun spki(): ByteArray? = try {
        store().getCertificate(ALIAS)?.publicKey?.encoded
    } catch (e: Exception) {
        null
    }

    fun has(): Boolean = spki() != null

    /** The key's number, 1234-5678-9012-3456: what you compare with, and type at, the PC. */
    fun code(): String? = spki()?.let { AdminRequest.code(it) }

    /** The public half as the PC wants it for POST /api/elevate/enrol. */
    fun publicKey(): String? = spki()?.let { Base64.encodeToString(it, Base64.NO_WRAP) }

    /** What CBMNative.adminInfo() tells the page. */
    fun describe(ctx: Context): JSONObject {
        val support = support(ctx)
        val code = code()
        return JSONObject()
            .put("supported", support == Support.READY)
            .put("why", why(ctx, support))
            .put("has_key", code != null)
            .put("code", code ?: JSONObject.NULL)
    }

    /**
     * Make the key, replacing any there was. Making it asks nothing of you; using it will. In StrongBox (a separate
     * security chip) when the phone has one and it will hold such a key, otherwise in the phone's ordinary secure
     * hardware.
     */
    fun create(ctx: Context): Created {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.P) return Created.FAILED
        delete()
        if (ctx.packageManager.hasSystemFeature(PackageManager.FEATURE_STRONGBOX_KEYSTORE)) {
            try {
                generate(strongBox = true)
                if (has()) return Created.OK
            } catch (e: Exception) {
                // StrongBox is absent after all, or will not hold a key of this kind: the ordinary hardware will.
            }
            delete()
        }
        return try {
            generate(strongBox = false)
            if (has()) Created.OK else Created.FAILED
        } catch (e: InvalidAlgorithmParameterException) {
            // Android refuses to make a fingerprint-only key while no fingerprint is set up, and says so this way.
            if (e.cause is IllegalStateException) Created.NONE_ENROLLED else Created.FAILED
        } catch (e: Exception) {
            Created.FAILED
        }
    }

    private fun generate(strongBox: Boolean) {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.P) throw UnsupportedOperationException()
        val spec = KeyGenParameterSpec.Builder(ALIAS, KeyProperties.PURPOSE_SIGN)
            .setAlgorithmParameterSpec(ECGenParameterSpec("secp256r1"))
            .setDigests(KeyProperties.DIGEST_SHA256)
            .setUserAuthenticationRequired(true)
            .setInvalidatedByBiometricEnrollment(true)
        // A fingerprint for every use: a timeout of 0 (or -1 before Android 11) means no signature rides on an
        // earlier unlock, and the phone's PIN or pattern does not count.
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            spec.setUserAuthenticationParameters(0, KeyProperties.AUTH_BIOMETRIC_STRONG)
        } else {
            @Suppress("DEPRECATION")
            spec.setUserAuthenticationValidityDurationSeconds(-1)
        }
        if (strongBox) spec.setIsStrongBoxBacked(true)
        val generator = KeyPairGenerator.getInstance(KeyProperties.KEY_ALGORITHM_EC, STORE)
        generator.initialize(spec.build())
        generator.generateKeyPair()
    }

    /** -> true when this phone holds no key afterwards. The PC goes on trusting it until it is revoked there. */
    fun delete(): Boolean {
        try {
            store().deleteEntry(ALIAS)
        } catch (e: Exception) {
            // has() below says whether it is gone.
        }
        return !has()
    }

    /**
     * A signature set up with the key, for the system's fingerprint dialog to unlock (BiometricPrompt.CryptoObject).
     * It cannot sign anything until then. A key that a change of fingerprints has ended is deleted here.
     */
    fun signer(): Signer = try {
        val key = store().getKey(ALIAS, null) as? PrivateKey
        if (key == null) {
            Signer.Missing
        } else {
            val signature = Signature.getInstance("SHA256withECDSA")
            signature.initSign(key)
            Signer.Ready(signature)
        }
    } catch (e: Exception) {
        if (invalidated(e)) {
            delete()
            Signer.Invalidated
        } else {
            Signer.Failed
        }
    }

    private fun invalidated(e: Throwable): Boolean {
        var t: Throwable? = e
        for (depth in 0 until 4) {
            if (t == null) return false
            if (t is KeyPermanentlyInvalidatedException) return true
            t = t.cause
        }
        return false
    }

    /**
     * Sign the request's text, byte for byte as the PC sent it, with a signature the fingerprint dialog has just
     * unlocked. -> the DER signature in base64 (no line breaks), or null when the hardware would not sign.
     */
    fun sign(unlocked: Signature, signed: String): String? = try {
        unlocked.update(signed.toByteArray(Charsets.UTF_8))
        Base64.encodeToString(unlocked.sign(), Base64.NO_WRAP)
    } catch (e: Exception) {
        null
    }

    private const val STORE = "AndroidKeyStore"

    private fun store(): KeyStore = KeyStore.getInstance(STORE).apply { load(null) }
}
