import contextlib
import io
import json
import socket
import subprocess
import sys
import threading
import unittest

import client


# Runs the real client against a fake server and checks what it sends and prints
class ClientTest(unittest.TestCase):
    # Types the given lines into client.py and returns every request it sent after joining
    def run_client(self, typed_lines):
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0)) # Any free port
            listener.listen()
            port = listener.getsockname()[1]
            requests = []

            def fake_server():
                connection, _ = listener.accept()

                with connection, connection.makefile("rw", encoding="utf-8") as stream:
                    stream.readline() # The join request
                    stream.write(json.dumps({"type": "ok", "action": "join", "message": "Joined as alice."}) + "\n")
                    stream.flush()
                    requests.extend(json.loads(line) for line in stream) # Everything sent until the client exits

            server_thread = threading.Thread(target=fake_server, daemon=True)
            server_thread.start()
            typed = "\n".join(["", str(port), "alice"] + typed_lines) + "\n"
            result = subprocess.run(
                [sys.executable, "-B", "client.py"],
                input=typed,
                capture_output=True,
                text=True,
                timeout=10
            )
            server_thread.join(timeout=5)

        return requests, result.stdout

    # Feeds server lines straight into the receiving loop and returns what it printed
    def display(self, responses):
        output = io.StringIO()

        with contextlib.redirect_stdout(output):
            client.receive_messages(io.StringIO("".join(json.dumps(response) + "\n" for response in responses)))

        return [line for line in output.getvalue().splitlines() if line][:-1]

    def test_group_commands_send_group_requests(self):
        requests, _ = self.run_client([
            "%groups",
            "%groupjoin 1",
            "%groupjoin sports",
            "%groupusers 2",
            "%grouppost 1",
            "hi team",
            "group 1 only",
            "%groupmessage general 3",
            "%groupleave Music"
        ])

        self.assertEqual(requests, [
            {"type": "groups"},
            {"type": "groupjoin", "group": 1},
            {"type": "groupjoin", "group": "sports"},
            {"type": "groupusers", "group": 2},
            {"type": "grouppost", "group": 1, "subject": "hi team", "body": "group 1 only"},
            {"type": "groupmessage", "group": "general", "id": 3},
            {"type": "groupleave", "group": "Music"}
        ])

    def test_group_commands_need_their_arguments(self):
        requests, output = self.run_client([
            "",
            "%groupjoin",
            "%groupusers 1 2",
            "%groupleave",
            "%grouppost",
            "%groupmessage 1",
            "%groupmessage 1 x",
            "%groups"
        ])

        self.assertEqual(requests, [{"type": "groups"}]) # Still running after every bad command
        for usage in [
            "Usage: %groupjoin <group>",
            "Usage: %groupusers <group>",
            "Usage: %groupleave <group>",
            "Usage: %grouppost <group>",
            "Usage: %groupmessage <group> <id>",
            "Message ID must be an integer."
        ]:
            self.assertIn(usage, output)

    def test_group_responses_show_group_name(self):
        printed = self.display([
            {"type": "groups", "groups": [{"id": 1, "name": "General"}, {"id": 2, "name": "Sports"}]},
            {"type": "user_joined", "group": 1, "username": "bob"},
            {"type": "user_left", "group": 2, "username": "bob"},
            {"type": "users", "group": 1, "users": ["alice", "bob"]},
            {"type": "new_post", "group": 1, "id": 1, "sender": "bob", "post_date": "2026-12-01T20:00:00Z", "subject": "hi"},
            {"type": "message", "group": 1, "id": 1, "sender": "bob", "post_date": "2026-12-01T20:00:00Z", "subject": "hi", "body": "hello"},
            {"type": "history", "group": 2, "messages": []},
            {"type": "history", "group": 1, "messages": [{"id": 1, "sender": "bob", "post_date": "2026-12-01T20:00:00Z", "subject": "hi"}]}
        ])

        self.assertEqual(printed, [
            "Groups: 1 General, 2 Sports",
            "bob joined group General.",
            "bob left group Sports.",
            "[General] Users: alice, bob",
            "[General] 1, bob, 2026-12-01T20:00:00Z, hi",
            "[General] 1, bob, 2026-12-01T20:00:00Z, hi",
            "hello",
            "[Sports] No previous posts.",
            "[General] Latest posts:",
            "1, bob, 2026-12-01T20:00:00Z, hi"
        ])

    def test_board_responses_are_unchanged(self):
        printed = self.display([
            {"type": "user_joined", "username": "bob"},
            {"type": "user_left", "username": "bob"},
            {"type": "users", "users": []},
            {"type": "new_post", "id": 1, "sender": "bob", "post_date": "2026-12-01T20:00:00Z", "subject": "hi"},
            {"type": "history", "messages": []},
            {"type": "error", "message": "Group not found."}
        ])

        self.assertEqual(printed, [
            "bob joined the board.",
            "bob left the board.",
            "Users: (none)",
            "1, bob, 2026-12-01T20:00:00Z, hi",
            "No previous posts.",
            "Server: Group not found."
        ])


if __name__ == "__main__":
    unittest.main()
