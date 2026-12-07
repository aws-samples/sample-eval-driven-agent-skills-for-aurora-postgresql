import java.util.concurrent.*;
import java.util.concurrent.atomic.*;

/** Exercise the actual shutdown helper with a request blocked before its client receipt. */
public final class TrafficDrainCheck {
    public static void main(String[] args) throws Exception {
        AtomicBoolean accepting = new AtomicBoolean(true);
        AtomicBoolean completed = new AtomicBoolean(false);
        AtomicBoolean interrupted = new AtomicBoolean(false);
        CountDownLatch entered = new CountDownLatch(1);
        CountDownLatch release = new CountDownLatch(1);
        ExecutorService requests = Executors.newSingleThreadExecutor();
        ExecutorService controller = Executors.newSingleThreadExecutor();
        requests.submit(() -> {
            entered.countDown();
            try {
                release.await();
                completed.set(true);
            } catch (InterruptedException e) {
                interrupted.set(true);
            }
        });
        try {
            if (!entered.await(2, TimeUnit.SECONDS)) throw new AssertionError("No in-flight request");
            Future<Boolean> drain = controller.submit(
                () -> MidweekWorker.drainTraffic(accepting, requests, 5, TimeUnit.SECONDS));
            long deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(2);
            while (accepting.get() && System.nanoTime() < deadline) Thread.sleep(1);
            if (accepting.get() || drain.isDone() || interrupted.get())
                throw new AssertionError("Shutdown interrupted or skipped the in-flight request");
            release.countDown();
            if (!drain.get(2, TimeUnit.SECONDS) || !completed.get() || interrupted.get())
                throw new AssertionError("The client result did not finish before draining");
        } finally {
            release.countDown();
            requests.shutdownNow();
            controller.shutdownNow();
        }

        ExecutorService stuck = Executors.newSingleThreadExecutor();
        CountDownLatch blocked = new CountDownLatch(1);
        CountDownLatch started = new CountDownLatch(1);
        stuck.submit(() -> {
            started.countDown();
            try { blocked.await(); } catch (InterruptedException ignored) {}
        });
        try {
            if (!started.await(2, TimeUnit.SECONDS)) throw new AssertionError("No blocked request");
            if (MidweekWorker.drainTraffic(new AtomicBoolean(true), stuck, 10, TimeUnit.MILLISECONDS))
                throw new AssertionError("A timed-out drain was incorrectly reported complete");
        } finally {
            blocked.countDown();
            stuck.shutdownNow();
        }
        System.out.println("PASS: in-flight receipts drain before closure; deadline failure is explicit.");
    }
}
