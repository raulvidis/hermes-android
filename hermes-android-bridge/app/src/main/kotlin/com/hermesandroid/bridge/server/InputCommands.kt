package com.hermesandroid.bridge.server

import com.google.gson.JsonObject
import com.hermesandroid.bridge.executor.ActionExecutor
import com.hermesandroid.bridge.server.CommandDispatcher.Validation.DIRECTIONS
import com.hermesandroid.bridge.server.CommandDispatcher.Validation.DISTANCES
import com.hermesandroid.bridge.server.CommandDispatcher.Validation.PRESS_KEYS
import com.hermesandroid.bridge.server.CommandDispatcher.Validation.err
import com.hermesandroid.bridge.server.CommandDispatcher.Validation.int
import com.hermesandroid.bridge.server.CommandDispatcher.Validation.long
import com.hermesandroid.bridge.server.CommandDispatcher.Validation.nonBlank
import com.hermesandroid.bridge.server.CommandDispatcher.Validation.str
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

/**
 * Touch and typing endpoints: POST /tap, /tap_text, /type, /swipe, /scroll,
 * /long_press, /drag, /pinch and /press_key, plus clipboard read
 * (GET /clipboard) and write (POST /clipboard).
 *
 * Implementation detail of [CommandDispatcher] — the (method, path) routes are
 * declared in its table; these handlers hold the endpoint behaviour.
 *
 * Finding #18: every handler validates at this boundary. Direct :8765
 * callers bypass the Python schemas, and empty strings previously executed.
 */
internal object InputCommands {

    suspend fun tap(body: JsonObject): Pair<Any, Int> {
        val x = body.int("x")
        val y = body.int("y")
        val nodeId = body.nonBlank("nodeId")
        if (nodeId == null && (x == null || y == null)) {
            return err("Provide either (x, y) or nodeId")
        }
        val result = withContext(Dispatchers.Main) {
            ActionExecutor.tap(x, y, nodeId)
        }
        return result to 200
    }

    suspend fun tapText(body: JsonObject): Pair<Any, Int> {
        val text = body.nonBlank("text") ?: return err("Missing text")
        val exact = body.get("exact")?.takeIf { it.isJsonPrimitive }?.asBoolean ?: false
        val result = withContext(Dispatchers.Main) {
            ActionExecutor.tapText(text, exact)
        }
        return result to 200
    }

    suspend fun type(body: JsonObject): Pair<Any, Int> {
        val text = body.str("text") ?: ""
        val clearFirst = body.get("clearFirst")?.takeIf { it.isJsonPrimitive }?.asBoolean ?: false
        if (text.isBlank() && !clearFirst) {
            return err("Missing text (or set clearFirst to clear the field)")
        }
        val result = withContext(Dispatchers.Main) {
            ActionExecutor.typeText(text, clearFirst)
        }
        return result to 200
    }

    suspend fun swipe(body: JsonObject): Pair<Any, Int> {
        val direction = body.nonBlank("direction")
            ?.takeIf { it in DIRECTIONS }
            ?: return err("Missing or unknown direction (up|down|left|right)")
        val distance = body.str("distance") ?: "medium"
        if (distance !in DISTANCES) {
            return err("Unknown distance (short|medium|long)")
        }
        val result = withContext(Dispatchers.Main) {
            ActionExecutor.swipe(direction, distance)
        }
        return result to 200
    }

    suspend fun pressKey(body: JsonObject): Pair<Any, Int> {
        val key = body.nonBlank("key")
            ?.takeIf { it in PRESS_KEYS }
            ?: return err("Missing or unknown key (back|home|recents|notifications|power|quick_settings|lock_screen|take_screenshot|wake)")
        val result = ActionExecutor.pressKey(key)
        return result to 200
    }

    suspend fun scroll(body: JsonObject): Pair<Any, Int> {
        val direction = body.nonBlank("direction")
            ?.takeIf { it in DIRECTIONS }
            ?: return err("Missing or unknown direction (up|down|left|right)")
        val nodeId = body.nonBlank("nodeId")
        val result = withContext(Dispatchers.Main) {
            ActionExecutor.scroll(direction, nodeId)
        }
        return result to 200
    }

    suspend fun clipboardRead(): Pair<Any, Int> {
        val result = ActionExecutor.clipboardRead()
        return result to 200
    }

    suspend fun clipboardWrite(body: JsonObject): Pair<Any, Int> {
        val text = body.str("text") ?: return err("Missing text")
        val result = ActionExecutor.clipboardWrite(text)
        return result to 200
    }

    suspend fun longPress(body: JsonObject): Pair<Any, Int> {
        val x = body.int("x")
        val y = body.int("y")
        val nodeId = body.nonBlank("nodeId")
        if (nodeId == null && (x == null || y == null)) {
            return err("Provide either (x, y) or nodeId")
        }
        val duration = (body.long("duration") ?: 500L).coerceAtLeast(0L)
        val result = withContext(Dispatchers.Main) {
            ActionExecutor.longPress(x, y, nodeId, duration)
        }
        return result to 200
    }

    suspend fun drag(body: JsonObject): Pair<Any, Int> {
        val startX = body.int("startX") ?: return err("Missing startX")
        val startY = body.int("startY") ?: return err("Missing startY")
        val endX = body.int("endX") ?: return err("Missing endX")
        val endY = body.int("endY") ?: return err("Missing endY")
        val duration = (body.long("duration") ?: 500L).coerceAtLeast(0L)
        val result = withContext(Dispatchers.Main) {
            ActionExecutor.drag(startX, startY, endX, endY, duration)
        }
        return result to 200
    }

    suspend fun pinch(body: JsonObject): Pair<Any, Int> {
        val x = body.int("x") ?: return err("Missing x")
        val y = body.int("y") ?: return err("Missing y")
        val scaleValue = body.get("scale")
        val scale = when {
            scaleValue == null || scaleValue.isJsonNull -> 1.5f
            !scaleValue.isJsonPrimitive || !scaleValue.asJsonPrimitive.isNumber ->
                return err("scale must be a number")
            else -> scaleValue.asJsonPrimitive.asFloat
        }
        // Reject before dispatching to the main thread: a scale of 1 never
        // moves the fingers, and <= 0 / NaN / Infinity build a nonsensical path.
        ActionExecutor.pinchScaleError(scale)?.let { error ->
            return err(error)
        }
        val duration = (body.long("duration") ?: 300L).coerceAtLeast(0L)
        val result = withContext(Dispatchers.Main) {
            ActionExecutor.pinch(x, y, scale, duration)
        }
        return result to 200
    }
}
