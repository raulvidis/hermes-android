package com.hermesandroid.bridge.auth

import android.content.Context
import android.content.SharedPreferences
import io.mockk.every
import io.mockk.mockk
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import java.lang.reflect.Modifier

class PairingManagerTest {

    private lateinit var prefs: SharedPreferences

    @Before
    fun setup() {
        clearCache()
        prefs = mockk(relaxed = true)
        // Legacy 6-char stored code: older builds' codes stay valid (finding #16).
        every { prefs.getString("pairing_code", "") } returns "ABC123"
        val context = mockk<Context>()
        every { context.getSharedPreferences("hermes_bridge_prefs", Context.MODE_PRIVATE) } returns prefs
        PairingManager.init(context)
    }

    private fun clearCache() {
        val field = PairingManager::class.java.getDeclaredField("cachedCode")
        field.isAccessible = true
        field.set(PairingManager, null)
    }

    @Test
    fun `valid token accepted`() {
        assertTrue(PairingManager.validateToken("Bearer ABC123"))
    }

    @Test
    fun `wrong token rejected`() {
        assertFalse(PairingManager.validateToken("Bearer WRONG1"))
    }

    @Test
    fun `different length token rejected`() {
        assertFalse(PairingManager.validateToken("Bearer ABC1234"))
    }

    @Test
    fun `short token rejected`() {
        assertFalse(PairingManager.validateToken("Bearer AB"))
    }

    @Test
    fun `null header rejected`() {
        assertFalse(PairingManager.validateToken(null))
    }

    @Test
    fun `token without bearer prefix rejected`() {
        assertFalse(PairingManager.validateToken("ABC123"))
    }

    @Test
    fun `generated codes are 12 characters`() {
        // Finding #16: new codes are 12 chars (32^12 keyspace); legacy
        // stored 6-char codes (setup above) still validate.
        org.junit.Assert.assertEquals(12, PairingManager.regenerateCode().length)
    }

    @Test
    fun `rotation to a longer code takes effect`() {
        // Finding #16: rotation replaces the accepted code — the legacy
        // 6-char code stops working, the new 12-char one validates.
        val rotated = PairingManager.regenerateCode()
        org.junit.Assert.assertEquals(12, rotated.length)
        assertTrue(PairingManager.validateToken("Bearer $rotated"))
        assertFalse(PairingManager.validateToken("Bearer ABC123"))
    }
}
