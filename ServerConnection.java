import com.google.gson.Gson;
import com.google.gson.GsonBuilder;
import com.google.gson.JsonObject;
import com.google.gson.Strictness;
import java.io.BufferedReader;
import java.io.BufferedWriter;
import java.io.Closeable;
import java.io.IOException;
import java.io.InputStreamReader;
import java.io.OutputStreamWriter;
import java.net.InetSocketAddress;
import java.net.Socket;
import java.nio.charset.CodingErrorAction;
import java.nio.charset.StandardCharsets;

// Connection handling uses TCP sockets and JSON messages ending with a newline
public final class ServerConnection implements Closeable {
    // Use strict JSON parsing and keep characters such as < and > readable in outgoing text
    private static final Gson JSON = new GsonBuilder()
            .setStrictness(Strictness.STRICT).disableHtmlEscaping().create();
    private final Socket socket = new Socket(); // TCP socket for this client
    private final BufferedReader reader; // Reads server messages one line at a time
    private final BufferedWriter writer; // Writes requests as UTF-8 text

    // Connects to the selected server and prepares the input and output streams
    public ServerConnection(String host, int port) throws IOException {
        try {
            socket.connect(new InetSocketAddress(host, port), 5000); // Wait up to five seconds for the connection
            // Report invalid UTF-8 instead of replacing it with unreadable characters
            reader = new BufferedReader(new InputStreamReader(socket.getInputStream(),
                    StandardCharsets.UTF_8.newDecoder()
                            .onMalformedInput(CodingErrorAction.REPORT)
                            .onUnmappableCharacter(CodingErrorAction.REPORT)));
            writer = new BufferedWriter(new OutputStreamWriter(
                    socket.getOutputStream(), StandardCharsets.UTF_8));
        } catch (IOException | RuntimeException error) {
            socket.close(); // Release the socket if connecting or setting up the streams fails
            throw error;
        }
    }

    // Main function for sending requests. The lock keeps writes from overlapping
    public synchronized void sendRequest(JsonObject request) throws IOException {
        writer.write(JSON.toJson(request)); // Convert the request to JSON
        writer.write('\n'); // Newline marks the end of the request
        writer.flush(); // Send the buffered request before waiting for a reply
    }

    // Reads one complete message even if TCP splits or combines messages between reads
    public String readLine() throws IOException {
        return reader.readLine(); // Null means the server closed its sending side
    }

    // Converts a JSON line to an object so response fields can be accessed by name
    public static JsonObject decode(String line) {
        JsonObject response = JSON.fromJson(line, JsonObject.class); // Reject invalid JSON or a non-object response
        if (response == null) {
            throw new IllegalArgumentException("Response must be a JSON object.");
        }
        return response;
    }

    // Closes the connection and lets a blocked receiving thread finish
    @Override
    public void close() throws IOException {
        socket.close(); // Closing the socket also closes its input and output streams
    }
}
