package com.hermesandroid.bridge.executor

import android.content.Intent
import com.hermesandroid.bridge.model.ActionResult
import com.hermesandroid.bridge.service.BridgeAccessibilityService

/**
 * App launch and raw intent/broadcast senders: openApp, getInstalledApps,
 * sendIntent and sendBroadcast.
 *
 * Both senders carry the safety denylists — blocked actions, the
 * android.settings./android.provider.action. prefixes, and the URI scheme and
 * personal-data-provider rules — kept together in this one file so a security
 * review can read them in one place.
 *
 * Implementation detail of [ActionExecutor] — callers go through the facade.
 */
internal object AppIntentExecutor {

    fun openApp(packageName: String): ActionResult {
        val service = BridgeAccessibilityService.instance
            ?: return ActionResult(false, "Accessibility service not running")
        val intent = service.packageManager.getLaunchIntentForPackage(packageName)
            ?: return ActionResult(false, "App not found: $packageName")
        intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        service.startActivity(intent)
        return ActionResult(true, "Opening $packageName")
    }

    fun getInstalledApps(): List<Map<String, String>> {
        val service = BridgeAccessibilityService.instance ?: return emptyList()
        val pm = service.packageManager
        // Use queryIntentActivities to get all launchable apps (works on Android 11+)
        val launchIntent = Intent(Intent.ACTION_MAIN).apply {
            addCategory(Intent.CATEGORY_LAUNCHER)
        }
        return pm.queryIntentActivities(launchIntent, 0).mapNotNull { resolveInfo ->
            val appInfo = resolveInfo.activityInfo?.applicationInfo ?: return@mapNotNull null
            mapOf(
                "packageName" to appInfo.packageName,
                "label" to pm.getApplicationLabel(appInfo).toString()
            )
        }.distinctBy { it["packageName"] }.sortedBy { it["label"] }
    }

    fun sendIntent(action: String, dataUri: String? = null, extras: Map<String, String>? = null, packageOverride: String? = null): ActionResult {
        val service = BridgeAccessibilityService.instance
            ?: return ActionResult(false, "Accessibility service not running")

        // Reject activity-launch actions that could be used to install/uninstall
        // packages, factory reset, or otherwise damage the device. These have no
        // legitimate agent use case via a raw intent (the dedicated call/send_sms
        // tools cover telephony, and settings can be navigated to via open_app).
        // Custom namespace actions (containing a dot) are NOT exempt here, because
        // package-manager actions like android.intent.action.DELETE are also dotted.
        // Finding #12: the android.settings.* / android.provider.action.*
        // entries that used to sit here are dead — the prefix rule below
        // already blocks them. Only the non-prefixed dangerous actions stay
        // listed. (A strict allowlist was considered and rejected: custom
        // deep-link actions are a pinned contract — see the
        // `allows a custom deep-link action` test.)
        val blockedIntents = setOf(
            // Package management — install/uninstall from arbitrary sources
            "android.intent.action.INSTALL_PACKAGE",
            "android.intent.action.DELETE",
            "android.intent.action.UNINSTALL_PACKAGE",
            "android.intent.action.PACKAGE_INSTALL",
            // Device wipe / factory reset
            "android.intent.action.MASTER_CLEAR",
            "android.intent.action.FACTORY_RESET",
            "android.intent.action.ACTION_SHUTDOWN",
            // Telephony — direct dial without confirmation
            "android.intent.action.CALL",
            "android.intent.action.CALL_PRIVILEGED"
        )
        // Block any android.settings.* / android.provider.action.* action —
        // the prefix rule subsumes the ~20 settings entries that used to be
        // listed above one by one.
        val blockedPrefixes = listOf(
            "android.settings.",
            "android.provider.action."
        )
        if (action.isBlank()) {
            return ActionResult(false, "Intent action is empty")
        }
        if (action in blockedIntents) {
            return ActionResult(false, "Intent action '$action' is blocked for safety")
        }
        if (blockedPrefixes.any { action.startsWith(it) }) {
            return ActionResult(false, "Intent action '$action' is blocked for safety (settings/provider actions are not allowed)")
        }

        val intent = Intent(action).apply {
            addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            if (dataUri != null) {
                // Denylist dangerous URI schemes that can bypass the action blocklist.
                // An attacker can use a benign action like VIEW with a malicious URI
                // (intent:// redirects, content:// providers, market:// deep links,
                //  tel:, sms:, smsto:, mms:, mmsto:).
                //
                // CTRL-2: normalise ONCE, before any check. Leading whitespace used
                // to defeat scheme extraction completely (" tel:+19005550100" yields
                // scheme " tel"), and the content:// prefix check ran against the
                // raw input, so "  content://sms/inbox" walked straight through.
                val normalizedUri = dataUri.trim()
                val lowerUri = normalizedUri.lowercase()
                val blockedUriSchemes = setOf(
                    "intent", "market", "tel", "sms", "smsto", "mms", "mmsto"
                )
                // Personal-data providers. Two entries ("content://settings" and
                // "content://com.android.contacts") do not amount to "block
                // dangerous content providers": SMS, MMS, the call log, telephony
                // and the other contacts authorities were all accepted.
                val blockedUriPrefixes = listOf(
                    "content://settings",
                    "content://sms",
                    "content://mms",
                    "content://mms-sms",
                    "content://call_log",
                    "content://telephony",
                    "content://contacts",
                    "content://icc",
                    "content://com.android.contacts",
                    "content://com.android.calllog",
                    "content://com.android.mms",
                    "content://com.android.mms-sms",
                    "content://com.android.providers.telephony",
                    "content://com.android.providers.contacts"
                )
                // Handle both standard schemes (http://, intent://) and single-colon
                // schemes (tel:, smsto:, mmsto:). substringBefore("://") alone fails
                // for single-colon URIs because "://" is absent, returning the full
                // string (e.g. "tel:123456") instead of just "tel".
                val scheme = lowerUri.substringBefore("://").substringBefore(":").trim()
                if (scheme in blockedUriSchemes) {
                    return ActionResult(false, "URI scheme '$scheme' is blocked for safety")
                }
                if (blockedUriPrefixes.any { lowerUri.startsWith(it) }) {
                    return ActionResult(false, "Content provider URI is blocked for safety")
                }
                setData(android.net.Uri.parse(normalizedUri))
            }
            extras?.forEach { (key, value) ->
                putExtra(key, value)
            }
            if (packageOverride != null) {
                setPackage(packageOverride)
            }
        }
        return try {
            service.startActivity(intent)
            ActionResult(true, "Intent sent: $action")
        } catch (e: Exception) {
            ActionResult(false, "Intent failed: ${e.message}")
        }
    }

    /**
     * Open a TikTok link in the TikTok app itself.
     *
     * Narrow on purpose: only HTTPS URLs under the two TikTok hosts we link to
     * are accepted, and the VIEW intent is pinned to the TikTok package so the
     * link can never fall through to a browser (the browser lands on TikTok
     * web's login wall and stops a comment run). Everything else is refused
     * before startActivity, and this does not widen the general /intent route.
     */
    fun openUrl(url: String): ActionResult {
        val service = BridgeAccessibilityService.instance
            ?: return ActionResult(false, "Accessibility service not running")
        val normalized = url.trim()
        val allowedPrefixes = listOf(
            "https://www.tiktok.com/",
            "https://vm.tiktok.com/"
        )
        if (normalized.isEmpty() || normalized.any { it.isWhitespace() || it.isISOControl() }) {
            return ActionResult(false, "URL is empty or contains whitespace")
        }
        if (allowedPrefixes.none { normalized.startsWith(it) }) {
            return ActionResult(false, "Only https://www.tiktok.com/ and https://vm.tiktok.com/ URLs are allowed")
        }
        val uri = android.net.Uri.parse(normalized)
        if (uri.scheme != "https" || uri.userInfo != null ||
            uri.host?.lowercase() !in setOf("www.tiktok.com", "vm.tiktok.com")
        ) {
            return ActionResult(false, "Only https://www.tiktok.com/ and https://vm.tiktok.com/ URLs are allowed")
        }
        val intent = Intent(Intent.ACTION_VIEW, uri).apply {
            addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            setPackage(TIKTOK_PACKAGE)
        }
        return try {
            service.startActivity(intent)
            ActionResult(true, "Opening TikTok URL")
        } catch (e: Exception) {
            ActionResult(false, "TikTok open failed: ${e.message}")
        }
    }

    fun sendBroadcast(action: String, extras: Map<String, String>? = null): ActionResult {
        val service = BridgeAccessibilityService.instance
            ?: return ActionResult(false, "Accessibility service not running")

        // Finding #22: broadcasts are restricted to app-defined namespaces —
        // the action must be namespaced (contain a dot) and must not live
        // under a system prefix. The old 14-entry denylist is subsumed: every
        // entry started with android.intent.action.* and is now prefix-blocked.
        // Custom namespace actions (e.g. com.example.SYNC_NOW) stay allowed.
        val forbiddenBroadcastPrefixes = listOf(
            "android.",
            "com.android.",
            "java.",
            "javax.",
            "kotlin.",
            "com.google.",
            "google."
        )
        if (action.isBlank()) {
            return ActionResult(false, "Broadcast action is empty")
        }
        if (!action.contains('.')) {
            return ActionResult(false, "Broadcast action '$action' is blocked for safety")
        }
        if (forbiddenBroadcastPrefixes.any { action.startsWith(it) }) {
            return ActionResult(false, "Broadcast action '$action' is blocked for safety")
        }

        return try {
            val intent = Intent(action)
            extras?.forEach { (key, value) -> intent.putExtra(key, value) }
            service.sendBroadcast(intent)
            ActionResult(true, "Broadcast sent: $action")
        } catch (e: SecurityException) {
            ActionResult(false, "Broadcast failed: ${e.message}")
        }
    }

    private const val TIKTOK_PACKAGE = "com.zhiliaoapp.musically"

}
