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

    def grouppost(self, client, group, subject):
        return self.request(client, {"type": "grouppost", "group": group, "subject": subject, "body": f"{subject} body"})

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

        for kind in ["groupjoin", "groupusers", "grouppost", "groupmessage", "groupleave"]:
            self.assertEqual(
                self.request(client, {"type": kind, "group": 1}),
                {"type": "error", "message": "Join the board first."}
            )

    def test_unknown_groups_are_rejected(self):
        alice, _ = self.join("alice")

        for group in [0, 6, "nope", None, True, []]:
            for kind in ["groupjoin", "groupusers", "grouppost", "groupmessage", "groupleave"]:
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

    def test_grouppost_reaches_only_that_group(self):
        alice, _ = self.join("alice")
        bob, _ = self.join("bob")
        carol, _ = self.join("carol")
        dave, _ = self.join("dave")
        self.groupjoin(alice, 1)
        self.groupjoin(bob, 1)
        self.groupjoin(carol, 2)
        for client in (alice, bob, carol):
            self.pending(client)

        posted = self.grouppost(alice, 1, "hello")

        posted.pop("message")
        self.assertEqual(posted, {"type": "ok", "action": "grouppost", "group": 1, "id": 1})
        new_post = self.receive(bob)
        self.assertRegex(new_post.pop("post_date"), r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
        self.assertEqual(new_post, {"type": "new_post", "group": 1, "id": 1, "sender": "alice", "subject": "hello"})
        for client in (alice, carol, dave):
            self.assertEqual(self.pending(client), [])

    def test_group_post_ids_count_per_group(self):
        alice, _ = self.join("alice")
        self.groupjoin(alice, 1)
        self.groupjoin(alice, 2)

        ids = [self.grouppost(alice, group, "hi")["id"] for group in [1, 1, 2]]

        self.assertEqual(ids, [1, 2, 1])

    def test_groupmessage_returns_body(self):
        alice, _ = self.join("alice")
        self.groupjoin(alice, 1)
        self.grouppost(alice, 1, "hello")

        message = self.request(alice, {"type": "groupmessage", "group": "general", "id": 1})

        message.pop("post_date")
        self.assertEqual(
            message,
            {"type": "message", "group": 1, "id": 1, "sender": "alice", "subject": "hello", "body": "hello body"}
        )

    def test_groupjoin_shows_last_two_posts_of_that_group_only(self):
        alice, _ = self.join("alice")
        self.groupjoin(alice, 1)
        self.groupjoin(alice, 2)
        for subject in ["first", "second", "third"]:
            self.grouppost(alice, 1, subject)
        self.grouppost(alice, 2, "other group")
        self.post(alice, "public")
        bob, _ = self.join("bob")

        _, _, history = self.groupjoin(bob, 1)

        self.assertEqual(history["group"], 1)
        self.assertEqual(
            [(message["id"], message["sender"], message["subject"]) for message in history["messages"]],
            [(2, "alice", "second"), (3, "alice", "third")]
        )
        self.assertNotIn("body", history["messages"][0])

    def test_group_posts_stay_off_the_public_board(self):
        alice, _ = self.join("alice")
        self.groupjoin(alice, 1)
        self.grouppost(alice, 1, "secret")

        _, (_, _, history, _) = self.join("bob")

        self.assertEqual(history["messages"], [])

    def test_group_post_and_message_need_membership(self):
        alice, _ = self.join("alice")
        carol, _ = self.join("carol")
        self.groupjoin(carol, 2)
        self.grouppost(carol, 2, "private")
        self.pending(alice)

        for message in [
            {"type": "grouppost", "group": 2, "subject": "hi", "body": "hi"},
            {"type": "groupmessage", "group": 2, "id": 1}
        ]:
            self.assertEqual(self.request(alice, message), {"type": "error", "message": "You are not in that group."})

    def test_grouppost_rejects_empty_subject_or_body(self):
        alice, _ = self.join("alice")
        self.groupjoin(alice, 1)

        for subject, body in [("", "body"), ("subject", "  "), (None, "body"), ("subject", 5)]:
            self.assertEqual(
                self.request(alice, {"type": "grouppost", "group": 1, "subject": subject, "body": body}),
                {"type": "error", "message": "Subject and body cannot be empty."}
            )

    def test_groupmessage_rejects_bad_ids(self):
        alice, _ = self.join("alice")
        self.groupjoin(alice, 1)
        self.groupjoin(alice, 2)
        self.grouppost(alice, 2, "only in group 2")

        for message_id in [0, -1, "1", True, None]:
            self.assertEqual(
                self.request(alice, {"type": "groupmessage", "group": 1, "id": message_id}),
                {"type": "error", "message": "Message ID must be a positive integer."}
            )
        for message_id in [1, 99]:
            self.assertEqual(
                self.request(alice, {"type": "groupmessage", "group": 1, "id": message_id}),
                {"type": "error", "message": "Message not found."}
            )

    def test_groupleave_replies_ok(self):
        alice, _ = self.join("alice")
        self.groupjoin(alice, 2)

        self.assertEqual(
            self.request(alice, {"type": "groupleave", "group": "sports"}),
            {"type": "ok", "action": "groupleave", "group": 2, "message": "Left group Sports."}
        )

    def test_groupleave_notifies_only_remaining_members(self):
        alice, _ = self.join("alice")
        carol, _ = self.join("carol")
        dave, _ = self.join("dave")
        bob, _ = self.join("bob")
        self.groupjoin(alice, 1)
        self.groupjoin(bob, 1)
        self.groupjoin(carol, 2)
        for client in (alice, carol, dave):
            self.pending(client)

        self.request(bob, {"type": "groupleave", "group": 1})

        self.assertEqual(self.pending(bob), [])
        self.assertEqual(self.pending(alice), [{"type": "user_left", "group": 1, "username": "bob"}])
        self.assertEqual(self.pending(carol), [])
        self.assertEqual(self.pending(dave), [])

    def test_groupleave_stops_group_posts(self):
        alice, _ = self.join("alice")
        bob, _ = self.join("bob")
        self.groupjoin(alice, 1)
        self.groupjoin(bob, 1)
        self.request(bob, {"type": "groupleave", "group": 1})
        self.pending(alice)

        self.grouppost(alice, 1, "after bob left")

        self.assertEqual(self.pending(alice), [])
        self.assertEqual(self.pending(bob), [])

    def test_groupleave_keeps_other_groups_and_connection(self):
        alice, _ = self.join("alice")
        self.groupjoin(alice, 1)
        self.groupjoin(alice, 3)

        self.request(alice, {"type": "groupleave", "group": 1})

        self.assertEqual(self.request(alice, {"type": "groupusers", "group": 3})["users"], ["alice"])
        self.assertEqual(
            self.request(alice, {"type": "groupusers", "group": 1}),
            {"type": "error", "message": "You are not in that group."}
        )
        self.assertEqual(self.request(alice, {"type": "users"}), {"type": "users", "users": ["alice"]})

    def test_can_rejoin_group_after_groupleave(self):
        alice, _ = self.join("alice")
        self.groupjoin(alice, 1)
        self.request(alice, {"type": "groupleave", "group": 1})

        joined, _, _ = self.groupjoin(alice, 1)

        self.assertEqual(joined["action"], "groupjoin")

    def test_groupleave_needs_membership(self):
        alice, _ = self.join("alice")

        self.assertEqual(
            self.request(alice, {"type": "groupleave", "group": 1}),
            {"type": "error", "message": "You are not in that group."}
        )

    def test_disconnect_leaves_every_group(self):
        alice, _ = self.join("alice")
        carol, _ = self.join("carol")
        dave, _ = self.join("dave")
        bob, _ = self.join("bob")
        self.groupjoin(alice, 1)
        self.groupjoin(carol, 2)
        self.groupjoin(bob, 1)
        self.groupjoin(bob, 2)
        for client in (alice, carol, dave):
            self.pending(client)

        bob.close()

        public_left = {"type": "user_left", "username": "bob"}
        self.assertEqual(
            [self.receive(alice), self.receive(alice)],
            [{"type": "user_left", "group": 1, "username": "bob"}, public_left]
        )
        self.assertEqual(
            [self.receive(carol), self.receive(carol)],
            [{"type": "user_left", "group": 2, "username": "bob"}, public_left]
        )
        self.assertEqual(self.receive(dave), public_left)
        for client in (alice, carol, dave):
            self.assertEqual(self.pending(client), [])

    def test_public_leave_leaves_every_group(self):
        alice, _ = self.join("alice")
        carol, _ = self.join("carol")
        bob, _ = self.join("bob")
        self.groupjoin(alice, 1)
        self.groupjoin(bob, 1)
        for client in (alice, carol):
            self.pending(client)

        self.assertEqual(self.request(bob, {"type": "leave"})["action"], "leave")

        self.assertEqual(self.pending(bob), [])
        public_left = {"type": "user_left", "username": "bob"}
        self.assertEqual(self.pending(alice), [{"type": "user_left", "group": 1, "username": "bob"}, public_left])
        self.assertEqual(self.pending(carol), [public_left])
        self.assertEqual(self.request(alice, {"type": "groupusers", "group": 1})["users"], ["alice"])

    def test_reused_name_after_disconnect_is_not_a_member(self):
        alice, _ = self.join("alice")
        bob, _ = self.join("bob")
        self.pending(alice)
        self.groupjoin(alice, 2)
        self.grouppost(alice, 2, "private")

        alice.close()
        self.assertEqual(self.receive(bob), {"type": "user_left", "username": "alice"}) # Old connection fully cleaned up
        new_alice, _ = self.join("alice")

        for message in [
            {"type": "groupmessage", "group": 2, "id": 1},
            {"type": "grouppost", "group": 2, "subject": "hi", "body": "hi"}
        ]:
            self.assertEqual(self.request(new_alice, message), {"type": "error", "message": "You are not in that group."})
        joined, _, _ = self.groupjoin(new_alice, 2)
        self.assertEqual(joined["action"], "groupjoin")


if __name__ == "__main__":
    unittest.main()
