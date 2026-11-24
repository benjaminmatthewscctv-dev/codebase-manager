package com.cyberdeck.dispatch

import org.junit.Assert.assertEquals
import org.junit.Test

class FilePickTest {
    private val any = listOf(FilePick.ANY)

    @Test
    fun thePagesOwnKindsAreOffered() {
        // Studio's "Upload a file as a take" asks for exactly this
        assertEquals(listOf("video/*", "audio/*"), FilePick.types(arrayOf("video/*", "audio/*")))
        assertEquals(listOf("audio/mpeg"), FilePick.types(arrayOf("audio/mpeg")))
        assertEquals(listOf("application/vnd.ms-excel", "image/svg+xml"), FilePick.types(arrayOf("application/vnd.ms-excel", "image/svg+xml")))
    }

    @Test
    fun oneEntryHoldingTheWholeListIsSplit() {
        assertEquals(listOf("video/*", "audio/*"), FilePick.types(arrayOf("video/*,audio/*")))
        assertEquals(listOf("video/*", "audio/*"), FilePick.types(arrayOf(" Video/* , AUDIO/* ", "")))
    }

    @Test
    fun aKindNamedTwiceIsOfferedOnce() {
        assertEquals(listOf("video/*", "audio/*"), FilePick.types(arrayOf("video/*", "audio/*", "VIDEO/*")))
    }

    @Test
    fun noListMeansEveryKind() {
        assertEquals(any, FilePick.types(null))
        assertEquals(any, FilePick.types(emptyArray()))
        assertEquals(any, FilePick.types(arrayOf("", " ", ",")))
    }

    @Test
    fun aListThatCannotBeNarrowedMeansEveryKind() {
        assertEquals(any, FilePick.types(arrayOf(".mp4")))
        assertEquals(any, FilePick.types(arrayOf("video/*", ".mov")))
        assertEquals(any, FilePick.types(arrayOf("*/*")))
        assertEquals(any, FilePick.types(arrayOf("video")))
        assertEquals(any, FilePick.types(arrayOf("video/")))
        assertEquals(any, FilePick.types(arrayOf("video/* audio/*")))
        assertEquals(any, FilePick.types(arrayOf("video/*;codecs=avc1")))
        assertEquals(any, FilePick.types(arrayOf("vidéo/*")))
        assertEquals(any, FilePick.types(Array(13) { "x/y$it" }))
    }
}
