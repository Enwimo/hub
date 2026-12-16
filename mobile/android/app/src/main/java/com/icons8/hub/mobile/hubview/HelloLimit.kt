package com.icons8.hub.mobile.hubview

/**
 * The hello's time limit beside a page from the phone (a hub whose page the phone keeps starts it at once, its hello
 * beside). A hub that takes the connection and never answers would keep the window's skeleton for the state's whole
 * limit; the hello's own limit says it out of reach sooner (the owner, 16.12). Only while that is what it is: the screen
 * still covers the page and never went from it, nothing said a failure already, and no hello asked again after an early
 * failure was answered (a hub that answers is slow, not out: its state has its own longer limit).
 */
class HelloLimit {
    /** why the hello failed early: said at the limit instead of "unreachable" */
    var why: String? = null
        private set

    fun failedEarly(reason: String) { why = reason }

    /** A hello asked again after an early failure was answered: the hub is there. */
    fun heard() { off = true }

    /** "Try again" started the page anew before the hello was in: a new wait, the limit does not judge it. */
    fun retried() { off = true }

    private var off = false

    /** At the limit: the reason the window says, or null — the limit says nothing. `seen`: the page was on the screen. */
    fun due(covering: Boolean, failed: Boolean, seen: Boolean): String? =
        if (off || seen || !covering || failed) null else why ?: "unreachable"
}
