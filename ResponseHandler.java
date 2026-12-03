import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import java.io.PrintStream;
import java.util.HashMap;
import java.util.Map;
import java.util.StringJoiner;

// Response handling displays public board messages and labels private group messages
public final class ResponseHandler {
    private final Map<Integer, String> groupNames = new HashMap<>(); // Group IDs mapped to names from the server
    private final PrintStream output; // Where server responses are printed

    // Sets the output stream used for response text
    public ResponseHandler(PrintStream output) {
        this.output = output;
    }

    // Gets a response field as text and rejects missing or invalid values
    private static String text(JsonObject object, String field) {
        JsonElement value = object.get(field);
        if (value == null || !value.isJsonPrimitive()) {
            throw new IllegalArgumentException("Missing or invalid field: " + field);
        }
        return value.getAsString();
    }

    // Builds a post summary without including the message body
    private static String summary(JsonObject message) {
        return text(message, "id") + ", " + text(message, "sender") + ", "
                + text(message, "post_date") + ", " + text(message, "subject");
    }

    // Checks the response type and displays its fields in the matching format
    public void display(JsonObject response) {
        String type = text(response, "type"); // Check which kind of response was received
        String group = null;
        if (response.has("group")) { // Only set for responses about a group
            int id = response.get("group").getAsInt();
            group = groupNames.getOrDefault(id, "Group " + id); // Keep a group label even before its name is known
        }
        String tag = group == null ? "" : "[" + group + "] "; // Marks group responses so they stand out from the board
        String place = group == null ? "the board" : "group " + group; // Where a join or leave happened

        switch (type) {
            // Display notifications when another user joins or leaves the board or a group
            case "user_joined", "user_left" -> output.println("\n"
                    + text(response, "username")
                    + (type.equals("user_joined") ? " joined " : " left ") + place + ".");
            case "users" -> {
                StringJoiner names = new StringJoiner(", "); // Separate usernames with commas
                for (JsonElement user : response.getAsJsonArray("users")) {
                    names.add(user.getAsString());
                }
                output.println("\n" + tag + "Users: " + (names.length() == 0 ? "(none)" : names));
            }
            // Group list arrives after joining and when requested, and its names are kept for later responses
            case "groups" -> {
                Map<Integer, String> updated = new HashMap<>();
                StringJoiner names = new StringJoiner(", ");
                for (JsonElement element : response.getAsJsonArray("groups")) {
                    JsonObject item = element.getAsJsonObject();
                    int id = item.get("id").getAsInt();
                    String name = text(item, "name");
                    updated.put(id, name);
                    names.add(id + " " + name);
                }
                groupNames.clear(); // Replace the old mapping after reading the complete group list
                groupNames.putAll(updated);
                output.println("\nGroups: " + names);
            }
            // New post notifications show a summary, while requested messages also show the body
            case "new_post", "message" -> {
                output.println("\n" + tag + summary(response));
                if (type.equals("message")) {
                    output.println(text(response, "body"));
                }
            }
            // History contains recent post summaries sent after joining
            case "history" -> {
                JsonArray messages = response.getAsJsonArray("messages");
                if (messages.isEmpty()) {
                    output.println("\n" + tag + "No previous posts.");
                } else {
                    output.println("\n" + tag + "Latest posts:");
                    for (JsonElement message : messages) { // Display each recent post
                        output.println(summary(message.getAsJsonObject()));
                    }
                }
            }
            // Display confirmations, error messages, and any other server responses
            default -> output.println("\n" + tag + "Server: "
                    + (response.has("message") ? text(response, "message") : response));
        }
    }
}
