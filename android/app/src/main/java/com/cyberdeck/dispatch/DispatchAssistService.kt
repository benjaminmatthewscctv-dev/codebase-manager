package com.cyberdeck.dispatch

import android.service.voice.VoiceInteractionService

/**
 * Registers Dispatch as an Android Default Digital Assistant (Settings → Default apps → Digital assistant app).
 * Holding the power button or swiping from the bottom corner launches [DispatchAssistSessionService].
 */
class DispatchAssistService : VoiceInteractionService()
