package com.hermesandroid.bridge.executor

import android.content.Intent
import com.hermesandroid.bridge.service.BridgeAccessibilityService
import io.mockk.every
import io.mockk.mockk
import io.mockk.mockkObject
import io.mockk.slot
import io.mockk.unmockkAll
import io.mockk.verify
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [33])
class ActionExecutorOpenUrlTest {

    private lateinit var mockService: BridgeAccessibilityService

    @Before
    fun setup() {
        mockService = mockk(relaxed = true)
        mockkObject(BridgeAccessibilityService.Companion)
        every { BridgeAccessibilityService.instance } returns mockService
    }

    @After
    fun tearDown() {
        unmockkAll()
    }

    private companion object {
        const val TIKTOK_PACKAGE = "com.zhiliaoapp.musically"
        const val VIDEO = "https://www.tiktok.com/@benjaminspowell/video/7719516710021238037"
        const val SHORT = "https://vm.tiktok.com/ZMabc123/"
    }

    @Test
    fun `allowed TikTok links open a VIEW intent pinned to the TikTok app`() {
        for (url in listOf(VIDEO, SHORT)) {
            val captured = slot<Intent>()
            every { mockService.startActivity(capture(captured)) } returns Unit

            val result = ActionExecutor.openUrl(url)

            assertTrue("expected success for $url — got: ${result.message}", result.success)
            val intent = captured.captured
            assertEquals(Intent.ACTION_VIEW, intent.action)
            assertEquals(url, intent.dataString)
            assertEquals(TIKTOK_PACKAGE, intent.`package`)
            assertTrue(intent.flags and Intent.FLAG_ACTIVITY_NEW_TASK != 0)
        }
    }

    @Test
    fun `any other URL is rejected before startActivity`() {
        val blocked = listOf(
            "https://evil.com/",
            "http://www.tiktok.com/@x/video/1",
            "https://www.tiktok.com.evil.com/@x/video/1",
            "https://www.tiktok.com@evil.com/@x/video/1",
            "https://vt.tiktok.com/abc",
            "https://m.tiktok.com/@x/video/1",
            "https://www.instagram.com/",
            "https://www.tiktok.com/ /video/1",
            "https://www.tiktok.com/\nvideo/1",
            "intent://www.tiktok.com/#Intent;scheme=https;end"
        )
        for (url in blocked) {
            val result = ActionExecutor.openUrl(url)
            assertFalse("was allowed: $url", result.success)
            assertTrue("unexpected message for $url: ${result.message}", result.message.contains("TikTok") || result.message.contains("URL"))
        }
        verify(exactly = 0) { mockService.startActivity(any()) }
    }
}
