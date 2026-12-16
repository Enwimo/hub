package com.icons8.hub.mobile.proxy

import java.io.IOException
import java.util.concurrent.atomic.AtomicBoolean
import okhttp3.MediaType.Companion.toMediaTypeOrNull
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import okhttp3.Response

/**
 * The outbox's words sent again (spec d3626933 §2.4): when the hub answers anything (the window's first request, any
 * later one) and something may wait, what waits goes now — the same bytes, the same client_id, one at a time in the
 * order written; a try the hub does not take (no answer, 5xx, 408, 429) ends the pass, the next answer of the hub starts
 * another. Nothing here reads a body: the status decides (Outbox.settle).
 */
class OutboxSend(
    private val outbox: Outbox,
    private val hubWeb: String,
    /** a request to the hub over the window's channel (the service's way or the home one) */
    private val execute: (Request) -> Response,
    /** where a pass runs (the proxy's pool) */
    private val run: (Runnable) -> Unit,
    /** a kick later, after this many ms (the end of the pause) */
    private val after: (Long, Runnable) -> Unit,
    private val clock: () -> Long = System::currentTimeMillis,
) {
    private val busy = AtomicBoolean()
    private val planned = AtomicBoolean()   // a kick at the end of the pause is set
    @Volatile private var maybe = true   // something may wait (unknown at the start: the entries of an earlier run)
    @Volatile private var notBefore = 0L   // after a pass the hub did not take: the next one waits PAUSE_MS (it answers
                                           // every request of the page meanwhile, each would start one)

    /** An entry stays waiting: the next kick() sends it. */
    fun waiting() {
        maybe = true
    }

    /** The hub answered: what waits goes, unless nothing may wait or a pass is on its way. In the pause after a pass
     *  the hub did not take, it goes at the pause's end (a quiet page asks the hub nothing more that would start it). */
    fun kick() {
        if (!maybe) return
        val wait = notBefore - clock()
        if (wait > 0) {
            if (planned.compareAndSet(false, true)) after(wait, Runnable { planned.set(false); kick() })
            return
        }
        if (!busy.compareAndSet(false, true)) return
        run(Runnable { try { pass() } finally { busy.set(false) } })
    }

    /** One pass: -> true when everything due went and the hub took it (tests). */
    fun pass(): Boolean {
        maybe = false
        for (e in outbox.due()) {
            val (code, body) = try {
                execute(request(e)).use { r -> r.code to answerOf(r) }
            } catch (x: IOException) {
                return later()
            }
            outbox.settle(e.id, code, body)
            if (code >= 500 || code == 408 || code == 429) return later()   // the hub does not take it now: later, in order
        }
        return true
    }

    private fun later(): Boolean {
        maybe = true
        notBefore = clock() + PAUSE_MS
        return false
    }

    private fun request(e: Outbox.Entry): Request = Request.Builder().url(hubWeb + e.target)
        .header("Content-Type", e.type).header("X-Hub", "1").header(Outbox.HEADER, e.id.removePrefix(Outbox.PREFIX + "."))
        .post(e.body.toRequestBody(e.type.toMediaTypeOrNull())).build()

    companion object {
        /** What of an answer is kept for the page (a send's answer is a few hundred bytes). */
        const val ANSWER_MAX = 1 shl 20
        /** The pause after a pass the hub did not take. */
        const val PAUSE_MS = 3000L

        /** The answer's body when it fits ANSWER_MAX, else none. */
        fun answerOf(r: Response): ByteArray = r.body.source().let {
            it.request(ANSWER_MAX + 1L)
            if (it.buffer.size > ANSWER_MAX) ByteArray(0) else r.body.bytes()
        }
    }
}
