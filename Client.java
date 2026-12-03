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

// Console client for the Python bulletin board server. Requires JDK 17 or newer
public final class Client {
    private static final String HOST = "127.0.0.1"; // Default server address
    private static final int PORT = 5000; // Default server port
    private static final String COMMANDS =
            "Commands: %join, %leave, %users, %post, %message <id>, %exit\n"
            + "Group commands: %groups, %groupjoin <group>, %groupusers <group>, "
            + "%grouppost <group>, %groupmessage <group> <id>, %groupleave <group>";

    // Records hold input, server responses, and disconnect notices until the main thread handles them
    private record InputLine(String line) {}
    private record ServerLine(String line) {}
    private record Disconnected(String reason) {}
    private enum InputEnd { INSTANCE } // Marks the end of console input

    private final BlockingQueue<Object> events = new LinkedBlockingQueue<>(); // Shared queue for input and server events
    private final Queue<String> pendingInput = new ArrayDeque<>(); // Holds typed lines until a prompt needs them
    private final ResponseHandler responses = new ResponseHandler(System.out);
    private boolean running = true; // Keeps the client accepting input until exit or disconnect
    private boolean inputEnded; // True after console input closes
    private boolean awaitingJoin; // True while waiting for the first join request to finish
    private Boolean joinResult; // Null while waiting, true if accepted, false if rejected
    private ServerConnection connection;

    // Only main thread updates client state; worker threads supply events
    private void processEvent() throws InterruptedException {
        Object event = events.take(); // Wait for the next input line or server event
        if (event instanceof InputLine input) {
            pendingInput.add(input.line()); // Save input even if a server response is still pending
        } else if (event instanceof InputEnd) {
            inputEnded = true;
        } else if (event instanceof Disconnected closed) {
            System.out.println("\n" + closed.reason());
            running = false; // Stop prompting when the server connection ends
        } else if (event instanceof ServerLine incoming) {
            try {
                JsonObject response = ServerConnection.decode(incoming.line()); // Convert the JSON line to an object
                responses.display(response); // Display notifications and request results
                String type = response.get("type").getAsString();
                // Only a join confirmation or error finishes the initial join attempt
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
                // Skip invalid JSON or missing fields and keep receiving
                System.out.println("\nReceived invalid JSON or response from server.");
            }
        }
    }

    // Prompts for input while still handling server messages and disconnects
    private String prompt(String label) throws InterruptedException {
        System.out.print(label);
        System.out.flush(); // Show the prompt before waiting for input
        while (running && pendingInput.isEmpty() && !inputEnded) {
            processEvent();
        }
        return running && !pendingInput.isEmpty() ? pendingInput.remove() : null; // Null means input or connection ended
    }

    // Reads console input on a separate thread so a blocked prompt doesn't stop receiving
    private void startInput() {
        Thread input = new Thread(() -> {
            BufferedReader reader = new BufferedReader(
                    new InputStreamReader(System.in, StandardCharsets.UTF_8));
            try {
                String line;
                while ((line = reader.readLine()) != null) {
                    events.add(new InputLine(line)); // Pass each complete input line to the main thread
                }
            } catch (IOException error) {
                // Closed console handled same as EOF. Main thread cleans up
            } finally {
                events.add(InputEnd.INSTANCE); // Let the main thread know there is no more input
            }
        }, "console-input");
        input.setDaemon(true); // Blocked terminal read shouldn't prevent disconnecting
        input.start(); // Start reading without blocking the main thread
    }

    // Receiving functionality reads complete server messages and adds them to the event queue
    private Thread startReceiver() {
        Thread receiver = new Thread(() -> {
            try {
                String line;
                while ((line = connection.readLine()) != null) { // Read until the server closes its sending side
                    events.add(new ServerLine(line));
                }
                events.add(new Disconnected("Connection closed."));
            } catch (IOException error) { // Report connection or text decoding errors
                events.add(new Disconnected("Connection ended: " + error.getMessage()));
            }
        }, "server-receiver");
        receiver.setDaemon(true); // Receiving thread doesn't keep the process running after main ends
        receiver.start();
        return receiver;
    }

    // Creates a request with the type field used by every server command
    private static JsonObject request(String type) {
        JsonObject request = new JsonObject();
        request.addProperty("type", type);
        return request;
    }

    // Groups can be picked by ID or name, so digits are sent as a number
    private static void addGroup(JsonObject request, String group) {
        if (group.matches("[0-9]+")) {
            request.addProperty("group", new BigInteger(group)); // Large IDs can still be rejected by the server
        } else {
            request.addProperty("group", group);
        }
    }

    // Converts a message ID and rejects anything that isn't a positive integer
    private static BigInteger messageId(String value) {
        try {
            BigInteger id = new BigInteger(value); // Convert before sending the ID to the server
            if (id.signum() > 0) {
                return id;
            }
        } catch (NumberFormatException error) {
            // Share same validation message for every invalid ID
        }
        System.out.println("Message ID must be a positive integer.");
        return null;
    }

    // Initial join functionality keeps asking for a username until the server accepts it
    private boolean join() throws IOException, InterruptedException {
        while (running) {
            String username = prompt("Enter a username: ");
            if (username == null) { // Input or connection ended before a username was entered
                return false;
            }
            if (username.isBlank()) { // Username must contain something besides spaces
                System.out.println("Username cannot be empty.");
                continue;
            }
            JsonObject request = request("join");
            request.addProperty("username", username.strip()); // Remove surrounding spaces from the username
            awaitingJoin = true;
            joinResult = null; // Clear the result of any previous attempt
            connection.sendRequest(request);
            while (running && joinResult == null) {
                processEvent(); // Show notifications without mistaking for the join reply
            }
            awaitingJoin = false;
            if (Boolean.TRUE.equals(joinResult)) { // Stop asking once the join is confirmed
                return true;
            }
        }
        return false;
    }

    // Command handling checks the arguments, prompts for extra fields, and sends the request
    private void command(String command) throws IOException, InterruptedException {
        if (command.isEmpty()) { // Ignore blank commands
            return;
        }
        String[] parts = command.split("\\s+"); // Separate the command from its group or message ID
        String name = parts[0];
        int arguments;
        // Each command needs zero, one, or two arguments after its name
        switch (name) {
            case "%exit", "%join", "%leave", "%users", "%post", "%groups" -> arguments = 0;
            case "%message", "%groupjoin", "%groupusers", "%groupleave", "%grouppost" -> arguments = 1;
            case "%groupmessage" -> arguments = 2;
            default -> {
                // Display supported commands if the input doesn't match
                System.out.println(COMMANDS);
                return;
            }
        }
        if (parts.length != arguments + 1) { // Reject missing or extra arguments
            String usage = name.equals("%message") ? " <id>"
                    : name.equals("%groupmessage") ? " <group> <id>"
                    : arguments == 1 ? " <group>" : "";
            System.out.println("Usage: " + name + usage);
            return;
        }
        if (name.equals("%exit")) { // Exit the command loop and run connection cleanup
            running = false;
            return;
        }

        JsonObject request = request(name.substring(1)); // Request type is the command without the %
        // Public and group message requests use the same id field
        if (name.equals("%message") || name.equals("%groupmessage")) {
            BigInteger id = messageId(parts[parts.length - 1]);
            if (id == null) {
                return;
            }
            request.addProperty("id", id);
        }
        if (arguments > 0 && !name.equals("%message")) { // Group commands take the group before any message ID
            addGroup(request, parts[1]);
        }
        // Join functionality lets the user request another join after leaving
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
        // Public and group posts prompt for the subject and body separately
        if (name.equals("%post") || name.equals("%grouppost")) {
            String subject = prompt("Subject: ");
            if (subject == null) {
                return;
            }
            String body = prompt("Body: ");
            if (body == null) {
                return;
            }
            if (subject.isBlank() || body.isBlank()) { // Both fields need something besides spaces
                System.out.println("Subject and body cannot be empty.");
                return;
            }
            request.addProperty("subject", subject);
            request.addProperty("body", body);
        }
        // Leave, users, and groups only need their request type; leaving keeps the connection open
        if (running) {
            connection.sendRequest(request);
        }
    }

    // Main client functionality connects to the server, joins the board, and handles commands
    private void run() throws InterruptedException {
        startInput();
        String host = prompt("Server address [" + HOST + "]: ");
        if (host == null) {
            return;
        }
        host = host.isBlank() ? HOST : host.strip(); // Blank input uses the default address
        String portText = prompt("Server port [" + PORT + "]: ");
        if (portText == null) {
            return;
        }
        // Use the port from input or fall back to the default
        int port;
        try {
            port = portText.isBlank() ? PORT : Integer.parseInt(portText.strip());
        } catch (NumberFormatException error) { // Port input couldn't be converted to an int
            System.out.println("Port must be an integer.");
            return;
        }
        if (port < 1 || port > 65535) { // Check for a valid port range
            System.out.println("Port must be between 1 and 65535.");
            return;
        }
        Thread receiver = null;
        try (ServerConnection connected = new ServerConnection(host, port)) { // Close the socket when handling finishes
            connection = connected;
            System.out.println("Connected to " + host + ":" + port);
            receiver = startReceiver(); // Receive notifications while joining and entering commands
            if (join()) {
                System.out.println(COMMANDS);
                while (running) {
                    String command = prompt("> ");
                    if (command == null) {
                        break;
                    }
                    command(command.strip()); // Remove surrounding spaces before checking the command
                }
            }
        } catch (IOException error) { // Report connection failure or a failed send and exit
            System.out.println("Connection failed or ended: " + error.getMessage());
        } finally {
            running = false;
            if (receiver != null) {
                receiver.join(); // Wait for receiving to finish after the socket closes
            }
        }
    }

    // Starts the client and preserves the interrupt flag if the main thread is interrupted
    public static void main(String[] args) {
        try {
            new Client().run();
        } catch (InterruptedException error) {
            Thread.currentThread().interrupt();
        }
    }
}
