import importlib
import json
import socket
import threading
import unittest

import server


class PublicBoardTest(unittest.TestCase):
    def setUp(self):
        importlib.reload(server)
        server.print = lambda *args: None
        self.clients = []

    def tearDown(self):
        for client in self.clients:
            client.close()

    def connect(self):
        client_socket, server_socket = socket.socketpair()
        client_socket.settimeout(2)

        threading.Thread(
            target=server.serve_client,
            args=(server_socket, "test"),
            daemon=True
        ).start()

        client = client_socket.makefile("rw", encoding="utf-8")
        client_socket.close()
        self.clients.append(client)
        return client

    def send(self, client, message):
        client.write(json.dumps(message) + "\n")
        client.flush()

    def receive(self, client):
        return json.loads(client.readline())

    def join(self, username):
        client = self.connect()
        self.send(client, {"type": "join", "username": username})
        return client, [self.receive(client) for _ in range(3)]

    def post(self, client, subject):
        self.send(client, {"type": "post", "subject": subject, "body": f"{subject} body"})
        return self.receive(client)

    def assert_nothing_pending(self, client):
        self.send(client, {"type": "ping"})
        self.assertEqual(self.receive(client)["action"], "ping")

    def test_join_shows_earlier_users_and_last_two_posts(self):
        alice, _ = self.join("alice")
        for subject in ["first", "second", "third"]:
            self.post(alice, subject)

        _, (joined, users, history) = self.join("bob")

        self.assertEqual(joined, {"type": "ok", "action": "join", "message": "Joined as bob."})
        self.assertEqual(users, {"type": "users", "users": ["alice"]})
        self.assertEqual(history["type"], "history")
        self.assertEqual(
            [(message["id"], message["sender"], message["subject"]) for message in history["messages"]],
            [(2, "alice", "second"), (3, "alice", "third")]
        )
        self.assertNotIn("body", history["messages"][0])

    def test_join_notifies_others(self):
        alice, _ = self.join("alice")
        self.join("bob")

        self.assertEqual(self.receive(alice), {"type": "user_joined", "username": "bob"})

    def test_post_reaches_others_but_not_sender(self):
        alice, _ = self.join("alice")
        bob, _ = self.join("bob")
        self.receive(alice)

        self.assertEqual(self.post(alice, "hello")["id"], 1)

        new_post = self.receive(bob)
        self.assertRegex(new_post.pop("post_date"), r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
        self.assertEqual(new_post, {"type": "new_post", "id": 1, "sender": "alice", "subject": "hello"})
        self.assert_nothing_pending(alice)

    def test_leave_notifies_others_and_keeps_connection(self):
        alice, _ = self.join("alice")
        bob, _ = self.join("bob")
        self.receive(alice)

        self.send(bob, {"type": "leave"})

        self.assertEqual(self.receive(bob)["action"], "leave")
        self.assertEqual(self.receive(alice), {"type": "user_left", "username": "bob"})
        self.send(bob, {"type": "join", "username": "bob"})
        self.assertEqual(self.receive(bob)["action"], "join")

    def test_disconnect_notifies_others(self):
        alice, _ = self.join("alice")
        bob, _ = self.join("bob")
        self.receive(alice)

        bob.close()

        self.assertEqual(self.receive(alice), {"type": "user_left", "username": "bob"})


if __name__ == "__main__":
    unittest.main()
