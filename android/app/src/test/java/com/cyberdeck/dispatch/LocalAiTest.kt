package com.cyberdeck.dispatch

import dev.pocketai.engine.DeviceProfile
import dev.pocketai.engine.Engine
import dev.pocketai.engine.Utf8Buffer
import dev.pocketai.engine.withoutThinking
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

/** The parts of the Offline screen that need no phone: the list of models used before, and the engine's text handling. */
class LocalAiTest {
    private fun entry(n: Int) = LocalAiList.Entry("content://docs/$n", "model-$n.gguf", n * 1000L)

    @Test
    fun listSurvivesBeingStored() {
        val list = listOf(entry(1), entry(2))
        assertEquals(list, LocalAiList.parse(LocalAiList.format(list)))
    }

    @Test
    fun nothingStoredIsAnEmptyList() {
        assertEquals(emptyList<LocalAiList.Entry>(), LocalAiList.parse(null))
        assertEquals(emptyList<LocalAiList.Entry>(), LocalAiList.parse(""))
    }

    @Test
    fun brokenLinesAreLeftOut() {
        val stored = "content://a\t12\tgood.gguf\nno tabs here\ncontent://b\tnot-a-number\tbad.gguf\n\t5\tno-address.gguf"
        assertEquals(listOf(LocalAiList.Entry("content://a", "good.gguf", 12)), LocalAiList.parse(stored))
    }

    @Test
    fun aNameWithTabsOrLineEndsCannotBreakTheList() {
        val odd = LocalAiList.Entry("content://a", "my\tmodel\nv2.gguf", 7)
        assertEquals(listOf(LocalAiList.Entry("content://a", "my model v2.gguf", 7)), LocalAiList.parse(LocalAiList.format(listOf(odd))))
    }

    @Test
    fun aNameMayHoldTabSeparatedLookingText() {
        // Only the first two tabs separate fields; the name is whatever follows.
        assertEquals(listOf(LocalAiList.Entry("content://a", "a b", 1)), LocalAiList.parse("content://a\t1\ta b"))
    }

    @Test
    fun theNewestComesFirstAndAFileIsListedOnce() {
        val list = LocalAiList.add(listOf(entry(1), entry(2)), entry(2).copy(name = "renamed.gguf"))
        assertEquals(listOf("content://docs/2", "content://docs/1"), list.map { it.uri })
        assertEquals("renamed.gguf", list[0].name)
    }

    @Test
    fun theListStopsAtItsLimit() {
        var list = emptyList<LocalAiList.Entry>()
        for (n in 1..(LocalAiList.MAX + 3)) list = LocalAiList.add(list, entry(n))
        assertEquals(LocalAiList.MAX, list.size)
        assertEquals("content://docs/${LocalAiList.MAX + 3}", list[0].uri)
    }

    // ------------------------------------------------------------------ the engine's text handling

    @Test
    fun aCharacterSplitAcrossTokensComesOutWhole() {
        val bytes = "né 日本 😀".toByteArray(Charsets.UTF_8)
        for (cut in 1 until bytes.size) {
            val buffer = Utf8Buffer()
            val out = buffer.push(bytes.copyOfRange(0, cut)) + buffer.push(bytes.copyOfRange(cut, bytes.size))
            assertEquals("cut at $cut", "né 日本 😀", out)
        }
    }

    @Test
    fun oneByteAtATimeStillComesOutWhole() {
        val buffer = Utf8Buffer()
        val out = StringBuilder()
        for (b in "😀é".toByteArray(Charsets.UTF_8)) out.append(buffer.push(byteArrayOf(b)))
        assertEquals("😀é", out.toString())
    }

    @Test
    fun thinkingIsNotShown() {
        assertEquals("Paris.", withoutThinking("<think>\nThe capital of France...\n</think>\n\nParis."))
        assertEquals("Paris.", withoutThinking("\n<think></think>Paris."))
        assertNull("still thinking", withoutThinking("<think>\nThe capital of"))
        assertEquals("Plain answer.", withoutThinking("Plain answer."))
        assertEquals("", withoutThinking(""))
    }

    // ------------------------------------------------------------------ whether a model fits in memory

    private val gb = 1_000_000_000L

    @Test
    fun aModelWellUnderHalfThePhonesMemoryFits() {
        // The Fold 7 as measured: 11.4 GB in all, 3.5 GB free before Android closes cached apps. A 4.1 GB model ran well.
        assertEquals(true, Engine.fitsInMemory(4_108_916_992L, 3_500_000_000L, 11_369_248_000L))
        assertEquals(true, Engine.fitsInMemory(1_117_320_512L, 3_500_000_000L, 11_369_248_000L))
    }

    @Test
    fun aModelLargerThanMemoryIsRunFromStorage() {
        // The 9 GB model that filled the Fold's memory and swap when it was loaded the ordinary way.
        assertEquals(false, Engine.fitsInMemory(8_988_109_952L, 6_000_000_000L, 11_369_248_000L))
    }

    @Test
    fun moreFreeMemoryThanHalfIsCountedInFull() {
        assertEquals(true, Engine.fitsInMemory(6 * gb, 8 * gb, 12 * gb))
        assertEquals(false, Engine.fitsInMemory(7 * gb, 8 * gb, 12 * gb))
    }

    @Test
    fun onASmallPhoneAMidSizedModelIsRunFromStorage() {
        // The Armor 8 Pro: 5.8 GB in all, about 4.1 GB free.
        assertEquals(true, Engine.fitsInMemory(1_117_320_512L, 4_100_000_000L, 5_800_000_000L))
        assertEquals(false, Engine.fitsInMemory(4_108_916_992L, 4_100_000_000L, 5_800_000_000L))
    }

    // ------------------------------------------------------------------ the settings for each phone

    @Test
    fun theFoldUsesSixThreadsUnpinned() {
        val p = DeviceProfile.choose("SM8750 qcom sun", "SM-F966U", "samsung SM-F966U", List(8) { 3_532_800L })
        assertEquals(6, p.threads)
        assertEquals(0L, p.cpuMask)
    }

    @Test
    fun theArmorUsesItsFourFastCores() {
        val p = DeviceProfile.choose(" mt6771 k71v1_64_bsp", "Armor 8 Pro", "Ulefone Armor 8 Pro", List(4) { 1_989_000L } + List(4) { 1_989_000L })
        assertEquals(4, p.threads)
        assertEquals(0xF0L, p.cpuMask)
    }

    @Test
    fun anUnknownPhoneUsesTheCoresAboveItsSlowest() {
        val freq = List(4) { 1_800_000L } + List(3) { 2_400_000L } + listOf(3_000_000L)
        val p = DeviceProfile.choose("other", "X", "Some Phone", freq)
        assertEquals(4, p.threads)
        assertEquals(0xF0L, p.cpuMask)
        assertEquals("Some Phone", p.name)
    }

    @Test
    fun anUnknownPhoneWithEqualCoresIsLeftUnpinned() {
        val p = DeviceProfile.choose("other", "X", "Some Phone", List(8) { 2_000_000L })
        assertEquals(6, p.threads)
        assertEquals(0L, p.cpuMask)
    }

    @Test
    fun unreadableCoreSpeedsStillGiveAUsableProfile() {
        val p = DeviceProfile.choose("other", "X", "Some Phone", List(4) { 0L })
        assertEquals(2, p.threads)
        assertEquals(0L, p.cpuMask)
    }
}
