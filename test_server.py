import importlib
import json
import socket
import threading
import unittest

import server


# Drives the real server through in-memory socket pairs, no port needed
class ServerTest(unittest.TestCase):
    def setUp(self):
        importlib.reload(server) # Fresh board, users, and groups for every test
        server.print = lambda *args: None # Silence the server's connection logs
        self.clients = []

    def tearDown(self):
        for client in self.clients:
            client.close()

    # Connects a new client to its own server thread, like a real connection would
    def connect(self):
        client_socket, server_socket = socket.socketpair()
        client_socket.settimeout(2) # Fail instead of hanging if an expected reply never comes

        threading.Thread(
            target=server.serve_client,
            args=(server_socket, "test"),
            daemon=True
        ).start()

        client = client_socket.makefile("rw", encoding="utf-8")
        client_socket.close() # The file wrapper now owns the socket, so closing it disconnects
        self.clients.append(client)
        return client

    def send(self, client, message):
        client.write(json.dumps(message) + "\n")
        client.flush()

    def receive(self, client):
        return json.loads(client.readline())

    # Sends a request and returns its single reply
    def request(self, client, message):
        self.send(client, message)
        return self.receive(client)

    # Returns everything that arrived before a ping's reply, which also proves the server finished earlier work
    def pending(self, client):
        self.send(client, {"type": "ping"})
        frames = []

        while (frame := self.receive(client)).get("action") != "ping":
            frames.append(frame)

        return frames

    # Joins the board and returns the ok, users, history, and groups replies
    def join(self, username):
        client = self.connect()
        self.send(client, {"type": "join", "username": username})
        frames = [self.receive(client) for _ in range(4)]
        self.pending(client)
        return client, frames

    # Joins a group and returns the ok, users, and history replies
    def groupjoin(self, client, group):
        frames = [self.request(client, {"type": "groupjoin", "group": group})]
        frames += [self.receive(client), self.receive(client)]
        self.pending(client)
        return frames

    def post(self, client, subject):
        return self.request(client, {"type": "post", "subject": subject, "body": f"{subject} body"})

    def test_join_shows_earlier_users_and_last_two_posts(self):
        alice, _ = self.join("alice")
        for subject in ["first", "second", "third"]:
            self.post(alice, subject)

        _, (joined, users, history, _) = self.join("bob")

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
        self.assertEqual(self.pending(alice), [])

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

    def test_join_lists_five_groups(self):
        _, (*_, groups) = self.join("alice")

        self.assertEqual(groups["type"], "groups")
        self.assertEqual([group["id"] for group in groups["groups"]], [1, 2, 3, 4, 5])
        for group in groups["groups"]:
            self.assertRegex(group["name"], r"^\S+$")

    def test_groups_request_lists_same_groups(self):
        alice, frames = self.join("alice")

        self.assertEqual(self.request(alice, {"type": "groups"}), frames[3])

    def test_groupjoin_shows_earlier_members(self):
        alice, _ = self.join("alice")
        bob, _ = self.join("bob")
        self.groupjoin(alice, 1)

        joined, users, history = self.groupjoin(bob, 1)

        joined.pop("message")
        self.assertEqual(joined, {"type": "ok", "action": "groupjoin", "group": 1})
        self.assertEqual(users, {"type": "users", "group": 1, "users": ["alice"]})
        self.assertEqual(history, {"type": "history", "group": 1, "messages": []})

    def test_groupjoin_by_name_ignores_case(self):
        alice, frames = self.join("alice")
        name = frames[3]["groups"][1]["name"]

        joined, _, _ = self.groupjoin(alice, name.upper())

        self.assertEqual(joined["group"], 2)

    def test_groupjoin_notifies_only_that_group(self):
        alice, _ = self.join("alice")
        carol, _ = self.join("carol")
        dave, _ = self.join("dave")
        bob, _ = self.join("bob")
        self.groupjoin(alice, 1)
        self.groupjoin(carol, 2)
        for client in (alice, carol, dave):
            self.pending(client)

        self.groupjoin(bob, 1)

        self.assertEqual(self.pending(alice), [{"type": "user_joined", "group": 1, "username": "bob"}])
        self.assertEqual(self.pending(carol), [])
        self.assertEqual(self.pending(dave), [])

    def test_groupusers_lists_only_that_group(self):
        alice, _ = self.join("alice")
        bob, _ = self.join("bob")
        carol, _ = self.join("carol")
        self.groupjoin(alice, 1)
        self.groupjoin(bob, 2)
        self.groupjoin(carol, 1)
        self.pending(alice)

        self.assertEqual(
            self.request(alice, {"type": "groupusers", "group": 1}),
            {"type": "users", "group": 1, "users": ["alice", "carol"]}
        )

    def test_user_can_join_two_groups(self):
        alice, _ = self.join("alice")
        self.groupjoin(alice, 1)
        self.groupjoin(alice, 3)

        for group in [1, 3]:
            self.assertEqual(self.request(alice, {"type": "groupusers", "group": group})["users"], ["alice"])

    def test_group_requests_need_board_join(self):
        client = self.connect()

        for kind in ["groupjoin", "groupusers"]:
            self.assertEqual(
                self.request(client, {"type": kind, "group": 1}),
                {"type": "error", "message": "Join the board first."}
            )

    def test_unknown_groups_are_rejected(self):
        alice, _ = self.join("alice")

        for group in [0, 6, "nope", None, True, []]:
            for kind in ["groupjoin", "groupusers"]:
                self.assertEqual(
                    self.request(alice, {"type": kind, "group": group}),
                    {"type": "error", "message": "Group not found."}
                )

    def test_joining_same_group_twice_is_rejected(self):
        alice, _ = self.join("alice")
        self.groupjoin(alice, 1)

        self.assertEqual(
            self.request(alice, {"type": "groupjoin", "group": 1}),
            {"type": "error", "message": "You are already in that group."}
        )

    def test_groupusers_needs_membership(self):
        alice, _ = self.join("alice")

        self.assertEqual(
            self.request(alice, {"type": "groupusers", "group": 1}),
            {"type": "error", "message": "You are not in that group."}
        )


if __name__ == "__main__":
    unittest.main()
