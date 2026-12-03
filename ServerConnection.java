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

// Owns the TCP connection and the newline-delimited JSON protocol.
public final class ServerConnection implements Closeable {
    private static final Gson JSON = new GsonBuilder()
            .setStrictness(Strictness.STRICT).disableHtmlEscaping().create();
    private final Socket socket = new Socket();
    private final BufferedReader reader;
    private final BufferedWriter writer;

    public ServerConnection(String host, int port) throws IOException {
        try {
            socket.connect(new InetSocketAddress(host, port), 5000);
            reader = new BufferedReader(new InputStreamReader(socket.getInputStream(),
                    StandardCharsets.UTF_8.newDecoder()
                            .onMalformedInput(CodingErrorAction.REPORT)
                            .onUnmappableCharacter(CodingErrorAction.REPORT)));
            writer = new BufferedWriter(new OutputStreamWriter(
                    socket.getOutputStream(), StandardCharsets.UTF_8));
        } catch (IOException | RuntimeException error) {
            socket.close();
            throw error;
        }
    }

    public synchronized void sendRequest(JsonObject request) throws IOException {
        writer.write(JSON.toJson(request));
        writer.write('\n');
        writer.flush(); // Each request must reach the server before waiting for a reply.
    }

    public String readLine() throws IOException {
        return reader.readLine(); // Handles both fragmented and combined TCP packets.
    }

    public static JsonObject decode(String line) {
        JsonObject response = JSON.fromJson(line, JsonObject.class);
        if (response == null) {
            throw new IllegalArgumentException("Response must be a JSON object.");
        }
        return response;
    }

    @Override
    public void close() throws IOException {
        socket.close(); // Also unblocks the receiver if it is waiting for a line.
    }
}
