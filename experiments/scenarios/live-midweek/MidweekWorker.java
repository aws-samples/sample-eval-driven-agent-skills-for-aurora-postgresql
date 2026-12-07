import com.zaxxer.hikari.HikariConfig;
import com.zaxxer.hikari.HikariDataSource;
import com.sun.net.httpserver.HttpServer;
import java.io.*;
import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.sql.*;
import java.time.Instant;
import java.util.*;
import java.util.concurrent.*;
import java.util.concurrent.atomic.*;

/** Isolated tagged-order workload, with separate config acknowledgement and eviction. */
public final class MidweekWorker {
    private final HikariDataSource pool;
    private final Path configPath;
    private final Properties startupProperties;
    private final String service;
    private final String run;
    private final String process = UUID.randomUUID().toString();
    private final PrintWriter events;
    private final AtomicLong succeeded = new AtomicLong();
    private final AtomicLong failed = new AtomicLong();
    private final AtomicLong acquireTimeouts = new AtomicLong();
    private final AtomicLong sequence = new AtomicLong();
    private final AtomicBoolean acceptingTraffic = new AtomicBoolean(true);
    private final Queue<String> errors = new ConcurrentLinkedQueue<>();
    private volatile Config config = new Config(false, 0);
    private volatile Map<String, Object> releaseWarmup = Map.of("status", "NOT_RUN");
    private record Config(boolean redundantSet, int version) {}

    private MidweekWorker(Properties p, Path suppliedConfigPath) throws Exception {
        configPath = suppliedConfigPath.toAbsolutePath();
        startupProperties = p;
        service = p.getProperty("service");
        run = p.getProperty("run");
        Path eventPath = Path.of(p.getProperty("events"));
        boolean append = Boolean.parseBoolean(p.getProperty("appendEvents", "false"));
        if (append) {
            try (var lines = Files.lines(eventPath)) {
                String first = lines.findFirst().orElseThrow();
                if (!first.contains("\"run_id\":" + json(run))
                    || !first.contains("\"service\":" + json(service)))
                    throw new IllegalArgumentException("Event file belongs to another run or service");
            }
        }
        events = new PrintWriter(Files.newBufferedWriter(eventPath,
            append ? StandardOpenOption.APPEND : StandardOpenOption.CREATE_NEW), true);
        config = new Config(Boolean.parseBoolean(p.getProperty("initialRedundantSet", "false")),
            Integer.parseInt(p.getProperty("initialVersion", "0")));
        event(Map.of("type", "process_start", "run_id", run, "service", service,
            "process_id", process, "version", config.version(),
            "timestamp", Instant.now().toString()));
        HikariConfig h = new HikariConfig();
        h.setPoolName(service);
        h.setJdbcUrl(p.getProperty("url"));
        h.setUsername(p.getProperty("user"));
        h.setPassword(p.getProperty("password"));
        h.setMaximumPoolSize(Integer.parseInt(p.getProperty("poolSize")));
        h.setMinimumIdle(Integer.parseInt(p.getProperty("poolSize")));
        h.setConnectionTimeout(2000);
        h.setValidationTimeout(1000);
        h.setIdleTimeout(0);
        h.setMaxLifetime(0);
        h.setKeepaliveTime(0);
        h.setInitializationFailTimeout(-1);
        h.addDataSourceProperty("sslmode", "verify-full");
        h.addDataSourceProperty("sslfactory", "org.postgresql.ssl.DefaultJavaSSLFactory");
        h.addDataSourceProperty("ApplicationName", service);
        h.addDataSourceProperty("assumeMinServerVersion", "17");
        h.addDataSourceProperty("prepareThreshold", "0");
        h.addDataSourceProperty("socketTimeout", "20");
        h.addDataSourceProperty("connectTimeout", "10");
        pool = new HikariDataSource(h);
        if (config.redundantSet()) primeReleasedPool();
        HttpServer server = HttpServer.create(
            new InetSocketAddress("127.0.0.1", Integer.parseInt(p.getProperty("port"))), 0);
        server.createContext("/status", exchange -> {
            byte[] body = status().getBytes(StandardCharsets.UTF_8);
            exchange.getResponseHeaders().set("Content-Type", "application/json");
            exchange.sendResponseHeaders(200, body.length);
            exchange.getResponseBody().write(body);
            exchange.close();
        });
        server.createContext("/control", exchange -> {
            if (!exchange.getRequestMethod().equals("POST")) {
                exchange.sendResponseHeaders(405, -1);
                exchange.close();
                return;
            }
            String[] command = new String(exchange.getRequestBody().readAllBytes(), StandardCharsets.UTF_8).trim().split(" ");
            int status = 200;
            try {
                if (command.length != 2) throw new IllegalArgumentException("Expected action and version");
                int version = Integer.parseInt(command[1]);
                synchronized (this) {
                    switch (command[0]) {
                        case "bad", "good" -> {
                            if (version <= config.version()) throw new IllegalArgumentException("Version must increase");
                            persistConfig(command[0].equals("bad"), version);
                            config = new Config(command[0].equals("bad"), version);
                            event(Map.of("type", "config_ack", "service", service, "version", version,
                                "redundant_set", config.redundantSet(), "timestamp", Instant.now().toString()));
                        }
                        case "evict" -> {
                            if (version != config.version() || config.redundantSet())
                                throw new IllegalArgumentException("Acknowledge corrected configuration before eviction");
                            pool.getHikariPoolMXBean().softEvictConnections();
                            event(Map.of("type", "soft_eviction", "service", service, "version", version,
                                "timestamp", Instant.now().toString()));
                        }
                        default -> throw new IllegalArgumentException("Unknown control action");
                    }
                }
            } catch (Exception e) {
                status = 409;
            }
            byte[] body = status().getBytes(StandardCharsets.UTF_8);
            exchange.sendResponseHeaders(status, body.length);
            exchange.getResponseBody().write(body);
            exchange.close();
        });
        server.setExecutor(Executors.newFixedThreadPool(2));
        server.start();
        int workers = Integer.parseInt(p.getProperty("workers"));
        if (workers < 0) throw new IllegalArgumentException("workers must be nonnegative");
        ExecutorService traffic = Executors.newFixedThreadPool(Math.max(1, workers));
        for (int i = 0; i < workers; i++)
            traffic.submit(() -> {
                while (acceptingTraffic.get() && !Thread.currentThread().isInterrupted()) {
                    checkout();
                    try { Thread.sleep(500); } catch (InterruptedException e) { return; }
                }
            });
        Runtime.getRuntime().addShutdownHook(new Thread(() -> {
            boolean drained = drainTraffic(acceptingTraffic, traffic, 30, TimeUnit.SECONDS);
            event(Map.of("type", "traffic_drained", "run_id", run, "service", service,
                "process_id", process, "complete", drained, "timestamp", Instant.now().toString()));
            if (!drained) traffic.shutdownNow();
            server.stop(0);
            pool.close();
            events.close();
        }));
    }

    static boolean drainTraffic(AtomicBoolean accepting, ExecutorService traffic,
                                long timeout, TimeUnit unit) {
        accepting.set(false);
        traffic.shutdown();
        try {
            return traffic.awaitTermination(timeout, unit);
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
            return false;
        }
    }

    private void persistConfig(boolean redundantSet, int version) throws IOException {
        Properties next = new Properties();
        next.putAll(startupProperties);
        next.setProperty("initialRedundantSet", Boolean.toString(redundantSet));
        next.setProperty("initialVersion", Integer.toString(version));
        next.setProperty("appendEvents", "true");
        Path temporary = Files.createTempFile(configPath.getParent(), ".midweek-config-", ".properties");
        try {
            Files.setPosixFilePermissions(temporary,
                java.nio.file.attribute.PosixFilePermissions.fromString("rw-------"));
            try (Writer writer = Files.newBufferedWriter(temporary)) {
                next.store(writer, "DAT432 scenario service configuration");
            }
            Files.move(temporary, configPath, StandardCopyOption.ATOMIC_MOVE,
                StandardCopyOption.REPLACE_EXISTING);
        } finally {
            Files.deleteIfExists(temporary);
        }
    }

    private static void applySessionSet(Connection connection) throws SQLException {
        try (Statement statement = connection.createStatement()) {
            statement.execute("SET statement_timeout = '5s'");
        }
    }

    /** Apply the released session initialization to each distinct client once.
     * Lease all clients before any SET, so ordinary low-load pool reuse cannot
     * leave an arbitrary portion of the released pool unexercised.
     * This is explicit deployment warm-up, outside the customer measurement window.
     */
    private void primeReleasedPool() throws Exception {
        List<Connection> clients = new ArrayList<>();
        ExecutorService warmup = Executors.newFixedThreadPool(pool.getMaximumPoolSize());
        int initialized = 0;
        List<String> failures = new ArrayList<>();
        try {
            for (int i = 0; i < pool.getMaximumPoolSize(); i++)
                clients.add(pool.getConnection());
            List<Future<String>> results = new ArrayList<>();
            long deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(35);
            for (Connection client : clients) {
                results.add(warmup.submit(() -> {
                    try {
                        applySessionSet(client);
                        return "";
                    } catch (SQLException error) {
                        return error.getClass().getSimpleName() + ": " + error.getMessage();
                    }
                }));
            }
            for (Future<String> result : results) {
                String error = result.get(Math.max(1, deadline - System.nanoTime()), TimeUnit.NANOSECONDS);
                if (error.isEmpty()) initialized++; else failures.add(error);
            }
            releaseWarmup = Map.of("status", "COMPLETED", "client_connections", clients.size(),
                "initialized", initialized, "errors", failures.size(), "error_details", failures);
            event(Map.of("type", "release_warmup", "run_id", run, "service", service,
                "process_id", process, "version", config.version(),
                "result", releaseWarmup, "timestamp", Instant.now().toString()));
            if (initialized == 0) throw new IllegalStateException("No released client initialized");
        } finally {
            warmup.shutdownNow();
            for (Connection client : clients) {
                try { client.close(); } catch (SQLException ignored) { /* recorded above */ }
            }
        }
    }

    private void checkout() {
        Config selected = config;
        String id = run + "-" + service + "-" + process + "-" + sequence.incrementAndGet();
        long start = System.nanoTime();
        long acquired = 0;
        Map<String, Object> row = new LinkedHashMap<>();
        row.put("type", "checkout");
        row.put("service", service);
        row.put("order_id", id);
        row.put("version", selected.version());
        row.put("redundant_set", selected.redundantSet());
        row.put("started_at", Instant.now().toString());
        try (Connection c = pool.getConnection()) {
            acquired = System.nanoTime();
            // A queued borrow can cross a config update and pool eviction.
            // Select the config after acquisition so a replacement connection
            // cannot receive a stale SET from before the acknowledgement.
            selected = config;
            row.put("version", selected.version());
            row.put("redundant_set", selected.redundantSet());
            if (selected.redundantSet()) {
                applySessionSet(c);
            }
            try (PreparedStatement insert = c.prepareStatement(
                "INSERT INTO midweek.checkout_orders " +
                "(order_id, run_id, service, version, redundant_set) VALUES (?, ?, ?, ?, ?)")) {
                insert.setString(1, id);
                insert.setString(2, run);
                insert.setString(3, service);
                insert.setInt(4, selected.version());
                insert.setBoolean(5, selected.redundantSet());
                insert.executeUpdate();
            }
            succeeded.incrementAndGet();
            row.put("outcome", "COMMITTED");
        } catch (SQLException e) {
            failed.incrementAndGet();
            if (acquired == 0) acquireTimeouts.incrementAndGet();
            String message = e.getClass().getSimpleName() + ": " + e.getMessage();
            errors.add(message);
            while (errors.size() > 5) errors.poll();
            row.put("outcome", "ERROR");
            row.put("sqlstate", String.valueOf(e.getSQLState()));
            row.put("message", message);
        }
        row.put("acquire_ms", (acquired == 0 ? System.nanoTime() - start : acquired - start) / 1_000_000.0);
        row.put("total_ms", (System.nanoTime() - start) / 1_000_000.0);
        row.put("finished_at", Instant.now().toString());
        event(row);
    }

    private String status() {
        Config selected = config;
        Map<String, Object> row = new LinkedHashMap<>();
        row.put("timestamp", Instant.now().toString());
        row.put("service", service);
        row.put("run_id", run);
        row.put("process_id", process);
        row.put("release_warmup", releaseWarmup);
        row.put("config_version", selected.version());
        row.put("redundant_set", selected.redundantSet());
        row.put("succeeded", succeeded.get());
        row.put("failed", failed.get());
        row.put("acquire_timeouts", acquireTimeouts.get());
        row.put("pool_active", pool.getHikariPoolMXBean().getActiveConnections());
        row.put("pool_idle", pool.getHikariPoolMXBean().getIdleConnections());
        row.put("pool_total", pool.getHikariPoolMXBean().getTotalConnections());
        row.put("pool_waiting", pool.getHikariPoolMXBean().getThreadsAwaitingConnection());
        row.put("recent_errors", new ArrayList<>(errors));
        return json(row);
    }

    private synchronized void event(Map<String, Object> row) { events.println(json(row)); }

    private static String json(Object value) {
        if (value == null) return "null";
        if (value instanceof Number || value instanceof Boolean) return value.toString();
        if (value instanceof Map<?, ?> map) {
            List<String> pairs = new ArrayList<>();
            for (var e : map.entrySet()) pairs.add(json(e.getKey().toString()) + ":" + json(e.getValue()));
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
        Properties p = new Properties();
        try (Reader reader = Files.newBufferedReader(Path.of(args[0]))) { p.load(reader); }
        new MidweekWorker(p, Path.of(args[0]));
    }
}
