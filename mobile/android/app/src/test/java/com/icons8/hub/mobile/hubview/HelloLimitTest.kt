package com.icons8.hub.mobile.hubview

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

/** The hello's limit beside a page from the phone — the same cases as HubKit's HelloLimitTests. */
class HelloLimitTest {
    @Test
    fun aHubThatNeverAnswersIsSaidOutOfReach() {
        assertEquals("unreachable", HelloLimit().due(covering = true, failed = false, seen = false))
    }

    @Test
    fun anEarlyFailureIsSaidWithItsReason() {
        val l = HelloLimit()
        l.failedEarly("offline")
        assertEquals("offline", l.due(covering = true, failed = false, seen = false))
    }

    @Test
    fun aFailureSaidAlreadyOrAPageShownStays() {
        assertNull(HelloLimit().due(covering = true, failed = true, seen = false))
        assertNull(HelloLimit().due(covering = false, failed = false, seen = true))
        assertNull("a screen on its way out", HelloLimit().due(covering = false, failed = false, seen = false))
    }

    /** "Try again" before the hello was in: the page's new wait is not cut by the first hello's limit. */
    @Test
    fun aPageStartedAgainIsNotCut() {
        val l = HelloLimit()
        l.retried()
        assertNull(l.due(covering = true, failed = false, seen = false))
    }

    /** A blip failed the hello, the hello asked again was answered: a big hub's state takes its own longer limit. */
    @Test
    fun aHubThatAnsweredAHelloAskedAgainIsNotCut() {
        val l = HelloLimit()
        l.failedEarly("channel")
        l.heard()
        assertNull(l.due(covering = true, failed = false, seen = false))
    }

    /** The page was on the screen, then covered again (its process brought back): its own wait, not the hello's. */
    @Test
    fun aPageSeenOnceAndCoveredAgainIsNotCut() {
        assertNull(HelloLimit().due(covering = true, failed = false, seen = true))
    }
}
