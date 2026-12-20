package com.hermesandroid.bridge.server

import com.google.gson.JsonObject
import com.hermesandroid.bridge.bridgeTest
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.test.UnconfinedTestDispatcher
import kotlinx.coroutines.test.resetMain
import kotlinx.coroutines.test.setMain
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

/**
 * Finding #18: the Kotlin boundary validates what the Python schemas
 * normally guarantee, because direct :8765 callers bypass them. Missing or
 * blank fields, unknown enums and out-of-range numbers are 400; executor
 * failures stay 200 with success=false (finding #55).
 */
@RunWith(RobolectricTestRunner::class)
@Config(sdk = [33])
class CommandDispatcherValidationTest {

    @Before
    fun setup() {
        Dispatchers.setMain(UnconfinedTestDispatcher())
    }

    @After
    fun tearDown() {
        Dispatchers.resetMain()
    }

    private suspend fun dispatch(
        method: String,
        path: String,
        params: JsonObject = JsonObject(),
        body: JsonObject = JsonObject(),
    ): Pair<Any, Int> = CommandDispatcher.dispatch(method, path, params, body, true)

    private fun body(vararg pairs: Pair<String, Any?>): JsonObject =
        JsonObject().apply {
            pairs.forEach { (k, v) ->
                when (v) {
                    null -> add(k, null)
                    is String -> addProperty(k, v)
                    is Number -> addProperty(k, v)
                    is Boolean -> addProperty(k, v)
                    else -> addProperty(k, v.toString())
                }
            }
        }

    @Suppress("UNCHECKED_CAST")
    private fun error(result: Any): String = (result as Map<String, Any>)["error"] as String

    @Test
    fun `tap without coordinates or nodeId is a 400`() = bridgeTest {
        val (result, status) = dispatch("POST", "/tap")

        assertEquals(400, status)
        assertEquals("Provide either (x, y) or nodeId", error(result))
    }

    @Test
    fun `tap_text without text is a 400`() = bridgeTest {
        val (result, status) = dispatch("POST", "/tap_text", body = body("text" to "  "))

        assertEquals(400, status)
        assertEquals("Missing text", error(result))
    }

    @Test
    fun `type without text and without clearFirst is a 400`() = bridgeTest {
        val (result, status) = dispatch("POST", "/type", body = body("text" to ""))

        assertEquals(400, status)
        assertEquals("Missing text (or set clearFirst to clear the field)", error(result))
    }

    @Test
    fun `swipe with an unknown direction is a 400`() = bridgeTest {
        val (result, status) = dispatch("POST", "/swipe", body = body("direction" to "diagonal"))

        assertEquals(400, status)
        assertEquals("Missing or unknown direction (up|down|left|right)", error(result))
    }

    @Test
    fun `swipe with an unknown distance is a 400`() = bridgeTest {
        val (result, status) = dispatch(
            "POST", "/swipe", body = body("direction" to "up", "distance" to "far")
        )

        assertEquals(400, status)
        assertEquals("Unknown distance (short|medium|long)", error(result))
    }

    @Test
    fun `press_key with an unknown key is a 400`() = bridgeTest {
        val (result, status) = dispatch("POST", "/press_key", body = body("key" to "explode"))

        assertEquals(400, status)
        assertEquals(
            "Missing or unknown key (back|home|recents|notifications|power|quick_settings|lock_screen|take_screenshot|wake)",
            error(result)
        )
    }

    @Test
    fun `scroll with an unknown direction is a 400`() = bridgeTest {
        val (result, status) = dispatch("POST", "/scroll", body = body("direction" to "sideways"))

        assertEquals(400, status)
        assertEquals("Missing or unknown direction (up|down|left|right)", error(result))
    }

    @Test
    fun `long_press without coordinates or nodeId is a 400`() = bridgeTest {
        val (result, status) = dispatch("POST", "/long_press")

        assertEquals(400, status)
        assertEquals("Provide either (x, y) or nodeId", error(result))
    }

    @Test
    fun `drag without end coordinates is a 400`() = bridgeTest {
        val (result, status) = dispatch(
            "POST", "/drag",
            body = body("startX" to 1, "startY" to 2, "endX" to 3)
        )

        assertEquals(400, status)
        assertEquals("Missing endY", error(result))
    }

    @Test
    fun `pinch with a non-positive scale is a 400`() = bridgeTest {
        val (result, status) = dispatch(
            "POST", "/pinch", body = body("x" to 1, "y" to 2, "scale" to 0)
        )

        assertEquals(400, status)
        assertEquals("scale must be greater than 0", error(result))
    }

    @Test
    fun `call without a number is a 400`() = bridgeTest {
        val (result, status) = dispatch("POST", "/call", body = body("number" to " "))

        assertEquals(400, status)
        assertEquals("Missing number", error(result))
    }

    @Test
    fun `media with an unknown action is a 400`() = bridgeTest {
        val (result, status) = dispatch("POST", "/media", body = body("action" to "rewind"))

        assertEquals(400, status)
        assertEquals("Missing or unknown action (play|pause|toggle|next|previous)", error(result))
    }

    @Test
    fun `contacts without a query is a 400`() = bridgeTest {
        val (result, status) = dispatch("GET", "/contacts")

        assertEquals(400, status)
        assertEquals("Missing query", error(result))
    }

    @Test
    fun `intent without an action is a 400`() = bridgeTest {
        val (result, status) = dispatch("POST", "/intent")

        assertEquals(400, status)
        assertEquals("Missing action", error(result))
    }

    @Test
    fun `broadcast without an action is a 400`() = bridgeTest {
        val (result, status) = dispatch("POST", "/broadcast")

        assertEquals(400, status)
        assertEquals("Missing action", error(result))
    }

    @Test
    fun `speak without text is a 400`() = bridgeTest {
        val (result, status) = dispatch("POST", "/speak", body = body("text" to ""))

        assertEquals(400, status)
        assertEquals("Missing text", error(result))
    }

    @Test
    fun `clipboard write without text is a 400`() = bridgeTest {
        val (result, status) = dispatch("POST", "/clipboard")

        assertEquals(400, status)
        assertEquals("Missing text", error(result))
    }
}
