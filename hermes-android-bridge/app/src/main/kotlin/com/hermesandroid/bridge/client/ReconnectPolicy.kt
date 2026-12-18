package com.hermesandroid.bridge.client

import kotlin.random.Random

/** Equal jitter avoids synchronized retries while retaining a nonzero sleep at the cap. */
class ReconnectPolicy(
    private val maxBackoffMs: Long = 300_000L,
    private val baseBackoffMs: Long = 1_000L,
    private val stableSessionMs: Long = 60_000L,
    private val random: Random = Random.Default,
) {
    init {
        require(baseBackoffMs in 1..maxBackoffMs && maxBackoffMs < Long.MAX_VALUE)
    }

    private var ceiling = baseBackoffMs
    var attempts = 0
        private set

    @Synchronized
    fun nextBackoffMs(rateLimited: Boolean = false): Long {
        val upper = ceiling
        ceiling = if (upper > maxBackoffMs / 2) maxBackoffMs else upper * 2
        if (attempts < Int.MAX_VALUE) attempts++
        // Invalid credentials and HTTP 429 must respect the relay's five-minute block.
        if (rateLimited) return maxBackoffMs
        return random.nextLong(maxOf(baseBackoffMs, upper / 2), upper + 1)
    }

    @Synchronized
    fun onSessionEnded(durationMs: Long) {
        if (durationMs >= stableSessionMs) reset()
    }

    @Synchronized
    fun reset() {
        ceiling = baseBackoffMs
        attempts = 0
    }
}
