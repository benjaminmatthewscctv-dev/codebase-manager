package com.cyberdeck.dispatch

import android.app.Activity
import android.content.Intent
import android.os.Bundle

/**
 * Where text shared to the app arrives. It shows nothing: it hands the text to the pairing screen (before the
 * app is paired) or to the main screen (after), and is gone.
 *
 * The share used to arrive at MainActivity itself. Before pairing, MainActivity passes it on and closes, which
 * leaves a task that Android remembers as "started by a share to MainActivity". A second share is the same
 * launch as far as Android can tell (the text is not compared), so it brought that task forward and delivered
 * nothing: a new pairing link, shared after the first one had expired, never reached the field. This screen
 * lives in a task of its own that ends with it, so every share is a fresh launch, and what it starts is the
 * screen that is on top (both are singleTop), which does take the new text.
 */
class ShareActivity : Activity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val forward = if (PairStore.load(this) == null) {
            PairActivity.intentFor(this, intent)
        } else {
            Intent(this, MainActivity::class.java).apply {
                PairActivity.sharedText(intent?.action, intent?.getStringExtra(Intent.EXTRA_TEXT))?.let {
                    action = Intent.ACTION_SEND
                    type = "text/plain"
                    putExtra(Intent.EXTRA_TEXT, it)
                }
            }
        }
        startActivity(forward.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
        finish()
    }
}
