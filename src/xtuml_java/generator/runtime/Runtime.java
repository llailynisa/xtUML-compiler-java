package xtuml_java.generator.runtime;
import java.util.ArrayDeque;
import java.util.ArrayList;
import java.util.Deque;
import java.util.List;

/**
 * Mesin event: antrean event dengan prioritas untuk event-ke-diri-sendiri.
 * Setelah setiap action (dispatch) selesai, batas bawah multiplisitas dicek lewat Relationships.validate().
 */
public final class Runtime {
    private static final int MAX_EVENTS = 100000;

    private static final class Pending {
        final XtumlObject target;
        final Event event;
        final XtumlObject sender;
        final long dueAtNanos;

        Pending(XtumlObject target, Event event, XtumlObject sender, long dueAtNanos) {
            this.target = target;
            this.event = event;
            this.sender = sender;
            this.dueAtNanos = dueAtNanos;
        }
    }

    private static final Deque<Pending> SELF_QUEUE = new ArrayDeque<Pending>();
    private static final Deque<Pending> NORMAL_QUEUE = new ArrayDeque<Pending>();
    private static final List<Pending> DELAYED_QUEUE = new ArrayList<Pending>();
    private static XtumlObject current = null;
    private static XtumlObject currentSender = null;
    private static int processed = 0;

    private Runtime() {
    }

    /** generate Event to target; event ke diri sendiri diproses lebih dulu daripada event lain. */
    public static void generate(XtumlObject target, Event event) {
        if (target == null) {
            Ops.logFailure("generate " + event.getName() + " ke instance kosong diabaikan");
            return;
        }
        if (target.isDeleted()) {
            Ops.logFailure("generate " + event.getName() + " ke instance terhapus (" + target.describe() + ") diabaikan");
            return;
        }
        Pending p = new Pending(target, event, current, 0);
        if (current != null && current == target) {
            SELF_QUEUE.addLast(p);
        } else {
            NORMAL_QUEUE.addLast(p);
        }
    }

    /** Schedules an event after delay milliseconds. */
    public static void generateDelayed(XtumlObject target, Event event, double delay) {
        if (Double.isNaN(delay) || Double.isInfinite(delay) || delay < 0) {
            throw new IllegalArgumentException("Durasi event harus berupa angka finite dan tidak negatif");
        }
        if (delay == 0) {
            generate(target, event);
            return;
        }
        if (target == null) {
            Ops.logFailure("generate " + event.getName() + " ke instance kosong diabaikan");
            return;
        }
        if (target.isDeleted()) {
            Ops.logFailure("generate " + event.getName() + " ke instance terhapus (" + target.describe() + ") diabaikan");
            return;
        }
        if (delay > Long.MAX_VALUE / 1_000_000.0) {
            throw new IllegalArgumentException("Durasi event terlalu besar");
        }
        long delayNanos = (long) (delay * 1_000_000.0);
        long now = System.nanoTime();
        long dueAtNanos = now + delayNanos;
        if (dueAtNanos < now) {
            throw new IllegalArgumentException("Durasi event terlalu besar");
        }
        DELAYED_QUEUE.add(new Pending(target, event, current, dueAtNanos));
    }

    public static XtumlObject sender() {
        return currentSender;
    }

    public static boolean hasPending() {
        return !SELF_QUEUE.isEmpty() || !NORMAL_QUEUE.isEmpty() || !DELAYED_QUEUE.isEmpty();
    }

    public static int pendingCount() {
        return SELF_QUEUE.size() + NORMAL_QUEUE.size() + DELAYED_QUEUE.size();
    }

    /** Memproses semua event sampai antrean kosong. */
    public static void run() {
        Relationships.validate();
        while (hasPending()) {
            Pending p;
            if (!SELF_QUEUE.isEmpty()) {
                p = SELF_QUEUE.pollFirst();
            } else if (!NORMAL_QUEUE.isEmpty()) {
                p = NORMAL_QUEUE.pollFirst();
            } else {
                p = takeNextDelayed();
            }
            if (p.target.isDeleted()) {
                Ops.logFailure("event " + p.event.getName() + " untuk instance terhapus diabaikan");
                continue;
            }
            if (++processed > MAX_EVENTS) {
                throw new IllegalStateException("Batas jumlah event terlampaui (kemungkinan loop tak hingga)");
            }
            current = p.target;
            currentSender = p.sender;
            try {
                p.target.dispatch(p.event);
            } finally {
                current = null;
                currentSender = null;
            }
            Relationships.validate();
        }
    }

    private static Pending takeNextDelayed() {
        int nextIndex = 0;
        for (int i = 1; i < DELAYED_QUEUE.size(); i++) {
            if (DELAYED_QUEUE.get(i).dueAtNanos < DELAYED_QUEUE.get(nextIndex).dueAtNanos) {
                nextIndex = i;
            }
        }
        Pending next = DELAYED_QUEUE.remove(nextIndex);
        long remainingNanos = next.dueAtNanos - System.nanoTime();
        if (remainingNanos > 0) {
            try {
                long millis = remainingNanos / 1_000_000L;
                int nanos = (int) (remainingNanos % 1_000_000L);
                Thread.sleep(millis, nanos);
            } catch (InterruptedException ex) {
                Thread.currentThread().interrupt();
                throw new IllegalStateException("Menunggu event tertunda terinterupsi", ex);
            }
        }
        return next;
    }

    public static void reset() {
        SELF_QUEUE.clear();
        NORMAL_QUEUE.clear();
        DELAYED_QUEUE.clear();
        current = null;
        currentSender = null;
        processed = 0;
    }
}