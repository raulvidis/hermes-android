package com.hermesandroid.bridge

import android.content.Context
import android.view.LayoutInflater
import android.view.View
import android.view.ViewGroup
import com.hermesandroid.bridge.R
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment
import org.robolectric.annotation.Config

/**
 * Finding #52: the portrait and landscape screens share card_* includes —
 * each orientation file only arranges them. This pins the extraction: every
 * view MainActivity looks up must exist exactly once in BOTH orientations,
 * so a card edit cannot drop an ID or duplicate it into an ambiguity.
 */
@RunWith(RobolectricTestRunner::class)
@Config(sdk = [33])
class MainActivityLayoutTest {

    private val expectedIds = listOf(
        R.id.tvVersion,
        R.id.indicatorA11y, R.id.tvA11yStatus,
        R.id.indicatorServer, R.id.tvServerStatus,
        R.id.indicatorRelay, R.id.tvRelayAddr,
        R.id.indicatorAuth, R.id.tvAuthCode,
        R.id.switchAccessibility,
        R.id.switchOverlay,
        R.id.switchScreenRecord,
        R.id.switchRevival,
        R.id.switchDevServer,
        R.id.tvPairingCode, R.id.btnRegenerate,
        R.id.etServerUrl, R.id.tvRelayStatus, R.id.btnConnect,
        R.id.btnDisconnect,
        R.id.tvAddress,
        R.id.tvStatus,
        R.id.tvScreenRecordStatus,
        R.id.btnAccessibility,
        R.id.btnOverlay,
        R.id.btnScreenRecord,
        R.id.tvSetupCommand,
    )

    private fun inflatedCounts(): Map<Int, Int> {
        val context: Context = RuntimeEnvironment.getApplication()
        val root = LayoutInflater.from(context).inflate(R.layout.activity_main, null)
        val counts = mutableMapOf<Int, Int>()
        fun walk(view: View) {
            val id = view.id
            if (id != View.NO_ID) counts[id] = (counts[id] ?: 0) + 1
            if (view is ViewGroup) {
                for (i in 0 until view.childCount) walk(view.getChildAt(i))
            }
        }
        walk(root)
        return counts
    }

    private fun assertAllIdsPresentOnce() {
        val counts = inflatedCounts()
        for (id in expectedIds) {
            assertTrue("missing view for ID $id", (counts[id] ?: 0) > 0)
            assertEquals("ID $id must appear exactly once", 1, counts[id])
        }
    }

    @Test
    fun `portrait has every MainActivity view exactly once`() {
        assertAllIdsPresentOnce()
    }

    @Test
    @Config(qualifiers = "land")
    fun `landscape has every MainActivity view exactly once`() {
        assertAllIdsPresentOnce()
    }
}
