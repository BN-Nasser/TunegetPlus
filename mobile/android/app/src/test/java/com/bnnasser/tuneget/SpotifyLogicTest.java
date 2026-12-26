package com.bnnasser.tuneget;

import static org.junit.Assert.assertArrayEquals;
import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertNull;
import static org.junit.Assert.assertTrue;

import org.junit.Rule;
import org.junit.Test;
import org.junit.rules.TemporaryFolder;

import java.io.File;
import java.io.FileWriter;
import java.util.Arrays;
import java.util.HashSet;
import java.util.List;

public class SpotifyLogicTest {
    @Rule public TemporaryFolder tmp = new TemporaryFolder();

    @Test public void parseAndExtract() {
        assertArrayEquals(new String[]{"playlist", "37i9dQZF1DX"},
                SpotifyLogic.parseSpotify(
                        "https://open.spotify.com/playlist/37i9dQZF1DX?si=x"));
        assertArrayEquals(new String[]{"album", "ABC123"},
                SpotifyLogic.parseSpotify(
                        "https://open.spotify.com/intl-ar/album/ABC123"));
        assertArrayEquals(new String[]{"track", "XYZ789"},
                SpotifyLogic.parseSpotify("spotify:track:XYZ789"));
        assertNull(SpotifyLogic.parseSpotify(
                "https://youtube.com/watch?v=abc"));
        List<String> links = SpotifyLogic.extractLinks(
                "https://open.spotify.com/playlist/AAA111?si=1\n"
                        + "see https://open.spotify.com/album/BBB222\n"
                        + "https://open.spotify.com/playlist/AAA111\n"
                        + "spotify:playlist:CCC333");
        assertEquals(Arrays.asList(
                "https://open.spotify.com/playlist/AAA111",
                "https://open.spotify.com/album/BBB222",
                "https://open.spotify.com/playlist/CCC333"), links);
    }

    @Test public void sanitizeBlocksTraversal() {
        assertEquals("etc passwd",
                SpotifyLogic.sanitizeFolderName("../../etc/passwd"));
        assertEquals("Windows",
                SpotifyLogic.sanitizeFolderName("..\\..\\Windows"));
        assertEquals("Spotify playlist",
                SpotifyLogic.sanitizeFolderName("..."));
        assertEquals("أغاني الصباح",
                SpotifyLogic.sanitizeFolderName("أغاني الصباح"));
        assertEquals("CON playlist",
                SpotifyLogic.sanitizeFolderName("CON"));
        assertFalse(SpotifyLogic.sanitizeFolderName("a/b\\c")
                .matches(".*[\\\\/].*"));
    }

    @Test public void dedupe() {
        assertEquals("Mix", SpotifyLogic.dedupeName("Mix",
                new HashSet<String>()));
        assertEquals("Mix (2)", SpotifyLogic.dedupeName("Mix",
                new HashSet<>(Arrays.asList("mix"))));
        assertEquals("Mix (3)", SpotifyLogic.dedupeName("Mix",
                new HashSet<>(Arrays.asList("Mix", "Mix (2)"))));
    }

    @Test public void renameMovesCompletedSkipsActiveTemp()
            throws Exception {
        File from = tmp.newFolder("Old Name");
        File to = new File(tmp.getRoot(), "New Name");
        write(new File(from, "Artist - Done.mp3"), "done");
        write(new File(from, "Artist - Active.mp3.part"), "partial");
        to.mkdirs();
        write(new File(to, "Artist - Done.mp3"), "existing");
        SpotifyLogic.MoveResult r =
                SpotifyLogic.moveCompleted(from, to);
        assertEquals(1, r.moved);
        assertEquals(1, r.skippedActive);
        assertEquals(0, r.failed);
        // Completed track moved, de-duplicated; active temp untouched
        // (it is placed into the new folder when it finishes).
        assertTrue(new File(to, "Artist - Done (2).mp3").exists());
        assertTrue(new File(from, "Artist - Active.mp3.part").exists());
        assertTrue(from.exists());
    }

    @Test public void renameRemovesEmptyOldFolder() throws Exception {
        File from = tmp.newFolder("Before");
        File to = new File(tmp.getRoot(), "After");
        write(new File(from, "a.mp3"), "a");
        SpotifyLogic.MoveResult r =
                SpotifyLogic.moveCompleted(from, to);
        assertEquals(1, r.moved);
        assertTrue(new File(to, "a.mp3").exists());
        assertFalse(from.exists());
    }

    private static void write(File f, String text) throws Exception {
        try (FileWriter w = new FileWriter(f)) {
            w.write(text);
        }
    }
}
