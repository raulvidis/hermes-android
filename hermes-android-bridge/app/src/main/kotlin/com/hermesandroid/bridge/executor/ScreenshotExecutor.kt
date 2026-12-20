package com.hermesandroid.bridge.executor

import android.accessibilityservice.AccessibilityService
import android.graphics.Bitmap
import android.os.Build
import android.util.Base64
import android.view.Display
import com.hermesandroid.bridge.model.ActionResult
import com.hermesandroid.bridge.service.BridgeAccessibilityService
import kotlinx.coroutines.TimeoutCancellationException
import kotlinx.coroutines.suspendCancellableCoroutine
import kotlinx.coroutines.withTimeout
import java.io.ByteArrayOutputStream
import java.util.concurrent.Executor
import java.util.concurrent.atomic.AtomicBoolean
import kotlin.coroutines.resume

/**
 * Screenshot capture: the API-30 gate, the hardware-buffer to software
 * bitmap conversion and the JPEG/base64 encoding of the result.
 *
 * Implementation detail of [ActionExecutor] — callers go through the facade.
 */
internal object ScreenshotExecutor {

    /** Finding #19: a screenshot callback that never fires must not hang the
     * coroutine (and the relay pending request) forever. */
    private const val SCREENSHOT_TIMEOUT_MS = 15_000L

    suspend fun takeScreenshot(): ActionResult {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.R) {
            return ActionResult(false, "Screenshot requires Android 11 (API 30) or higher")
        }
        val service = BridgeAccessibilityService.instance
            ?: return ActionResult(false, "Accessibility service not running")

        // Guard against double-resume: the platform callback may still fire
        // after withTimeout cancels us — only the first outcome wins, and a
        // late success recycles its buffers instead of leaking them.
        val resumed = AtomicBoolean(false)
        fun finishOnce(result: ActionResult): ActionResult? =
            if (resumed.compareAndSet(false, true)) result else null

        return try {
            withTimeout(SCREENSHOT_TIMEOUT_MS) {
                suspendCancellableCoroutine { cont ->
                    val executor = Executor { it.run() }
                    service.takeScreenshot(
                        Display.DEFAULT_DISPLAY,
                        executor,
                        object : AccessibilityService.TakeScreenshotCallback {
                            override fun onSuccess(result: AccessibilityService.ScreenshotResult) {
                                val hwBitmap = Bitmap.wrapHardwareBuffer(
                                    result.hardwareBuffer, result.colorSpace
                                )
                                if (hwBitmap == null) {
                                    result.hardwareBuffer.close()
                                    finishOnce(ActionResult(false, "Failed to create bitmap"))
                                        ?.let { cont.resume(it) }
                                    return
                                }
                                // Convert to software bitmap for compression
                                val bitmap = hwBitmap.copy(Bitmap.Config.ARGB_8888, false)
                                hwBitmap.recycle()
                                result.hardwareBuffer.close()
                                if (bitmap == null) {
                                    finishOnce(ActionResult(false, "Failed to copy screenshot bitmap"))
                                        ?.let { cont.resume(it) }
                                    return
                                }

                                val w = bitmap.width
                                val h = bitmap.height
                                val stream = ByteArrayOutputStream()
                                bitmap.compress(Bitmap.CompressFormat.JPEG, 80, stream)
                                val base64 = Base64.encodeToString(stream.toByteArray(), Base64.NO_WRAP)
                                bitmap.recycle()

                                finishOnce(ActionResult(true, "Screenshot captured", mapOf(
                                    "image" to base64,
                                    "width" to w,
                                    "height" to h,
                                    "format" to "jpeg",
                                    "encoding" to "base64"
                                )))?.let { cont.resume(it) }
                            }

                            override fun onFailure(errorCode: Int) {
                                finishOnce(ActionResult(false, "Screenshot failed with error code $errorCode"))
                                    ?.let { cont.resume(it) }
                            }
                        }
                    )
                }
            }
        } catch (e: TimeoutCancellationException) {
            ActionResult(false, "Screenshot timed out after ${SCREENSHOT_TIMEOUT_MS}ms")
        }
    }
}
