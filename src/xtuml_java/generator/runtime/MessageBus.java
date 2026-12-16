package xtuml_java.generator.runtime;

import java.util.Queue;
import java.util.concurrent.ConcurrentLinkedQueue;

/** Queue boundary for messages sent across xtUML interface ports. */
public final class MessageBus {
    private static final Queue<InterComponentMessage> QUEUE = new ConcurrentLinkedQueue<InterComponentMessage>();

    private MessageBus() {
    }

    public static void send(String interfaceName, Event message) {
        QUEUE.add(new InterComponentMessage(interfaceName, message));
        Ops.logInfo("message " + interfaceName + "::" + message);
    }

    public static InterComponentMessage poll() {
        return QUEUE.poll();
    }

    public static boolean hasPending() {
        return !QUEUE.isEmpty();
    }

    public static int pendingCount() {
        return QUEUE.size();
    }

    public static void reset() {
        QUEUE.clear();
    }
}
