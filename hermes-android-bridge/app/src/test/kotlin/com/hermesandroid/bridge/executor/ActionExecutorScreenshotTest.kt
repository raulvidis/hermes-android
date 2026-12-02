package com.hermesandroid.bridge.executor

import com.hermesandroid.bridge.bridgeTest
import com.hermesandroid.bridge.service.BridgeAccessibilityService
import io.mockk.every
import io.mockk.mockk
import io.mockk.mockkObject
import io.mockk.unmockkAll
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

/**
 * Characterization tests for [ActionExecutor.takeScreenshot], captured before
 * the executor split.
 *
 * The pre-Android-11 guard (SDK < 30) is not covered here: no API-28
 * Robolectric jar is cached in this environment and network access is
 * unavailable. It is a four-line guard that moves verbatim.
 */
@RunWith(RobolectricTestRunner::class)
@Config(sdk = [33])
class ActionExecutorScreenshotTest {

    @Before
    fun setup() {
        mockkObject(BridgeAccessibilityService.Companion)
    }

    @After
    fun tearDown() {
        unmockkAll()
    }

    @Test
    fun `takeScreenshot fails without the accessibility service`() = bridgeTest {
        every { BridgeAccessibilityService.instance } returns null

        val result = ActionExecutor.takeScreenshot()

        assertFalse(result.success)
        assertEquals("Accessibility service not running", result.message)
    }

    @Test
    fun `takeScreenshot times out when the platform never calls back`() = bridgeTest {
        // Finding #19: a callback that never fires must not hang the
        // coroutine (and the relay pending request) forever. Under runTest
        // the 15 s timeout elapses in virtual time, so this answers
        // immediately instead of hanging a real 15 s.
        val mockService = mockk<BridgeAccessibilityService>(relaxed = true)
        every { BridgeAccessibilityService.instance } returns mockService
        every {
            mockService.takeScreenshot(any(), any(), any())
        } answers { /* never invokes the callback */ }

        val result = ActionExecutor.takeScreenshot()

        assertFalse(result.success)
        assertTrue(
            "unexpected message: ${result.message}",
            result.message.startsWith("Screenshot timed out"),
        )
    }
}
