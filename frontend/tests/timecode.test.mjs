import test from "node:test"
import assert from "node:assert/strict"
import { parseClock, preciseClock } from "../src/timecode.ts"

test("display and edit hundredths including long recordings", () => {
  for (const [seconds, text] of [
    [0, "00:00.00"],
    [192.54, "03:12.54"],
    [192.04, "03:12.04"],
    [6000, "100:00.00"],
  ]) {
    assert.equal(preciseClock(seconds), text)
    assert.equal(parseClock(text, 7000), seconds)
  }
  assert.equal(preciseClock(59.999), "01:00.00")
  assert.equal(preciseClock(null), "—")
})
test("Persian and Arabic input, range and syntax checks", () => {
  assert.equal(parseClock("۳:۱۲٫۰۴", 364), 192.04)
  assert.equal(parseClock("٠٣:١٢.٥", 364), 192.5)
  for (const s of ["03:60.00", "-1:02", "06:03.41", "192.54", "", "03:12.123"]) {
    assert.equal(parseClock(s, 363.4), undefined)
  }
})
