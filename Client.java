import com.google.gson.JsonObject;
import com.google.gson.JsonParseException;
import java.io.BufferedReader;
import java.io.IOException;
import java.io.InputStreamReader;
import java.math.BigInteger;
import java.nio.charset.StandardCharsets;
import java.util.ArrayDeque;
import java.util.Queue;
import java.util.concurrent.BlockingQueue;
import java.util.concurrent.LinkedBlockingQueue;

// Console client for the Python bulletin board server. Requires JDK 17 or newer.
public final class Client {
    private static final String HOST = "127.0.0.1";
    private static final int PORT = 5000;
    private static final String COMMANDS =
            "Commands: %join, %leave, %users, %post, %message <id>, %exit\n"
            + "Group commands: %groups, %groupjoin <group>, %groupusers <group>, "
            + "%grouppost <group>, %groupmessage <group> <id>, %groupleave <group>";

    private record InputLine(String line) {}
    private record ServerLine(String line) {}
    private record Disconnected(String reason) {}
    private enum InputEnd { INSTANCE }

    private final BlockingQueue<Object> events = new LinkedBlockingQueue<>();
    private final Queue<String> pendingInput = new ArrayDeque<>();
    private final ResponseHandler responses = new ResponseHandler(System.out);
    private boolean running = true;
    private boolean inputEnded;
    private boolean awaitingJoin;
    private Boolean joinResult;
    private ServerConnection connection;

    // Only the main thread updates client state; worker threads supply events.
    private void processEvent() throws InterruptedException {
        Object event = events.take();
        if (event instanceof InputLine input) {
            pendingInput.add(input.line());
        } else if (event instanceof InputEnd) {
            inputEnded = true;
        } else if (event instanceof Disconnected closed) {
            System.out.println("\n" + closed.reason());
            running = false;
        } else if (event instanceof ServerLine incoming) {
            try {
                JsonObject response = ServerConnection.decode(incoming.line());
                responses.display(response);
                String type = response.get("type").getAsString();
                if (awaitingJoin) {
                    if (type.equals("ok") && response.has("action")
                            && response.get("action").getAsString().equals("join")) {
                        joinResult = true;
                    } else if (type.equals("error")) {
                        joinResult = false;
                    }
                }
            } catch (JsonParseException | IllegalArgumentException | IllegalStateException
                    | NullPointerException | UnsupportedOperationException error) {
                System.out.println("\nReceived invalid JSON or response from server.");
            }
        }
    }

    private String prompt(String label) throws InterruptedException {
        System.out.print(label);
        System.out.flush();
        while (running && pendingInput.isEmpty() && !inputEnded) {
            processEvent();
        }
        return running && !pendingInput.isEmpty() ? pendingInput.remove() : null;
    }

    private void startInput() {
        Thread input = new Thread(() -> {
            BufferedReader reader = new BufferedReader(
                    new InputStreamReader(System.in, StandardCharsets.UTF_8));
            try {
                String line;
                while ((line = reader.readLine()) != null) {
                    events.add(new InputLine(line));
                }
            } catch (IOException error) {
                // Treat a closed console like EOF and let the main thread clean up.
            } finally {
                events.add(InputEnd.INSTANCE);
            }
        }, "console-input");
        input.setDaemon(true); // A blocked terminal read must not prevent disconnecting.
        input.start();
    }

    private Thread startReceiver() {
        Thread receiver = new Thread(() -> {
            try {
                String line;
                while ((line = connection.readLine()) != null) {
                    events.add(new ServerLine(line));
                }
                events.add(new Disconnected("Connection closed."));
            } catch (IOException error) {
                events.add(new Disconnected("Connection ended: " + error.getMessage()));
            }
        }, "server-receiver");
        receiver.setDaemon(true);
        receiver.start();
        return receiver;
    }

    private static JsonObject request(String type) {
        JsonObject request = new JsonObject();
        request.addProperty("type", type);
        return request;
    }

    private static void addGroup(JsonObject request, String group) {
        if (group.matches("[0-9]+")) {
            request.addProperty("group", new BigInteger(group));
        } else {
            request.addProperty("group", group);
        }
    }

    private static BigInteger messageId(String value) {
        try {
            BigInteger id = new BigInteger(value);
            if (id.signum() > 0) {
                return id;
            }
        } catch (NumberFormatException error) {
            // Share the same validation message for all invalid IDs.
        }
        System.out.println("Message ID must be a positive integer.");
        return null;
    }

    private boolean join() throws IOException, InterruptedException {
        while (running) {
            String username = prompt("Enter a username: ");
            if (username == null) {
                return false;
            }
            if (username.isBlank()) {
                System.out.println("Username cannot be empty.");
                continue;
            }
            JsonObject request = request("join");
            request.addProperty("username", username.strip());
            awaitingJoin = true;
            joinResult = null;
            connection.sendRequest(request);
            while (running && joinResult == null) {
                processEvent(); // Show notifications without mistaking them for the join reply.
            }
            awaitingJoin = false;
            if (Boolean.TRUE.equals(joinResult)) {
                return true;
            }
        }
        return false;
    }

    private void command(String command) throws IOException, InterruptedException {
        if (command.isEmpty()) {
            return;
        }
        String[] parts = command.split("\\s+");
        String name = parts[0];
        int arguments;
        switch (name) {
            case "%exit", "%join", "%leave", "%users", "%post", "%groups" -> arguments = 0;
            case "%message", "%groupjoin", "%groupusers", "%groupleave", "%grouppost" -> arguments = 1;
            case "%groupmessage" -> arguments = 2;
            default -> {
                System.out.println(COMMANDS);
                return;
            }
        }
        if (parts.length != arguments + 1) {
            String usage = name.equals("%message") ? " <id>"
                    : name.equals("%groupmessage") ? " <group> <id>"
                    : arguments == 1 ? " <group>" : "";
            System.out.println("Usage: " + name + usage);
            return;
        }
        if (name.equals("%exit")) {
            running = false;
            return;
        }

        JsonObject request = request(name.substring(1));
        if (name.equals("%message") || name.equals("%groupmessage")) {
            BigInteger id = messageId(parts[parts.length - 1]);
            if (id == null) {
                return;
            }
            request.addProperty("id", id);
        }
        if (arguments > 0 && !name.equals("%message")) {
            addGroup(request, parts[1]);
        }
        if (name.equals("%join")) {
            String username = prompt("Enter a username: ");
            if (username == null) {
                return;
            }
            if (username.isBlank()) {
                System.out.println("Username cannot be empty.");
                return;
            }
            request.addProperty("username", username.strip());
        }
        if (name.equals("%post") || name.equals("%grouppost")) {
            String subject = prompt("Subject: ");
            if (subject == null) {
                return;
            }
            String body = prompt("Body: ");
            if (body == null) {
                return;
            }
            if (subject.isBlank() || body.isBlank()) {
                System.out.println("Subject and body cannot be empty.");
                return;
            }
            request.addProperty("subject", subject);
            request.addProperty("body", body);
        }
        if (running) {
            connection.sendRequest(request);
        }
    }

    private void run() throws InterruptedException {
        startInput();
        String host = prompt("Server address [" + HOST + "]: ");
        if (host == null) {
            return;
        }
        host = host.isBlank() ? HOST : host.strip();
        String portText = prompt("Server port [" + PORT + "]: ");
        if (portText == null) {
            return;
        }
        int port;
        try {
            port = portText.isBlank() ? PORT : Integer.parseInt(portText.strip());
        } catch (NumberFormatException error) {
            System.out.println("Port must be an integer.");
            return;
        }
        if (port < 1 || port > 65535) {
            System.out.println("Port must be between 1 and 65535.");
            return;
        }
        Thread receiver = null;
        try (ServerConnection connected = new ServerConnection(host, port)) {
            connection = connected;
            System.out.println("Connected to " + host + ":" + port);
            receiver = startReceiver();
            if (join()) {
                System.out.println(COMMANDS);
                while (running) {
                    String command = prompt("> ");
                    if (command == null) {
                        break;
                    }
                    command(command.strip());
                }
            }
        } catch (IOException error) {
            System.out.println("Connection failed or ended: " + error.getMessage());
        } finally {
            running = false;
            if (receiver != null) {
                receiver.join(); // The closed socket unblocks readLine before we wait.
            }
        }
    }

    public static void main(String[] args) {
        try {
            new Client().run();
        } catch (InterruptedException error) {
            Thread.currentThread().interrupt();
        }
    }
}
