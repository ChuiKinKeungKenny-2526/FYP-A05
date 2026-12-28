package com.hkparking.copilot.bridge

/** Thin SharedPreferences / memory map seam for bridge preference storage. */
interface PrefsPort {
  fun getString(key: String): String?
  fun putString(key: String, value: String)
  fun remove(key: String)
}

class MemoryPrefsPort : PrefsPort {
  private val map = linkedMapOf<String, String>()
  override fun getString(key: String): String? = map[key]
  override fun putString(key: String, value: String) {
    map[key] = value
  }
  override fun remove(key: String) {
    map.remove(key)
  }
}

class SharedPrefsPort(private val prefs: android.content.SharedPreferences) : PrefsPort {
  override fun getString(key: String): String? = prefs.getString(key, null)
  override fun putString(key: String, value: String) {
    prefs.edit().putString(key, value).apply()
  }
  override fun remove(key: String) {
    prefs.edit().remove(key).apply()
  }
}
