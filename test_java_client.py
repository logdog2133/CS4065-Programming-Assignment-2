"""Local TCP integration tests for the Java client and the Python server."""
import codecs
import importlib
import json
import os
from pathlib import Path
import shlex
import shutil
import socket
import subprocess
import threading
import time
import unittest

import server

ROOT = Path(__file__).resolve().parent
JAVA = shlex.split(os.environ.get("JAVA", "java")) + [
    "-Dfile.encoding=UTF-8", "-cp",
    os.pathsep.join([str(ROOT / "build"), str(ROOT / "lib/gson-2.11.0.jar")]),
    "Client",
]


class Console:
    """Drives the actual Java executable while keeping stdin open between commands."""
    def __init__(self, port, username, executable=None):
        self.process = subprocess.Popen(
            JAVA if executable is None else executable,
            cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, bufsize=0,
        )
        self.output = ""
        self.condition = threading.Condition()
        self.reader = threading.Thread(target=self._read, daemon=True)
        self.reader.start()
        self.expect("Server address")
        self.send("", str(port), username)

    def _read(self):
        decoder = codecs.getincrementaldecoder("utf-8")()
        while chunk := os.read(self.process.stdout.fileno(), 4096):
            with self.condition:
                self.output += decoder.decode(chunk)
                self.condition.notify_all()

    def mark(self):
        with self.condition:
            return len(self.output)

    def send(self, *lines):
        self.process.stdin.write(("\n".join(lines) + "\n").encode("utf-8"))
        self.process.stdin.flush()

    def expect(self, text, since=0, timeout=5):
        deadline = time.monotonic() + timeout
        with self.condition:
            while text not in self.output[since:]:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise AssertionError(f"Missing {text!r}. Output:\n{self.output}")
                self.condition.wait(min(remaining, 0.1))
        return self.output[since:]

    def command(self, lines, expected):
        start = self.mark()
        self.send(*([lines] if isinstance(lines, str) else lines))
        return self.expect(expected, start)

    def close(self):
        if self.process.poll() is None:
            try:
                self.send("%exit")
                self.process.wait(timeout=5)
            except (OSError, subprocess.TimeoutExpired):
                self.process.kill()
                self.process.wait(timeout=5)
        self.process.stdin.close()
        self.reader.join(timeout=5)
        self.process.stdout.close()


class JavaClientTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if shutil.which("make"):
            subprocess.run(["make", "all"], cwd=ROOT, check=True, capture_output=True, text=True)
        elif not ((ROOT / "build/Client.class").exists()
                  and (ROOT / "lib/gson-2.11.0.jar").exists()):
            raise RuntimeError("Build the Java client using the README instructions before testing.")

    def setUp(self):
        importlib.reload(server)
        server.print = lambda *args: None
        self.listener = socket.socket()
        self.listener.bind(("127.0.0.1", 0))
        self.listener.listen()
        self.listener.settimeout(0.1)
        self.port = self.listener.getsockname()[1]
        self.stopped = threading.Event()
        self.workers = []
        self.consoles = []
        self.acceptor = None

    def tearDown(self):
        for console in self.consoles:
            console.close()
        self.stopped.set()
        self.listener.close()
        if self.acceptor:
            self.acceptor.join(timeout=5)
        for worker in self.workers:
            worker.join(timeout=5)
            self.assertFalse(worker.is_alive(), "Server worker did not shut down")

    def start_server(self):
        def accept():
            while not self.stopped.is_set():
                try:
                    connection, address = self.listener.accept()
                except socket.timeout:
                    continue
                except OSError:
                    break
                worker = threading.Thread(target=server.serve_client,
                                          args=(connection, address), daemon=True)
                self.workers.append(worker)
                worker.start()
        self.acceptor = threading.Thread(target=accept, daemon=True)
        self.acceptor.start()

    def connect(self, name):
        console = Console(self.port, name)
        self.consoles.append(console)
        console.expect("Groups:")
        return console

    def fake_server(self, callback):
        errors = []
        def run():
            try:
                self.listener.settimeout(5)
                connection, _ = self.listener.accept()
                connection.settimeout(5)
                with connection, connection.makefile("rb") as reader:
                    callback(connection, reader)
            except Exception as error:
                errors.append(error)
        thread = threading.Thread(target=run, daemon=True)
        self.workers.append(thread)
        thread.start()
        return errors

    def test_all_commands_use_existing_json_fields_and_utf8(self):
        requests = []
        def fake(connection, reader):
            requests.append(json.loads(reader.readline()))
            connection.sendall(b'{"type":"ok","action":"join","message":"Joined as alice."}\n')
            requests.extend(json.loads(line) for line in reader)
        errors = self.fake_server(fake)
        lines = ["", str(self.port), "alice", "%users", "%post", 'Quotes " and café',
                 'Body \\ path 🐱', "%message 3", "%groups", "%groupjoin 1",
                 "%groupjoin sports", "%groupusers 2", "%grouppost Music", "title", "body",
                 "%groupmessage general 3", "%groupleave Music", "%leave", "%join", "bob", "%exit"]
        result = subprocess.run(JAVA, input="\n".join(lines) + "\n", text=True,
                                encoding="utf-8", capture_output=True, timeout=10, cwd=ROOT)
        self.workers[0].join(timeout=5)
        self.assertEqual(errors, [])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(requests, [
            {"type": "join", "username": "alice"}, {"type": "users"},
            {"type": "post", "subject": 'Quotes " and café', "body": 'Body \\ path 🐱'},
            {"type": "message", "id": 3}, {"type": "groups"},
            {"type": "groupjoin", "group": 1}, {"type": "groupjoin", "group": "sports"},
            {"type": "groupusers", "group": 2},
            {"type": "grouppost", "group": "Music", "subject": "title", "body": "body"},
            {"type": "groupmessage", "group": "general", "id": 3},
            {"type": "groupleave", "group": "Music"}, {"type": "leave"},
            {"type": "join", "username": "bob"},
        ])

    def test_invalid_commands_are_rejected_and_client_continues(self):
        self.start_server()
        alice = self.connect("alice")
        for command, expected in [
            ("%message", "Usage: %message <id>"),
            ("%message xyz", "Message ID must be a positive integer."),
            ("%message 0", "Message ID must be a positive integer."),
            ("%message -1", "Message ID must be a positive integer."),
            ("%groupjoin", "Usage: %groupjoin <group>"),
            ("%groupusers 1 2", "Usage: %groupusers <group>"),
            ("%groupleave", "Usage: %groupleave <group>"),
            ("%grouppost", "Usage: %grouppost <group>"),
            ("%groupmessage 1", "Usage: %groupmessage <group> <id>"),
            ("%groupmessage 1 abc", "Message ID must be a positive integer."),
            ("%users extra", "Usage: %users"),
            ("nonsense", "Commands: %join"),
        ]:
            alice.command(command, expected)
        alice.command(["%post", " ", "body"], "Subject and body cannot be empty.")
        alice.command("%groupjoin 9999999999999999999999", "Group not found.")
        alice.command("%message 9999999999999999999999", "Message not found.")
        alice.command("%users", "Users: alice")

    def test_public_posts_history_notifications_and_unicode(self):
        self.start_server()
        alice = self.connect("alice")
        for index in range(1, 4):
            alice.command(["%post", f'post {index} "café"', f"private body {index} 🐱"],
                          f"Posted message {index}.")
        start = alice.mark()
        bob = self.connect("bob")
        alice.expect("bob joined the board.", start)
        self.assertIn('2, alice,', bob.output)
        self.assertIn('post 3 "café"', bob.output)
        self.assertNotIn('post 1 "café"', bob.output)
        self.assertNotIn("private body", bob.output)
        bob.command("%message 3", "private body 3 🐱")
        start = bob.mark()
        alice.command(["%post", "live", "live body"], "Posted message 4.")
        bob.expect("live", start)
        self.assertNotIn("live body", bob.output[start:])
        bob.command("%users", "Users: alice, bob")

    def test_group_selectors_labels_membership_and_separate_boards(self):
        self.start_server()
        alice = self.connect("alice")
        bob = self.connect("bob")
        outsider = self.connect("outsider")
        alice.command("%groupjoin 1", "[General] No previous posts.")
        bob.command("%groupjoin gEnErAl", "[General] No previous posts.")
        alice.command("%groupjoin sports", "[Sports] No previous posts.")
        for i in range(1, 4):
            alice.command(["%grouppost 1", f"group title {i}", f"group body {i}"],
                          f"[General] Server: Posted message {i} to General.")
        bob.expect("group title 3")
        bob.command("%groupmessage general 3", "group body 3")
        bob.command("%groupusers General", "[General] Users: alice, bob")
        alice.command(["%grouppost 2", "sports title", "sports body"],
                      "[Sports] Server: Posted message 1 to Sports.")
        self.assertNotIn("sports title", bob.output)
        outsider.command("%users", "Users: alice, bob, outsider")
        self.assertNotIn("group title", outsider.output)
        outsider.command("%groupmessage General 1", "You are not in that group.")
        outsider.command("%groupjoin General", "[General] Latest posts:")
        outsider.expect("group title 3")
        self.assertNotIn("group title 1", outsider.output)
        bob.command("%groupjoin 1", "You are already in that group.")
        bob.command("%groupjoin missing", "Group not found.")

    def test_leave_rejoin_disconnect_cleanup_and_name_reuse(self):
        self.start_server()
        alice = self.connect("alice")
        bob = self.connect("bob")
        for group in ("General", "Sports"):
            alice.command(f"%groupjoin {group}", f"[{group}] No previous posts.")
            bob.command(f"%groupjoin {group}", f"[{group}] No previous posts.")
        start = alice.mark()
        bob.command("%groupleave General", "[General] Server: Left group General.")
        alice.expect("bob left group General.", start)
        bob.command("%groupusers General", "You are not in that group.")
        bob.command("%groupusers Sports", "[Sports] Users: alice, bob")
        start = alice.mark()
        bob.command("%leave", "Left the public board.")
        alice.expect("bob left group Sports.", start)
        alice.expect("bob left the board.", start)
        bob.command("%users", "Join the board first.")
        bob.command(["%join", "bob"], "Joined as bob.")
        bob.command("%groupusers Sports", "You are not in that group.")
        bob.command("%groupjoin Sports", "[Sports] No previous posts.")
        start = alice.mark()
        bob.send("%exit")
        self.assertEqual(bob.process.wait(timeout=5), 0)
        alice.expect("bob left group Sports.", start)
        alice.expect("bob left the board.", start)
        replacement = self.connect("bob")
        replacement.command("%groupusers Sports", "You are not in that group.")

    def test_duplicate_username_retries_then_joins(self):
        self.start_server()
        self.connect("alice")
        bob = Console(self.port, "alice")
        self.consoles.append(bob)
        bob.expect("Username already in use.")
        bob.send(" ", "bob")
        bob.expect("Username cannot be empty.")
        bob.expect("Joined as bob.")

    def test_python_and_java_clients_interoperate(self):
        self.start_server()
        alice = self.connect("alice")
        start = alice.mark()
        python = Console(self.port, "python-user", [os.sys.executable, "-B", "-u", "client.py"])
        self.consoles.append(python)
        python.expect("Groups:")
        alice.expect("python-user joined the board.", start)
        start = alice.mark()
        python.command(["%post", "from Python", "Python body"], "Posted message 1.")
        alice.expect("from Python", start)
        alice.command("%message 1", "Python body")
        start = python.mark()
        alice.command(["%post", "from Java", "Java body"], "Posted message 2.")
        python.expect("from Java", start)
        python.command("%message 2", "Java body")
        alice.command("%groupjoin Sports", "[Sports] No previous posts.")
        python.command("%groupjoin 2", "[Sports] No previous posts.")
        alice.command(["%grouppost 2", "Java group", "Java group body"],
                      "Posted message 1 to Sports.")
        python.command("%groupmessage sports 1", "Java group body")
        python.command(["%grouppost Sports", "Python group", "Python group body"],
                       "Posted message 2 to Sports.")
        alice.command("%groupmessage 2 2", "Python group body")
        self.assertNotIn("Traceback", python.output)

    def test_fragmented_combined_invalid_and_pre_join_responses(self):
        def fake(connection, reader):
            reader.readline()
            frames = [
                {"type": "user_joined", "username": "early"},
                {"type": "new_post", "id": 1, "sender": "early", "post_date": "now", "subject": "early post"},
                {"type": "ok", "action": "join", "message": "Joined as alice."},
                {"type": "groups", "groups": [{"id": 2, "name": "Sports"}]},
                {"type": "user_joined", "group": 2, "username": "bob"},
                {"type": "users", "group": 2, "users": ["alice", "bob"]},
                {"type": "message", "group": 2, "id": 3, "sender": "bob", "post_date": "now",
                 "subject": '"café"', "body": "body 🐱\nsecond line"},
                {"type": "history", "group": 99, "messages": []},
                {"type": "user_left", "group": 2, "username": "bob"},
            ]
            connection.sendall(b'not-json\n[]\nnull\n{}\n')
            payload = "".join(json.dumps(frame, ensure_ascii=False) + "\n" for frame in frames).encode()
            # Split within an actual multibyte UTF-8 character and combine the remaining frames.
            split = payload.index("é".encode()) + 1
            connection.sendall(payload[:split])
            connection.sendall(payload[split:])
            for _ in reader:
                pass
        errors = self.fake_server(fake)
        alice = Console(self.port, "alice")
        self.consoles.append(alice)
        alice.expect("bob left group Sports.")
        for expected in ["Received invalid JSON", "early joined the board.", "early post",
                         "Joined as alice.", "[Sports] Users: alice, bob", '[Sports] 3, bob, now, "café"',
                         "body 🐱\nsecond line", "[Group 99] No previous posts."]:
            self.assertIn(expected, alice.output)
        alice.close()
        self.workers[0].join(timeout=5)
        self.assertEqual(errors, [])

    def test_server_close_exits_without_console_input(self):
        def fake(connection, reader):
            reader.readline()
            connection.sendall(b'{"type":"ok","action":"join","message":"Joined as alice."}\n')
        errors = self.fake_server(fake)
        alice = Console(self.port, "alice")
        self.consoles.append(alice)
        self.assertEqual(alice.process.wait(timeout=5), 0)
        alice.expect("Connection closed.")
        self.assertEqual(errors, [])

    def test_server_close_while_entering_post_does_not_hang(self):
        self.start_server()
        alice = self.connect("alice")
        alice.command("%post", "Subject: ")
        with server.users_lock:
            connection = server.users["alice"]["socket"]
        connection.shutdown(socket.SHUT_RDWR)
        self.assertEqual(alice.process.wait(timeout=5), 0)
        self.assertNotIn("Exception", alice.output)

    def test_eof_during_post_exits_cleanly(self):
        self.start_server()
        alice = self.connect("alice")
        alice.command("%post", "Subject: ")
        alice.process.stdin.close()
        self.assertEqual(alice.process.wait(timeout=5), 0)
        self.assertEqual(server.messages, {})

    def test_invalid_ports_and_connection_failure(self):
        for port, expected in [("abc", "Port must be an integer."),
                               ("0", "Port must be between 1 and 65535."),
                               ("65536", "Port must be between 1 and 65535.")]:
            result = subprocess.run(JAVA, input=f"\n{port}\n", text=True,
                                    capture_output=True, timeout=5, cwd=ROOT)
            self.assertIn(expected, result.stdout)
            self.assertEqual(result.returncode, 0)
        port = self.port
        self.listener.close()
        result = subprocess.run(JAVA, input=f"\n{port}\n", text=True,
                                capture_output=True, timeout=10, cwd=ROOT)
        self.assertIn("Connection failed or ended:", result.stdout)
        self.assertEqual(result.returncode, 0)


if __name__ == "__main__":
    unittest.main()
