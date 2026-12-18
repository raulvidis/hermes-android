package com.hermesandroid.bridge.client

import kotlin.random.Random
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class ReconnectPolicyTest {
    @Test
    fun `exponential ceilings continue indefinitely with bounded jitter`() {
        val policy = ReconnectPolicy(random = Random(42))
        repeat(9) { index ->
            val upper = 1000L shl index
            assertTrue(policy.nextBackoffMs() in maxOf(1000L, upper / 2)..upper)
        }
        val delays = List(10000) { policy.nextBackoffMs() }
        assertTrue(delays.all { it in 150000L..300000L })
        assertTrue(delays.distinct().size > 1)
        assertEquals(10009, policy.attempts)
    }

    @Test
    fun `brief connections retain backoff and stable sessions reset it`() {
        val policy = ReconnectPolicy()
        repeat(20) { policy.nextBackoffMs() }
        policy.onSessionEnded(59999)
        assertTrue(policy.nextBackoffMs() >= 150000)
        policy.onSessionEnded(60000)
        assertEquals(1000L, policy.nextBackoffMs())
        policy.reset()
        assertEquals(0, policy.attempts)
        assertEquals(300000L, policy.nextBackoffMs(rateLimited = true))
    }
}
