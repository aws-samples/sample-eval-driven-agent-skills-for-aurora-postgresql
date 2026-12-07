import com.sun.net.httpserver.HttpExchange;
import com.sun.net.httpserver.HttpServer;
import com.zaxxer.hikari.HikariConfig;
import com.zaxxer.hikari.HikariDataSource;
import java.io.*;
import java.net.InetSocketAddress;
import java.nio.ByteBuffer;
import java.nio.channels.FileChannel;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.sql.*;
import java.time.Instant;
import java.util.*;
import java.util.concurrent.*;
import java.util.concurrent.atomic.*;

/**
 * Run-bound Friday/Sunday checkout through the already-corrected Hikari path.
 *
 * <p>Controller mode (no ownershipFile): a week-... run under the controller lease, through
 * the Midweek Proxy, on port 18101, for at most 1200 s. Participant mode (ownershipFile set): a lane run
 * ID, friday- or superbowl-<UTC stamp>-<8 hex>, owned by that file, for at most 14400 s, with
 * the optional port (18101-18109), sslmode, sslrootcert, checkoutTimeoutMs and merchantId.
 * schemaFromDefault=true (either mode) leaves schema_version to the column default, so a
 * migration that changes the default reaches new orders; absent, every order is version 2.
 * surgeFile (optional) names a file that, once it exists, holds the epoch second at which the
 * worker stops placing orders; it keeps serving status until it is stopped or its time ends.
 */
public final class WeekCheckoutWorker {
    private static final String CONTROLLER_LEASE = "/opt/dat432-v2-midweek/controller-lease/owner";
    private static final String CONTROLLER_RUN = "week-[A-Za-z0-9-]{1,90}";
    private static final String LANE_RUN = "(friday|superbowl)-\\d{8}T\\d{6}Z-[0-9a-f]{8}";
    private static final Set<String> SSL_MODES =
        Set.of("disable", "allow", "prefer", "require", "verify-ca", "verify-full");
    private final String run;
    private final String service;
    private final String key;
    private final boolean merchantLock;
    private final boolean schemaFromDefault;
    private final Path ownership;
    private final Path surgeFile;
    private final String merchant;
    private final HikariDataSource pool;
    private final ScheduledExecutorService traffic;
    private final ExecutorService httpThreads = Executors.newFixedThreadPool(2);
    private final HttpServer server;
    private final FileChannel events;
    private final AtomicBoolean accepting = new AtomicBoolean(true);
    private final AtomicBoolean closing = new AtomicBoolean(false);
    private final AtomicLong surgeEndsAt = new AtomicLong(Long.MAX_VALUE);
    private final AtomicBoolean surgeEnded = new AtomicBoolean(false);
    private final AtomicLong committed = new AtomicLong();
    private final AtomicLong failed = new AtomicLong();
    private final CountDownLatch finished = new CountDownLatch(1);

    private WeekCheckoutWorker(Properties p) throws Exception {
        run = Objects.requireNonNull(p.getProperty("run"));
        service = Objects.requireNonNull(p.getProperty("service"));
        key = Objects.requireNonNull(p.getProperty("controlKey"));
        merchantLock = Boolean.parseBoolean(p.getProperty("merchantLock", "true"));
        String schemaDefault = p.getProperty("schemaFromDefault", "false");
        schemaFromDefault = schemaDefault.equals("true");
        // Optional participant-host settings; absent, the controller-host lane is unchanged.
        String ownershipFile = p.getProperty("ownershipFile");
        boolean participant = ownershipFile != null;
        ownership = Path.of(participant ? ownershipFile : CONTROLLER_LEASE);
        merchant = p.getProperty("merchantId", "merchant-a");
        String surgeProperty = p.getProperty("surgeFile");
        surgeFile = surgeProperty == null ? null : Path.of(surgeProperty);
        String sslMode = p.getProperty("sslmode", "verify-full");
        String rootCert = p.getProperty("sslrootcert");
        String timeoutMs = p.getProperty("checkoutTimeoutMs");
        if (!run.matches(participant ? LANE_RUN : CONTROLLER_RUN))
            throw new IllegalArgumentException("The run ID does not match the "
                + (participant ? "participant lane" : "controller") + " contract");
        int workers = Integer.parseInt(p.getProperty("workers", "32"));
        int size = Integer.parseInt(p.getProperty("poolSize", "16"));
        int port = Integer.parseInt(p.getProperty("port", "18101"));
        int duration = Integer.parseInt(p.getProperty("durationSeconds", "900"));
        if (workers < 1 || workers > 200 || size < 1 || size > 24 || port < 18101 || port > (participant ? 18109 : 18101)
            || duration < 10 || duration > (participant ? 14400 : 1200)
            || !(schemaFromDefault || schemaDefault.equals("false")))
            throw new IllegalArgumentException("Workload exceeds the bounded week contract");
        if (!merchant.matches("[A-Za-z0-9_-]{1,64}") || !SSL_MODES.contains(sslMode)
            || (timeoutMs != null && !timeoutMs.matches("[1-9][0-9]{0,5}")))
            throw new IllegalArgumentException("Connection settings exceed the bounded week contract");
        if (key.length() < 32 || !ownsRun())
            throw new IllegalArgumentException(participant
                ? "The ownership file must name this exact run"
                : "The controller must own this exact week run");
        events = FileChannel.open(Path.of(p.getProperty("events")), StandardOpenOption.CREATE_NEW,
            StandardOpenOption.WRITE);
        HikariConfig config = new HikariConfig();
        config.setPoolName(service);
        config.setJdbcUrl(p.getProperty("url"));
        config.setUsername(p.getProperty("user"));
        config.setPassword(p.getProperty("password"));
        config.setMaximumPoolSize(size);
        config.setMinimumIdle(size);
        config.setConnectionTimeout(2000);
        config.setValidationTimeout(1000);
        config.setInitializationFailTimeout(-1);
        config.setMaxLifetime(0);
        config.setIdleTimeout(0);
        config.setKeepaliveTime(0);
        config.addDataSourceProperty("sslmode", sslMode);
        if (rootCert == null) {
            // RDS Proxy uses the public ACM chain. Match the verified Midweek path;
            // the RDS CA bundle is for the separate direct Aurora connections.
            config.addDataSourceProperty("sslfactory", "org.postgresql.ssl.DefaultJavaSSLFactory");
        } else {
            // A direct Aurora writer connection verifies against the RDS CA bundle.
            config.addDataSourceProperty("sslrootcert", rootCert);
        }
        config.addDataSourceProperty("ApplicationName", service);
        config.addDataSourceProperty("prepareThreshold", "0");
        config.addDataSourceProperty("socketTimeout", "20");
        config.addDataSourceProperty("connectTimeout", "10");
        // No per-borrow session SET. The corrected Midweek connection contract
        // remains in effect; only Friday's merchant-row write is added. A checkout
        // timeout travels as a startup parameter, never as a SET.
        if (timeoutMs != null)
            config.addDataSourceProperty("options", "-c statement_timeout=" + timeoutMs);
        pool = new HikariDataSource(config);
        traffic = Executors.newScheduledThreadPool(workers);
        server = HttpServer.create(new InetSocketAddress("127.0.0.1", port), 0);
        server.setExecutor(httpThreads);
        server.createContext("/status", e -> {
            if (!authorized(e)) return;
            respond(e, 200, status());
        });
        server.createContext("/stop", e -> {
            if (!authorized(e)) return;
            if (!e.getRequestMethod().equals("POST")) { respond(e, 405, Map.of()); return; }
            respond(e, 202, Map.of("run_id", run, "status", "DRAINING"));
            new Thread(this::stop).start();
        });
        event(Map.of("type", "process_start", "run_id", run, "service", service,
            "process_id", ProcessHandle.current().pid(), "redundant_set", false,
            "merchant_lock", merchantLock, "timestamp", Instant.now().toString()));
        server.start();
        for (int n = 0; n < workers; n++)
            traffic.scheduleWithFixedDelay(this::checkout, n * 10L, 1000, TimeUnit.MILLISECONDS);
        if (surgeFile != null) traffic.scheduleWithFixedDelay(this::readSurge, 0, 1, TimeUnit.SECONDS);
        Thread deadline = new Thread(() -> {
            try { if (!finished.await(duration, TimeUnit.SECONDS)) stop(); }
            catch (InterruptedException e) { Thread.currentThread().interrupt(); stop(); }
        });
        deadline.setDaemon(true);
        deadline.start();
        Runtime.getRuntime().addShutdownHook(new Thread(this::stop));
    }

    private boolean ownsRun() {
        try {
            return Files.readString(ownership).trim().equals(run);
        } catch (IOException e) { return false; }
    }

    private boolean authorized(HttpExchange e) throws IOException {
        String supplied = e.getRequestHeaders().getFirst("Authorization");
        if (!java.security.MessageDigest.isEqual(("Bearer " + key).getBytes(StandardCharsets.UTF_8),
            String.valueOf(supplied).getBytes(StandardCharsets.UTF_8))) {
            respond(e, 403, Map.of("error", "Denied")); return false;
        }
        if (!ownsRun()) { respond(e, 409, Map.of("error", "Ownership changed")); return false; }
        return true;
    }

    private void readSurge() {
        try {
            surgeEndsAt.set(Long.parseLong(Files.readString(surgeFile).trim()));
        } catch (IOException | NumberFormatException ignored) { /* Not written yet, or mid-write. */ }
    }

    private boolean surgeOver() {
        if (System.currentTimeMillis() / 1000 < surgeEndsAt.get()) return false;
        if (surgeEnded.compareAndSet(false, true))
            event(Map.of("type", "surge_ended", "run_id", run, "timestamp", Instant.now().toString()));
        return true;
    }

    private void checkout() {
        if (!accepting.get() || surgeOver()) return;
        if (!ownsRun()) { new Thread(this::stop).start(); return; }
        String order = UUID.randomUUID().toString();
        String event = UUID.randomUUID().toString();
        long started = System.nanoTime();
        Map<String, Object> result = new LinkedHashMap<>();
        result.put("type", "checkout"); result.put("run_id", run);
        result.put("order_id", order); result.put("event_id", event);
        result.put("started_at", Instant.now().toString());
        try (Connection connection = pool.getConnection()) {
            connection.setAutoCommit(false);
            try {
                if (merchantLock) {
                    try (PreparedStatement update = connection.prepareStatement(
                        "UPDATE weekend.merchants SET open_orders=open_orders+1 WHERE run_id=? AND merchant_id=?")) {
                        update.setString(1, run); update.setString(2, merchant);
                        if (update.executeUpdate() != 1) throw new SQLException("Run merchant missing", "P0001");
                    }
                }
                try (PreparedStatement insert = connection.prepareStatement(
                    schemaFromDefault
                        ? "INSERT INTO weekend.checkout_orders (run_id,order_id,event_id,merchant_id) VALUES (?,?,?,?)"
                        : "INSERT INTO weekend.checkout_orders (run_id,order_id,event_id,merchant_id,schema_version) VALUES (?,?,?,?,2)")) {
                    insert.setString(1, run); insert.setString(2, order); insert.setString(3, event);
                    insert.setString(4, merchant);
                    insert.executeUpdate();
                }
                connection.commit();
            } catch (SQLException e) {
                try { connection.rollback(); } catch (SQLException ignored) { /* Reconcile independently. */ }
                throw e;
            }
            committed.incrementAndGet(); result.put("outcome", "COMMITTED");
        } catch (SQLException e) {
            failed.incrementAndGet(); result.put("outcome", "ERROR");
            result.put("sqlstate", String.valueOf(e.getSQLState()));
        }
        result.put("finished_at", Instant.now().toString());
        result.put("total_ms", (System.nanoTime() - started) / 1_000_000.0);
        event(result);
    }

    private Map<String, Object> status() {
        return Map.of("run_id", run, "service", service, "committed", committed.get(),
            "failed", failed.get(), "pool_active", pool.getHikariPoolMXBean().getActiveConnections(),
            "pool_waiting", pool.getHikariPoolMXBean().getThreadsAwaitingConnection(),
            "accepting", accepting.get(), "redundant_set", false, "timestamp", Instant.now().toString());
    }

    private void stop() {
        if (!closing.compareAndSet(false, true)) return;
        accepting.set(false); traffic.shutdown();
        boolean drained = false;
        try { drained = traffic.awaitTermination(45, TimeUnit.SECONDS); }
        catch (InterruptedException e) { Thread.currentThread().interrupt(); }
        if (!drained) traffic.shutdownNow();
        pool.close();
        event(Map.of("type", "traffic_drained", "run_id", run, "complete", drained,
            "timestamp", Instant.now().toString()));
        server.stop(1); httpThreads.shutdown();
        try { events.close(); } catch (IOException e) { throw new UncheckedIOException(e); }
        finally { finished.countDown(); }
    }

    private synchronized void event(Map<String, Object> value) {
        try {
            ByteBuffer bytes = StandardCharsets.UTF_8.encode(json(value) + "\n");
            while (bytes.hasRemaining()) events.write(bytes);
            events.force(true);
        } catch (IOException e) { accepting.set(false); throw new UncheckedIOException(e); }
    }

    private static void respond(HttpExchange e, int status, Map<String, Object> value) throws IOException {
        byte[] bytes = json(value).getBytes(StandardCharsets.UTF_8);
        e.getResponseHeaders().set("Content-Type", "application/json");
        e.sendResponseHeaders(status, bytes.length); e.getResponseBody().write(bytes); e.close();
    }

    private static String json(Object value) {
        if (value == null) return "null";
        if (value instanceof Number || value instanceof Boolean) return value.toString();
        if (value instanceof Map<?, ?> map) {
            List<String> fields = new ArrayList<>();
            for (var field : map.entrySet()) fields.add(json(field.getKey()) + ":" + json(field.getValue()));
            return "{" + String.join(",", fields) + "}";
        }
        return "\"" + value.toString().replace("\\", "\\\\").replace("\"", "\\\"")
            .replace("\n", "\\n").replace("\r", "\\r").replace("\t", "\\t") + "\"";
    }

    static Properties loadProperties(Path configuration, InputStream privateInput) throws IOException {
        Properties properties = new Properties();
        try (Reader reader = Files.newBufferedReader(configuration)) { properties.load(reader); }
        for (String name : List.of("user", "password", "controlKey")) {
            if (properties.containsKey(name))
                throw new IllegalArgumentException("Credentials must arrive through the private startup pipe");
        }
        Properties privateProperties = new Properties();
        try (Reader reader = new InputStreamReader(privateInput, StandardCharsets.UTF_8)) {
            privateProperties.load(reader);
        }
        for (String name : List.of("user", "password", "controlKey")) {
            String value = privateProperties.getProperty(name);
            if (value == null || value.isEmpty())
                throw new IllegalArgumentException("Private startup credentials are incomplete");
            properties.setProperty(name, value);
        }
        return properties;
    }

    public static void main(String[] args) throws Exception {
        Properties properties = loadProperties(Path.of(args[0]), System.in);
        WeekCheckoutWorker worker = new WeekCheckoutWorker(properties);
        properties.clear();
        worker.finished.await();
    }
}
