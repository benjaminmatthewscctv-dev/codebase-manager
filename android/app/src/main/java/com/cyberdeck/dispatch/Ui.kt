package com.cyberdeck.dispatch

import android.app.Activity
import android.os.Build
import android.view.View
import android.view.WindowInsets

/**
 * Android 15+ draws every app edge to edge. Pad the root view by the system bars, the display cutout and the
 * on-screen keyboard so nothing sits underneath them; onKeyboard hears when the keyboard opens or closes.
 *
 * Android sends the insets several times while the keyboard slides in or out. The padding is only set when it
 * differs, and onKeyboard is only told when the keyboard really changed between open and closed, so the views under
 * the root are laid out once per change. That matters for a WebView with a text box in it: every extra resize is a
 * chance for the page to redraw and drop the box the user is typing in.
 */
fun Activity.fitSystemBars(root: View, onKeyboard: ((Boolean) -> Unit)? = null) {
    val left = root.paddingLeft
    val top = root.paddingTop
    val right = root.paddingRight
    val bottom = root.paddingBottom
    if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
        @Suppress("DEPRECATION")
        window.setDecorFitsSystemWindows(false)
        var keyboardOpen = false
        root.setOnApplyWindowInsetsListener { v, insets ->
            val i = insets.getInsets(
                WindowInsets.Type.systemBars() or WindowInsets.Type.displayCutout() or WindowInsets.Type.ime()
            )
            val l = left + i.left
            val t = top + i.top
            val r = right + i.right
            val b = bottom + i.bottom
            if (v.paddingLeft != l || v.paddingTop != t || v.paddingRight != r || v.paddingBottom != b) {
                v.setPadding(l, t, r, b)
            }
            // "Open" means the keyboard takes room at the bottom of the screen; a floating keyboard takes none.
            val open = insets.isVisible(WindowInsets.Type.ime()) &&
                insets.getInsets(WindowInsets.Type.ime()).bottom > insets.getInsets(WindowInsets.Type.systemBars()).bottom
            if (open != keyboardOpen) {
                keyboardOpen = open
                onKeyboard?.invoke(open)
            }
            WindowInsets.CONSUMED
        }
    }
    // Before Android 11 the window is not edge to edge and adjustResize already keeps the layout clear of the keyboard.
}
