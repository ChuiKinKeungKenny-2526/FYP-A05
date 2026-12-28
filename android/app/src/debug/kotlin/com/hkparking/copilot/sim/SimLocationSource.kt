package com.hkparking.copilot.sim

import com.hkparking.copilot.SamplingTier
import com.hkparking.copilot.di.LocFix
import com.hkparking.copilot.di.LocationSource

// SIM: debug source set only
class SimLocationSource : LocationSource {
  var isPaused: Boolean = false
    private set
  val appliedTiers: MutableList<SamplingTier> = mutableListOf()

  private var listener: ((Int, Double, Int) -> Unit)? = null
  private var motionListener: ((Int, Double, Int, Int, Int) -> Unit)? = null
  private var fixListener: ((LocFix) -> Unit)? = null
  private var tickListener: ((Long) -> Unit)? = null
  private var started = false

  override fun setLocationListener(listener: ((Int, Double, Int) -> Unit)?) {
    this.listener = listener
  }

  override fun setMotionListener(
    listener: ((distanceMeters: Int, speedKmh: Double, fixAgeSeconds: Int, lowSpeedHoldS: Int, exitHoldS: Int) -> Unit)?,
  ) {
    motionListener = listener
  }

  override fun setFixListener(listener: ((LocFix) -> Unit)?) {
    fixListener = listener
  }

  override fun setTickListener(listener: ((nowMs: Long) -> Unit)?) {
    tickListener = listener
  }

  override fun applySamplingTier(tier: SamplingTier) {
    appliedTiers += tier
  }

  override fun start() {
    started = true
  }

  override fun stop() {
    started = false
  }

  fun injectFix(fix: LocFix) {
    fixListener?.invoke(fix)
  }

  fun injectTick(nowMs: Long) {
    tickListener?.invoke(nowMs)
  }

  fun pause() {
    isPaused = true
  }

  fun resume() {
    isPaused = false
  }

  fun reset() {
    isPaused = false
    started = false
    listener = null
    motionListener = null
    fixListener = null
    tickListener = null
    appliedTiers.clear()
  }
}
