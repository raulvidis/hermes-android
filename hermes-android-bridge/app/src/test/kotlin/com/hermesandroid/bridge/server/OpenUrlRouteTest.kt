package com.hermesandroid.bridge.server

import com.google.gson.JsonObject
import com.hermesandroid.bridge.bridgeTest
import com.hermesandroid.bridge.model.ActionResult
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.test.UnconfinedTestDispatcher
import kotlinx.coroutines.test.resetMain
import kotlinx.coroutines.test.setMain
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [33])
class OpenUrlRouteTest {

    @Before
    fun setup() {
        Dispatchers.setMain(UnconfinedTestDispatcher())
    }

    @After
    fun tearDown() {
        Dispatchers.resetMain()
    }

    private suspend fun dispatch(body: JsonObject): Pair<Any, Int> =
        CommandDispatcher.dispatch("POST", "/open_url", JsonObject(), body, true)

    @Test
    fun `open_url without url is a 400`() = bridgeTest {
        val (raw, status) = dispatch(JsonObject())

        assertEquals(400, status)
        assertEquals("Missing url", (raw as Map<*, *>)["error"])
    }

    @Test
    fun `open_url rejects a non-TikTok URL without the accessibility service`() = bridgeTest {
        val body = JsonObject().apply { addProperty("url", "https://evil.com/") }

        val (raw, status) = dispatch(body)

        assertEquals(200, status)
        val result = raw as ActionResult
        assertFalse(result.success)
        assertEquals("Accessibility service not running", result.message)
    }
}
