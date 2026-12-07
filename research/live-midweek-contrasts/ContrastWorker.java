import com.zaxxer.hikari.HikariConfig;
import com.zaxxer.hikari.HikariDataSource;
import java.io.*;
import java.nio.file.*;
import java.sql.*;
import java.time.Instant;
import java.util.*;
import java.util.concurrent.*;
import java.util.concurrent.atomic.AtomicLong;

/** Bounded, isolated application-pool contrasts. Never changes a database setting. */
public final class ContrastWorker implements AutoCloseable {
    private final Properties settings;
    private final Path settingsPath;
    private final Path statusPath;
    private final PrintWriter events;
    private final HikariDataSource pool;
    private final String process = UUID.randomUUID().toString();
    private final String run;
    private final AtomicLong sequence = new AtomicLong();
    private final ExecutorService requests = Executors.newFixedThreadPool(8);
    private final ScheduledExecutorService sampler = Executors.newSingleThreadScheduledExecutor();
    private final List<Connection> abandoned = new ArrayList<>();
    private volatile String phase = "starting";
    private volatile int generation;
    private volatile boolean cancellationBug;
    private volatile boolean closed;

    private ContrastWorker(Path path) throws Exception {
        settingsPath = path.toAbsolutePath();
        settings = new Properties();
        try (Reader input = Files.newBufferedReader(path)) { settings.load(input); }
        run = settings.getProperty("run");
        generation = Integer.parseInt(settings.getProperty("generation", "0"));
        cancellationBug = Boolean.parseBoolean(settings.getProperty("cancellationBug", "false"));
        statusPath = Path.of(settings.getProperty("status"));
        events = new PrintWriter(Files.newBufferedWriter(Path.of(settings.getProperty("events")),
            StandardOpenOption.CREATE, StandardOpenOption.APPEND), true);
        HikariConfig h = new HikariConfig();
        h.setPoolName("dat432-contrast");
        h.setJdbcUrl(settings.getProperty("url"));
        h.setUsername(settings.getProperty("user"));
        h.setPassword(settings.getProperty("password"));
        int size = Integer.parseInt(settings.getProperty("poolSize"));
        h.setMaximumPoolSize(size);
        h.setMinimumIdle(size);
        h.setConnectionTimeout(2000);
        h.setValidationTimeout(1000);
        h.setInitializationFailTimeout(-1);
        h.setLeakDetectionThreshold(2000);
        h.setIdleTimeout(0);
        h.setMaxLifetime(0);
        h.setKeepaliveTime(0);
        h.addDataSourceProperty("sslmode", "verify-full");
        h.addDataSourceProperty("sslfactory", "org.postgresql.ssl.DefaultJavaSSLFactory");
        h.addDataSourceProperty("ApplicationName", "dat432-v2-contrast");
        h.addDataSourceProperty("assumeMinServerVersion", "17");
        h.addDataSourceProperty("prepareThreshold", "0");
        h.addDataSourceProperty("socketTimeout", "20");
        h.addDataSourceProperty("connectTimeout", "10");
        pool = new HikariDataSource(h);
        event("process_start", Map.of("pool_size", size, "cancellation_bug", cancellationBug,
            "generation", generation));
        sampler.scheduleAtFixedRate(() -> {
            try {
                Map<String, Object> snapshot = snapshot();
                event("pool_sample", snapshot);
                Path next = statusPath.resolveSibling(statusPath.getFileName() + ".next");
                Files.writeString(next, json(snapshot));
                Files.move(next, statusPath, StandardCopyOption.ATOMIC_MOVE,
                    StandardCopyOption.REPLACE_EXISTING);
            } catch (Exception error) {
                event("sampling_error", Map.of("error", error.toString()));
            }
        }, 0, 100, TimeUnit.MILLISECONDS);
    }

    private void warm() throws Exception {
        int size = pool.getMaximumPoolSize();
        awaitPool(size);
        // Exercise each distinct JDBC client before any measurement.
        List<Connection> warm = new ArrayList<>();
        try {
            for (int i = 0; i < size; i++) warm.add(pool.getConnection());
            for (Connection c : warm) {
                try (Statement s = c.createStatement()) { s.execute("SELECT 1"); }
            }
        } finally {
            for (Connection c : warm) c.close();
        }
    }

    private void awaitPool(int expected) throws Exception {
        long deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(30);
        while (System.nanoTime() < deadline) {
            if (pool.getHikariPoolMXBean().getTotalConnections() == expected
                && pool.getHikariPoolMXBean().getIdleConnections() == expected) return;
            Thread.sleep(50);
        }
        throw new IllegalStateException("Pool did not settle: " + json(snapshot()));
    }

    private Map<String, Object> snapshot() {
        Map<String, Object> values = new LinkedHashMap<>();
        values.put("timestamp", Instant.now().toString());
        values.put("run_id", run);
        values.put("process_id", process);
        values.put("phase", phase);
        values.put("generation", generation);
        values.put("maximum_pool_size", pool.getMaximumPoolSize());
        values.put("pool_active", pool.getHikariPoolMXBean().getActiveConnections());
        values.put("pool_idle", pool.getHikariPoolMXBean().getIdleConnections());
        values.put("pool_total", pool.getHikariPoolMXBean().getTotalConnections());
        values.put("pool_waiting", pool.getHikariPoolMXBean().getThreadsAwaitingConnection());
        return values;
    }

    private void persist(int size, boolean bug, int nextGeneration) throws Exception {
        if (nextGeneration <= generation) throw new IllegalArgumentException("Generation must increase");
        settings.setProperty("poolSize", Integer.toString(size));
        settings.setProperty("cancellationBug", Boolean.toString(bug));
        settings.setProperty("generation", Integer.toString(nextGeneration));
        Path temporary = Files.createTempFile(settingsPath.getParent(), ".contrast-", ".properties");
        try {
            Files.setPosixFilePermissions(temporary,
                java.nio.file.attribute.PosixFilePermissions.fromString("rw-------"));
            try (Writer writer = Files.newBufferedWriter(temporary)) {
                settings.store(writer, "Isolated DAT432 application configuration");
            }
            Files.move(temporary, settingsPath, StandardCopyOption.ATOMIC_MOVE,
                StandardCopyOption.REPLACE_EXISTING);
        } finally { Files.deleteIfExists(temporary); }
        cancellationBug = bug;
        generation = nextGeneration;
        event("config_ack", Map.of("generation", generation, "pool_size", size,
            "cancellation_bug", bug));
    }

    private void resize(int size, int nextGeneration) throws Exception {
        persist(size, false, nextGeneration);
        if (size < pool.getMaximumPoolSize()) {
            pool.setMinimumIdle(size);
            pool.setMaximumPoolSize(size);
            pool.getHikariPoolMXBean().softEvictConnections();
        } else {
            pool.setMaximumPoolSize(size);
            pool.setMinimumIdle(size);
            // Demand each client explicitly instead of waiting for a housekeeper tick.
            List<Connection> clients = new ArrayList<>();
            try {
                for (int i = 0; i < size; i++) clients.add(pool.getConnection());
            } finally {
                for (Connection client : clients) client.close();
            }
        }
        awaitPool(size);
        event("pool_settled", snapshot());
    }

    private void cancelledCheckout() throws Exception {
        String id = run + "-cancel-" + process + "-" + sequence.incrementAndGet();
        Connection connection = pool.getConnection();
        event("lease_borrowed", Map.of("request_id", id));
        boolean retained = false;
        try {
            try (Statement s = connection.createStatement()) { s.execute("SELECT 1"); }
            if (cancellationBug) {
                // The injected application defect is a missing close on cancellation.
                abandoned.add(connection);
                retained = true;
            }
            event("request_cancelled", Map.of("request_id", id));
        } finally {
            if (!retained) {
                connection.close();
                event("lease_returned", Map.of("request_id", id));
            }
        }
    }

    private void checkout() {
        String id = run + "-" + process + "-" + sequence.incrementAndGet();
        long started = System.nanoTime();
        long acquired = 0;
        Connection connection = null;
        Map<String, Object> receipt = new LinkedHashMap<>();
        receipt.put("order_id", id);
        receipt.put("started_at", Instant.now().toString());
        receipt.put("generation", generation);
        try {
            connection = pool.getConnection();
            acquired = System.nanoTime();
            connection.setAutoCommit(false);
            try (Statement work = connection.createStatement()) {
                work.execute("SELECT pg_sleep(0.6)");
            }
            try (PreparedStatement insert = connection.prepareStatement(
                "INSERT INTO dat432_v2_midweek.contrast_orders " +
                "(order_id, run_id, process_id, phase, generation) VALUES (?, ?, ?, ?, ?)")) {
                insert.setString(1, id);
                insert.setString(2, run);
                insert.setString(3, process);
                insert.setString(4, phase);
                insert.setInt(5, generation);
                insert.executeUpdate();
            }
            connection.commit();
            receipt.put("outcome", "COMMITTED");
        } catch (SQLException error) {
            receipt.put("outcome", "ERROR");
            receipt.put("failure_stage", acquired == 0 ? "HIKARI_ACQUISITION" : "DATABASE");
            receipt.put("sqlstate", error.getSQLState());
            receipt.put("error", error.getClass().getSimpleName() + ": " + error.getMessage());
            if (connection != null) {
                try { connection.rollback(); }
                catch (SQLException rollback) { receipt.put("rollback_error", rollback.toString()); }
            }
        } finally {
            if (connection != null) {
                try { connection.close(); }
                catch (SQLException cleanup) { receipt.put("close_error", cleanup.toString()); }
            }
            receipt.put("acquire_ms",
                ((acquired == 0 ? System.nanoTime() : acquired) - started) / 1_000_000.0);
            receipt.put("total_ms", (System.nanoTime() - started) / 1_000_000.0);
            receipt.put("finished_at", Instant.now().toString());
            event("checkout", receipt);
        }
    }

    private void measure(String selectedPhase, int waves) throws Exception {
        phase = selectedPhase;
        event("phase_start", snapshot());
        for (int wave = 0; wave < waves; wave++) {
            CountDownLatch ready = new CountDownLatch(8);
            CountDownLatch start = new CountDownLatch(1);
            List<Future<?>> futures = new ArrayList<>();
            for (int i = 0; i < 8; i++) futures.add(requests.submit(() -> {
                ready.countDown();
                try { start.await(); }
                catch (InterruptedException e) { Thread.currentThread().interrupt(); return; }
                checkout();
            }));
            if (!ready.await(5, TimeUnit.SECONDS)) throw new TimeoutException("Request barrier");
            start.countDown();
            for (Future<?> future : futures) future.get(30, TimeUnit.SECONDS);
        }
        event("phase_finished", snapshot());
    }

    private void run(String selectedCase, boolean restartOnly) throws Exception {
        warm();
        if (restartOnly) {
            if (generation != 2 || pool.getMaximumPoolSize() != 8 || cancellationBug)
                throw new IllegalStateException("Recovery configuration did not persist");
            measure("after_restart", 10);
            return;
        }
        measure("healthy", 10);
        phase = "injecting";
        if (selectedCase.equals("pool_sizing")) {
            resize(1, 1);
        } else if (selectedCase.equals("connection_leak")) {
            persist(8, true, 1);
            for (int i = 0; i < 8; i++) cancelledCheckout();
        } else throw new IllegalArgumentException("Unknown case");
        measure("incident", 10);
        if (selectedCase.equals("connection_leak")) {
            phase = "eviction_only";
            pool.getHikariPoolMXBean().softEvictConnections();
            event("soft_eviction", snapshot());
            measure("eviction_only", 1);
        }
        phase = "recovering";
        if (selectedCase.equals("pool_sizing")) resize(8, 2);
        else {
            persist(8, false, 2);
            for (Connection connection : abandoned) connection.close();
            event("owner_released_handles", Map.of("count", abandoned.size()));
            abandoned.clear();
            awaitPool(8);
            for (int i = 0; i < 8; i++) cancelledCheckout();
            awaitPool(8);
        }
        measure("recovered", 10);
    }

    @Override public void close() {
        synchronized (this) {
            if (closed) return;
            closed = true;
        }
        requests.shutdown();
        boolean drained = false;
        try { drained = requests.awaitTermination(30, TimeUnit.SECONDS); }
        catch (InterruptedException e) { Thread.currentThread().interrupt(); }
        event("traffic_drained", Map.of("complete", drained));
        sampler.shutdown();
        try { sampler.awaitTermination(5, TimeUnit.SECONDS); }
        catch (InterruptedException e) { Thread.currentThread().interrupt(); }
        for (Connection connection : abandoned) {
            try { connection.close(); } catch (SQLException ignored) { }
        }
        pool.close();
        events.close();
        if (!drained) throw new IllegalStateException("Incomplete request drain");
    }

    private synchronized void event(String type, Map<String, Object> fields) {
        Map<String, Object> row = new LinkedHashMap<>(fields);
        row.put("type", type);
        row.put("run_id", run);
        row.put("process_id", process);
        row.put("phase", phase);
        row.put("timestamp", Instant.now().toString());
        events.println(json(row));
    }

    private static String json(Object value) {
        if (value == null) return "null";
        if (value instanceof Number || value instanceof Boolean) return value.toString();
        if (value instanceof Map<?, ?> map) {
            List<String> pairs = new ArrayList<>();
            for (var e : map.entrySet()) pairs.add(json(e.getKey()) + ":" + json(e.getValue()));
            return "{" + String.join(",", pairs) + "}";
        }
        if (value instanceof Collection<?> list) {
            List<String> values = new ArrayList<>();
            for (Object item : list) values.add(json(item));
            return "[" + String.join(",", values) + "]";
        }
        return "\"" + value.toString().replace("\\", "\\\\").replace("\"", "\\\"")
            .replace("\n", "\\n").replace("\r", "\\r").replace("\t", "\\t") + "\"";
    }

    public static void main(String[] args) throws Exception {
        try (ContrastWorker worker = new ContrastWorker(Path.of(args[0]))) {
            Runtime.getRuntime().addShutdownHook(new Thread(worker::close));
            worker.run(args[1], args.length > 2 && args[2].equals("restart"));
        }
    }
}
