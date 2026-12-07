import java.io.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.util.Properties;

/** Exercise the real credential reader without starting a workload or contacting AWS. */
public final class PrivateStartupCheck {
    public static void main(String[] args) throws Exception {
        Path settings = Files.createTempFile("week-settings-", ".properties");
        try {
            Files.writeString(settings, "run=week-test\nworkers=4\n");
            String handoff = "user=fixture-user\npassword=\\ leading\\:\\=\\\\value\\nnext\\tline\n"
                + "controlKey=fixture-only-control-key-long-enough\n";
            Properties loaded = WeekCheckoutWorker.loadProperties(settings,
                new ByteArrayInputStream(handoff.getBytes(StandardCharsets.UTF_8)));
            if (!loaded.getProperty("password").equals(" leading:=\\value\nnext\tline")
                || !loaded.getProperty("workers").equals("4"))
                throw new AssertionError("Private properties failed round-trip");
            try {
                WeekCheckoutWorker.loadProperties(settings, new ByteArrayInputStream(new byte[0]));
                throw new AssertionError("Missing private input was admitted");
            } catch (IllegalArgumentException expected) { /* fail closed */ }
            Files.writeString(settings, "password=fixture-only\n");
            try {
                WeekCheckoutWorker.loadProperties(settings,
                    new ByteArrayInputStream(handoff.getBytes(StandardCharsets.UTF_8)));
                throw new AssertionError("Persisted credentials were admitted");
            } catch (IllegalArgumentException expected) { /* fail closed */ }
        } finally {
            Files.deleteIfExists(settings);
        }
        System.out.println("PASS: private startup pipe, escaping and persisted-credential refusal.");
    }
}
