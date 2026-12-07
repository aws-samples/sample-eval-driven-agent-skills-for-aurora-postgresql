import com.zaxxer.hikari.HikariConfig;
import com.zaxxer.hikari.HikariDataSource;
import java.nio.file.*;
import java.io.*;
import java.sql.*;
import java.time.Instant;
import java.util.Properties;

/** Independent one-shot checkout client. Writes only the isolated test table. */
public final class CheckoutProbe {
    public static void main(String[] args) throws Exception {
        Properties p = new Properties();
        try (Reader reader = Files.newBufferedReader(Path.of(args[0]))) { p.load(reader); }
        String order = args[1];
        if (!order.matches("[a-zA-Z0-9-]{1,160}")) throw new IllegalArgumentException("Invalid test order ID");
        int version = Integer.parseInt(args[2]);
        HikariConfig h = new HikariConfig();
        h.setPoolName("checkout-probe");
        h.setJdbcUrl(p.getProperty("url"));
        h.setUsername(p.getProperty("user"));
        h.setPassword(p.getProperty("password"));
        h.setMaximumPoolSize(1);
        h.setMinimumIdle(0);
        h.setConnectionTimeout(5000);
        h.setInitializationFailTimeout(-1);
        h.addDataSourceProperty("sslmode", "verify-full");
        h.addDataSourceProperty("sslfactory", "org.postgresql.ssl.DefaultJavaSSLFactory");
        h.addDataSourceProperty("assumeMinServerVersion", "17");
        h.addDataSourceProperty("ApplicationName", "checkout-probe");
        h.addDataSourceProperty("prepareThreshold", "0");
        h.addDataSourceProperty("socketTimeout", "20");
        h.addDataSourceProperty("connectTimeout", "10");
        String started = Instant.now().toString();
        long begin = System.nanoTime();
        String outcome = "ERROR", error = "";
        double acquiredMs = -1;
        try (HikariDataSource ds = new HikariDataSource(h); Connection c = ds.getConnection()) {
            acquiredMs = (System.nanoTime() - begin) / 1_000_000.0;
            try (PreparedStatement s = c.prepareStatement(
                "INSERT INTO midweek.checkout_orders (order_id,run_id,service,version,redundant_set) VALUES (?,?,?,?,false)")) {
                s.setString(1, order);
                s.setString(2, p.getProperty("run"));
                s.setString(3, "checkout-probe");
                s.setInt(4, version);
                s.executeUpdate();
                outcome = "COMMITTED";
            }
        } catch (SQLException e) {
            error = e.getClass().getSimpleName() + ": " + e.getMessage();
        }
        String message = error.replace("\\", "\\\\").replace("\"", "\\\"").replace("\n", "\\n");
        System.out.println("{\"order_id\":\"" + order + "\",\"version\":" + version
            + ",\"outcome\":\"" + outcome + "\",\"started_at\":\"" + started
            + "\",\"finished_at\":\"" + Instant.now() + "\",\"acquire_ms\":" + acquiredMs
            + ",\"total_ms\":" + ((System.nanoTime()-begin)/1_000_000.0)
            + ",\"error\":\"" + message + "\"}");
    }
}
