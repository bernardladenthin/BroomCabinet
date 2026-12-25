// SPDX-FileCopyrightText: 2026 Bernard Ladenthin <bernard.ladenthin@gmail.com>
//
// SPDX-License-Identifier: Apache-2.0

package net.ladenthin.jfileinventory;

import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.IOException;
import java.io.PrintStream;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.attribute.FileTime;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

public class InventoryTest {

    private static final long SECOND = 1_700_000_000_000L;
    private static final long WITH_FRACTION = SECOND + 456L;

    @TempDir
    Path tempDir;

    private Path source;
    private Path file;

    @BeforeEach
    public void setUp() throws IOException {
        source = Files.createDirectory(tempDir.resolve("source"));
        file = source.resolve("a.txt");
        write("content", WITH_FRACTION);
        run(Command.AddMissing);
    }

    private void write(String content, long lastModified) throws IOException {
        Files.write(file, content.getBytes(StandardCharsets.UTF_8));
        Files.setLastModifiedTime(file, FileTime.fromMillis(lastModified));
    }

    /** Runs one command and returns everything it printed. */
    private String run(Command command) {
        File database = tempDir.resolve("inventory.db").toFile();
        Inventory inventory = new Inventory(command, database, source.toFile(), source.toFile());
        ByteArrayOutputStream printed = new ByteArrayOutputStream();
        PrintStream stream = new PrintStream(printed, true, StandardCharsets.UTF_8);
        inventory.setOut(stream);
        inventory.setErr(stream);
        inventory.run();
        return printed.toString(StandardCharsets.UTF_8);
    }

    private static void assertCounted(String printed, String counter) {
        assertTrue(printed.contains(counter + ": 1"), printed);
    }

    @Test
    public void testExisting_untouchedFile_notModified() {
        assertCounted(run(Command.TestExisting), "notModifiedAndSameChecksum");
    }

    @Test
    public void testExisting_timeCutToSeconds_notModified() throws IOException {
        write("content", SECOND);
        assertCounted(run(Command.TestExisting), "notModifiedAndSameChecksum");
    }

    @Test
    public void testExisting_damageBehindTimeCutToSeconds_reportedAsDamage() throws IOException {
        write("c0ntent", SECOND);
        assertCounted(run(Command.TestExisting), "NOK: notModifiedAndDifferentChecksum");
    }

    @Test
    public void testExisting_rewrittenWithinTheSameSecond_modified() throws IOException {
        write("c0ntent", WITH_FRACTION + 1L);
        assertCounted(run(Command.TestExisting), "modifiedSameLengthAndDifferenChecksum");
    }

    @Test
    public void isSameLastModified_variousTimes_onlyCutTimesMatch() {
        assertTrue(Inventory.isSameLastModified(WITH_FRACTION, WITH_FRACTION));
        assertTrue(Inventory.isSameLastModified(WITH_FRACTION, SECOND));
        assertTrue(Inventory.isSameLastModified(SECOND, WITH_FRACTION));
        assertFalse(Inventory.isSameLastModified(WITH_FRACTION, WITH_FRACTION + 1L));
        assertFalse(Inventory.isSameLastModified(SECOND, SECOND + 1000L));
        assertFalse(Inventory.isSameLastModified(SECOND - 1L, SECOND));
    }

    @Test
    public void isSameLastModified_before1970_sameRule() {
        assertTrue(Inventory.isSameLastModified(-4999L, -5000L));
        assertFalse(Inventory.isSameLastModified(-5001L, -5000L));
        assertFalse(Inventory.isSameLastModified(-1L, 0L));
    }
}
