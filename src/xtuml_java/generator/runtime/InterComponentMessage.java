package xtuml_java.generator.runtime;

/** Message published through an xtUML required interface port. */
public final class InterComponentMessage {
    private final String interfaceName;
    private final Event message;

    InterComponentMessage(String interfaceName, Event message) {
        this.interfaceName = interfaceName;
        this.message = message;
    }

    public String getInterfaceName() {
        return interfaceName;
    }

    public Event getMessage() {
        return message;
    }
}
