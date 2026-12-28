package com.hkparking.copilot

import com.hkparking.copilot.share.ShareTextParser
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * Verifies the retained native [ShareTextParser] used directly by
 * [ShareIntentReceiverActivity.onCreate] before emitting `onShareIntake` to Dart.
 */
class ShareIntakeTest {
  @Test
  fun parseTitleAndShortUrl() {
    val parsed = ShareTextParser.parse("朗豪坊 https://maps.app.goo.gl/abc")
    assertEquals("朗豪坊", parsed.title)
    assertTrue(parsed.hasUrl)
    assertNull(parsed.lat)
    assertNull(parsed.lng)
  }

  @Test
  fun parseMultilineTakesFirstLine() {
    val parsed = ShareTextParser.parse("朗豪坊\n旺角亞皆老街8號\nhttps://maps.app.goo.gl/abc")
    assertEquals("朗豪坊", parsed.title)
    assertTrue(parsed.hasUrl)
  }

  @Test
  fun parsePlainDroppedPin() {
    val parsed = ShareTextParser.parse("22.318, 114.168")
    assertNull(parsed.title)
    assertEquals(22.318, parsed.lat!!, 0.0001)
    assertEquals(114.168, parsed.lng!!, 0.0001)
    assertTrue(parsed.hasPin)
  }

  @Test
  fun parseCoordsInsideUrl() {
    val q = ShareTextParser.parse("https://maps.google.com/?q=22.30123,114.17234")
    assertEquals(22.30123, q.lat!!, 0.00001)
    assertEquals(114.17234, q.lng!!, 0.00001)
    assertTrue(q.hasUrl)
    assertNull(q.title)

    val at = ShareTextParser.parse("https://www.google.com/maps/place/Foo/@22.30123,114.17234,17z")
    assertEquals(22.30123, at.lat!!, 0.00001)
    assertEquals(114.17234, at.lng!!, 0.00001)
    assertTrue(at.hasUrl)
    assertNull(at.title)
  }

  @Test
  fun parseUrlOnlyHasNoTitle() {
    val parsed = ShareTextParser.parse("https://maps.app.goo.gl/abc")
    assertNull(parsed.title)
    assertTrue(parsed.hasUrl)
    assertNull(parsed.lat)
    assertNull(parsed.lng)
    assertFalse(parsed.isEmpty)
  }

  @Test
  fun parseBlankAndNullAreEmpty() {
    for (raw in listOf(null, "   ")) {
      val parsed = ShareTextParser.parse(raw)
      assertNull(parsed.title)
      assertNull(parsed.lat)
      assertNull(parsed.lng)
      assertFalse(parsed.hasUrl)
      assertTrue(parsed.isEmpty)
    }
  }

  @Test
  fun parseRejectsOutOfRangeOrLowPrecisionCoords() {
    val outOfRange = ShareTextParser.parse("95.1234, 200.1234")
    assertNull(outOfRange.lat)
    assertNull(outOfRange.lng)

    val lowPrecision = ShareTextParser.parse("12.3, 45.6")
    assertNull(lowPrecision.lat)
    assertNull(lowPrecision.lng)
  }

  @Test
  fun parseSubjectFallback() {
    val parsed = ShareTextParser.parse("https://maps.app.goo.gl/abc", subject = "朗豪坊")
    assertEquals("朗豪坊", parsed.title)
    assertTrue(parsed.hasUrl)
  }
}
