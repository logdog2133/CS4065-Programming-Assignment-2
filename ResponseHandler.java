import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import java.io.PrintStream;
import java.util.HashMap;
import java.util.Map;
import java.util.StringJoiner;

// Displays public and private board responses using the same labels as client.py.
public final class ResponseHandler {
    private final Map<Integer, String> groupNames = new HashMap<>();
    private final PrintStream output;

    public ResponseHandler(PrintStream output) {
        this.output = output;
    }

    private static String text(JsonObject object, String field) {
        JsonElement value = object.get(field);
        if (value == null || !value.isJsonPrimitive()) {
            throw new IllegalArgumentException("Missing or invalid field: " + field);
        }
        return value.getAsString();
    }

    private static String summary(JsonObject message) {
        return text(message, "id") + ", " + text(message, "sender") + ", "
                + text(message, "post_date") + ", " + text(message, "subject");
    }

    public void display(JsonObject response) {
        String type = text(response, "type");
        String group = null;
        if (response.has("group")) {
            int id = response.get("group").getAsInt();
            group = groupNames.getOrDefault(id, "Group " + id);
        }
        String tag = group == null ? "" : "[" + group + "] ";
        String place = group == null ? "the board" : "group " + group;

        switch (type) {
            case "user_joined", "user_left" -> output.println("\n"
                    + text(response, "username")
                    + (type.equals("user_joined") ? " joined " : " left ") + place + ".");
            case "users" -> {
                StringJoiner names = new StringJoiner(", ");
                for (JsonElement user : response.getAsJsonArray("users")) {
                    names.add(user.getAsString());
                }
                output.println("\n" + tag + "Users: " + (names.length() == 0 ? "(none)" : names));
            }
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
                groupNames.clear();
                groupNames.putAll(updated);
                output.println("\nGroups: " + names);
            }
            case "new_post", "message" -> {
                output.println("\n" + tag + summary(response));
                if (type.equals("message")) {
                    output.println(text(response, "body"));
                }
            }
            case "history" -> {
                JsonArray messages = response.getAsJsonArray("messages");
                if (messages.isEmpty()) {
                    output.println("\n" + tag + "No previous posts.");
                } else {
                    output.println("\n" + tag + "Latest posts:");
                    for (JsonElement message : messages) {
                        output.println(summary(message.getAsJsonObject()));
                    }
                }
            }
            default -> output.println("\n" + tag + "Server: "
                    + (response.has("message") ? text(response, "message") : response));
        }
    }
}
