package com.hermesandroid.bridge.server

import android.content.Context
import android.content.SharedPreferences
import io.mockk.every
import io.mockk.mockk
import io.mockk.verify
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test

/**
 * Finding #1: the local HTTP server is off by default and never starts
 * unless the user opted in — and nothing is listening on a fresh init.
 *
 * Finding #49: the dev-server toggle round-trips through prefs — disabling
 * persists without starting a server, and a stored opt-in survives re-init.
 */
class BridgeServerDevModeTest {

    private lateinit var prefs: SharedPreferences

    @Before
    fun setup() {
        prefs = mockk(relaxed = true)
        every { prefs.getBoolean("dev_server_enabled", false) } returns false
        val context = mockk<Context>()
        every { context.applicationContext } returns context
        every {
            context.getSharedPreferences("hermes_bridge_prefs", Context.MODE_PRIVATE)
        } returns prefs
        BridgeServer.init(context)
    }

    @Test
    fun `dev mode is off by default`() {
        assertFalse(BridgeServer.isDevModeEnabled())
    }

    @Test
    fun `no server is listening after init`() {
        assertFalse(BridgeServer.isRunning())
    }

    @Test
    fun `disabling dev mode persists the toggle without starting a server`() {
        BridgeServer.setDevModeEnabled(false)
        verify { prefs.edit().putBoolean("dev_server_enabled", false) }
        assertFalse(BridgeServer.isRunning())
    }

    @Test
    fun `stored opt-in survives re-init`() {
        val enabledPrefs = mockk<SharedPreferences>(relaxed = true)
        every { enabledPrefs.getBoolean("dev_server_enabled", false) } returns true
        val context = mockk<Context>()
        every { context.applicationContext } returns context
        every {
            context.getSharedPreferences("hermes_bridge_prefs", Context.MODE_PRIVATE)
        } returns enabledPrefs
        BridgeServer.init(context)
        assertTrue(BridgeServer.isDevModeEnabled())
    }
}
