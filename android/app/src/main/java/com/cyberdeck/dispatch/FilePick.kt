package com.cyberdeck.dispatch

import java.util.Locale

/**
 * What a page's file box asks for (its `accept`), turned into what Android's file picker can be told. Pure, so it
 * is tested on the PC; opening the picker and handing the choice back is in MainActivity.
 */
object FilePick {
    /** Every kind of file. */
    const val ANY = "*/*"

    private const val MOST = 12     // a page never needs more kinds than this; a longer list is treated as "any"
    private val MIME = Regex("""[a-z0-9][a-z0-9!#$&^_.+-]{0,60}/(?:\*|[a-z0-9][a-z0-9!#$&^_.+-]{0,80})""")

    /**
     * The kinds of file to offer: the page's own list when every entry is a plain MIME type such as `video/` + `*`
     * or `audio/mpeg`, otherwise every kind. A list with a file ending in it (`.mp4`) cannot be narrowed reliably
     * (Android's picker filters by type, not by name), so it also means every kind. Never empty.
     */
    fun types(accept: Array<String>?): List<String> {
        val asked = (accept ?: emptyArray())
            .flatMap { it.split(',') }      // some WebView versions hand the whole attribute over as one entry
            .map { it.trim().lowercase(Locale.ROOT) }
            .filter { it.isNotEmpty() }
            .distinct()
        if (asked.isEmpty() || asked.size > MOST || asked.any { !MIME.matches(it) }) return listOf(ANY)
        return asked
    }
}
