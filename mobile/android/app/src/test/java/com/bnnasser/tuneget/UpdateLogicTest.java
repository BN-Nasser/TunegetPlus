package com.bnnasser.tuneget;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;

import org.junit.Test;

public class UpdateLogicTest {
    @Test public void versionFromTag() {
        assertEquals("1.8.0", UpdateLogic.versionFromTag("v1.8.0"));
        assertEquals("1.8.0-beta.2",
                UpdateLogic.versionFromTag("v1.8.0-beta.2"));
        assertEquals("", UpdateLogic.versionFromTag("nightly"));
    }

    @Test public void compare() {
        assertTrue(UpdateLogic.isNewer("1.8.0", "1.7.6"));
        assertFalse(UpdateLogic.isNewer("1.7.6", "1.7.6"));
        assertFalse(UpdateLogic.isNewer("1.4.0", "1.7.6"));
        assertTrue(UpdateLogic.isNewer("1.8.0", "1.8.0-beta.2"));
        assertTrue(UpdateLogic.isNewer("1.8.0-beta.2", "1.8.0-beta"));
    }

    @Test public void pickApk() {
        assertEquals(1, UpdateLogic.pickApkIndex(
                new String[]{"tuneget.exe", "tuneget-1.8.0.apk"}));
        assertEquals(-1, UpdateLogic.pickApkIndex(
                new String[]{"tuneget.exe", "tg.exe"}));
    }

    @Test public void routes() {
        assertEquals("update", UpdateLogic.routeOf("tuneget://update"));
        assertEquals("paste", UpdateLogic.routeOf("tuneget://paste"));
        assertEquals("search", UpdateLogic.routeOf("tuneget://search"));
        assertEquals("queue", UpdateLogic.routeOf("tuneget://queue"));
        assertEquals("", UpdateLogic.routeOf("https://example.com"));
        assertEquals("", UpdateLogic.routeOf("tuneget://nope"));
    }
}
