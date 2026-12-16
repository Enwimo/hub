package com.icons8.hub.mobile.proxy

import java.io.File
import java.io.RandomAccessFile
import java.nio.file.Files
import javax.crypto.KeyGenerator
import org.json.JSONArray
import org.json.JSONObject
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * The keeper of the hub's stream (spec d3626933 §2.2): what a page following it gets — the kept generation, then the
 * live frames — and when it wants a connection; by the cases iOS checks too (mobile/test/kept-stream.json), and the
 * disk's failures: a frame read back broken, a disk that refuses, a write after the keeper stopped.
 */
class KeptStreamTest {
    private val dir: File = Files.createTempDirectory("hub-kept").toFile()
    private val key = KeyGenerator.getInstance("AES").apply { init(256) }.generateKey()
    private var clock = 0L

    @After fun clean() { dir.deleteRecursively() }

    private fun f(event: String, data: String) = FrameStore.Frame(event, data.toByteArray())

    /** What the page got so far, each [event, data], ["end"] for its end. */
    private fun drain(p: KeptStream.Follower): List<List<String>> {
        val out = mutableListOf<List<String>>()
        val sse = SseFrames()
        while (true) {
            val b = p.next(0)
            if (b === KeptStream.QUIET) break
            if (b === KeptStream.END) { out += listOf("end"); break }
            for (x in sse.feed(b as ByteArray)) out += listOf(x.event, String(x.data))
        }
        return out
    }

    @Test fun theSharedCases() {
        val file = listOf("../../test/kept-stream.json", "../test/kept-stream.json").map { File(it) }.first { it.exists() }
        val steps = JSONObject(file.readText()).getJSONArray("steps")
        val k = KeptStream(FrameStore(dir, key)) { clock }
        val pages = mutableMapOf<String, KeptStream.Follower>()
        for (i in 0 until steps.length()) {
            val st = steps.getJSONObject(i)
            val what = "step ${i + 1}: $st"
            when (st.getString("do")) {
                "up" -> k.up(f(st.getString("event"), st.getString("data")))
                "down" -> k.down()
                "follow" -> {
                    val p = k.follow(st.getBoolean("fresh"))
                    if (st.has("want") && st.isNull("want")) assertNull(what, p) else pages[st.getString("who")] = p!!
                }
                "drain" -> {
                    val want = st.getJSONArray("want").let { a -> (0 until a.length()).map { j -> a.getJSONArray(j).let { x -> (0 until x.length()).map(x::getString) } } }
                    assertEquals(what, want, drain(pages.getValue(st.getString("who"))))
                }
                "leave" -> k.leave(pages.getValue(st.getString("who")))
                "wanted" -> assertEquals(what, st.getBoolean("want"), k.wanted())
                "new" -> assertEquals(what, st.getBoolean("want"), k.takeNew())
                "clock" -> clock += st.getLong("ms")
                "disable" -> k.disable()
                else -> throw AssertionError("unknown step $what")
            }
        }
    }

    @Test fun aFrameReadBackBrokenIsNotLiveAndANewConnectionIsAskedFor() {
        val k = KeptStream(FrameStore(dir, key)) { clock }
        k.up(f("snapshot", "S"))
        k.up(f("patch", "p1"))
        k.up(f("patch", "p2"))
        val patches = dir.listFiles()!!.first { it.name.startsWith("gen-") }.resolve("patches")
        RandomAccessFile(patches, "rw").use {   // the last patch's last byte
            it.seek(it.length() - 1)
            val b = it.read()
            it.seek(it.length() - 1)
            it.write(b.inv())
        }
        val p = k.follow(false)!!
        assertEquals(listOf(listOf("kept", "{\"gen\":1}"), listOf("kept-snapshot", "S"), listOf("kept-patch", "p1"),
            listOf("kept-end", "{\"live\":false}")), drain(p))
        assertTrue("a new connection heals it", k.takeNew())
        k.up(f("patch", "p3"))
        assertEquals("no patch on top of a state it does not have", emptyList<List<String>>(), drain(p))
        k.up(f("snapshot", "S2"))
        assertEquals(listOf(listOf("snapshot", "S2")), drain(p))
    }

    @Test fun aDiskThatRefusesKeepsTheLiveStreamAndAsksANewConnectionAtMostOnceAMinute() {
        val blocked = File(dir, "blocked").apply { writeText("a file where the folder would be") }
        val k = KeptStream(FrameStore(File(blocked, "stream"), key)) { clock }
        val a = k.follow(false)!!
        drain(a)
        k.up(f("snapshot", "S"))
        k.up(f("patch", "p1"))
        assertEquals(listOf(listOf("snapshot", "S"), listOf("patch", "p1")), drain(a))   // the page lives on
        assertFalse("a new connection would be refused too", k.takeNew())
        val b = k.follow(false)!!
        assertEquals(listOf(listOf("kept", "{\"gen\":0}"), listOf("kept-end", "{\"live\":false}")), drain(b))
        assertTrue("a page that came gets a snapshot", k.takeNew())
        k.follow(false)
        assertFalse("not again within a minute", k.takeNew())
        clock += KeptStream.BROKEN_AGAIN_MS
        assertTrue("a page still waiting for a snapshot gets one when the minute is up", k.takeNew())
        assertFalse(k.takeNew())
    }

    @Test fun nothingIsWrittenOnceStopped() {
        val k = KeptStream(FrameStore(dir, key)) { clock }
        val p = k.follow(false)!!
        k.stop()
        dir.deleteRecursively()   // the sign-out's wipe
        k.up(f("snapshot", "late"))
        k.up(f("patch", "late"))
        assertFalse("a late frame makes no folder again", dir.exists())
        assertEquals(listOf(listOf("kept", "{\"gen\":0}"), listOf("kept-end", "{\"live\":false}"), listOf("end")), drain(p))
        assertNull(k.follow(false))
        assertFalse(k.wanted())
    }
}
