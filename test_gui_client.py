import importlib
import json
import socket
import threading
import unittest

import gui_client
import server


# Drives the GUI helper through in-memory socket pairs, the same way a browser would talk to it
class GuiClientTest(unittest.TestCase):
    def setUp(self):
        importlib.reload(server) # Fresh board, users, and groups for every test
        importlib.reload(gui_client) # No server connection or open event streams
        server.print = lambda *args: None # Silence the server's connection logs
        self.sockets = []

    def tearDown(self):
        gui_client.disconnect_from_server()

        for open_socket in self.sockets:
            open_socket.close()

    # Starts a real bulletin board server on a free port and returns that port
    def start_server(self):
        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        listener.bind(("127.0.0.1", 0)) # Port 0 lets the system pick a free port
        listener.listen()
        self.sockets.append(listener)

        # Accept connections in the background like server.main does
        def accept_clients():
            while True:
                try:
                    client_socket, address = listener.accept()
                except OSError: # Listener was closed when the test ended
                    return

                threading.Thread(target=server.serve_client, args=(client_socket, address), daemon=True).start()

        threading.Thread(target=accept_clients, daemon=True).start()
        return listener.getsockname()[1]

    # Sends one HTTP request to the helper and returns the browser's end of the connection
    def open_request(self, method, path, body=None, headers=None):
        browser_socket, helper_socket = socket.socketpair()
        browser_socket.settimeout(2) # Fail instead of hanging if an expected reply never comes
        self.sockets.append(browser_socket)

        threading.Thread(target=gui_client.handle_browser, args=(helper_socket,), daemon=True).start()

        data = b"" if body is None else json.dumps(body).encode("utf-8")
        all_headers = {"Host": f"127.0.0.1:{gui_client.gui_port}", "Content-Length": str(len(data))}
        all_headers.update(headers or {})
        head = f"{method} {path} HTTP/1.1\r\n" + "".join(f"{name}: {value}\r\n" for name, value in all_headers.items())
        browser_socket.sendall(head.encode("latin-1") + b"\r\n" + data)
        return browser_socket

    # Sends one HTTP request and returns the status code and body of the reply
    def request(self, method, path, body=None, headers=None):
        browser_socket = self.open_request(method, path, body, headers)
        reply = b""

        while chunk := browser_socket.recv(65536): # Helper closes the connection after replying
            reply += chunk

        head, _, content = reply.partition(b"\r\n\r\n")
        return int(head.split()[1]), content

    # Opens the event stream and returns a reader for its lines
    def open_events(self):
        browser_socket = self.open_request("GET", "/events")
        reader = browser_socket.makefile("r", encoding="utf-8")

        while reader.readline().strip(): # Skip the response headers
            pass

        # Wait until the helper has registered the stream so no event is missed
        while not gui_client.event_streams:
            pass

        return reader

    # Returns the next event pushed to the browser
    def next_event(self, reader):
        while True:
            line = reader.readline()

            if line.startswith("data: "):
                return json.loads(line[len("data: "):])

    def test_page_is_served(self):
        status, content = self.request("GET", "/")

        self.assertEqual(status, 200)
        self.assertIn(b"<title>Bulletin</title>", content)

    def test_page_is_served_with_a_query_string(self):
        status, content = self.request("GET", "/?username=alice")

        self.assertEqual(status, 200)
        self.assertIn(b"<title>Bulletin</title>", content)

    def test_unknown_path_is_not_found(self):
        status, _ = self.request("GET", "/server.py")

        self.assertEqual(status, 404)

    def test_other_websites_are_refused(self):
        status, _ = self.request("POST", "/send", {"type": "ping"}, {"Origin": "http://example.com"})

        self.assertEqual(status, 403)

    def test_other_host_names_are_refused(self):
        status, _ = self.request("GET", "/", headers={"Host": "attacker.example:8080"})

        self.assertEqual(status, 403)

    def test_port_must_be_an_integer(self):
        _, content = self.request("POST", "/connect", {"host": "127.0.0.1", "port": "abc"})

        self.assertEqual(json.loads(content), {"ok": False, "message": "Port must be an integer."})

    def test_port_must_be_in_range(self):
        _, content = self.request("POST", "/connect", {"host": "127.0.0.1", "port": "70000"})

        self.assertEqual(json.loads(content), {"ok": False, "message": "Port must be between 1 and 65535."})

    def test_send_needs_a_connection(self):
        _, content = self.request("POST", "/send", {"type": "ping"})

        self.assertEqual(json.loads(content), {"ok": False, "message": "Not connected to a server."})

    def test_send_needs_a_json_object(self):
        status, content = self.request("POST", "/send", ["ping"])

        self.assertEqual(status, 400)
        self.assertEqual(json.loads(content), {"ok": False, "message": "Request must be a JSON object."})

    def test_join_replies_reach_the_browser(self):
        events = self.open_events()
        port = self.start_server()

        _, content = self.request("POST", "/connect", {"host": "127.0.0.1", "port": str(port)})
        self.assertEqual(json.loads(content), {"ok": True})

        self.request("POST", "/send", {"type": "join", "username": "alice"})

        self.assertEqual(self.next_event(events), {"type": "ok", "action": "join", "message": "Joined as alice."})
        self.assertEqual(self.next_event(events), {"type": "users", "users": []})
        self.assertEqual(self.next_event(events), {"type": "history", "messages": []})
        self.assertEqual(self.next_event(events)["type"], "groups")

    def test_group_posts_reach_the_browser(self):
        events = self.open_events()
        port = self.start_server()
        self.request("POST", "/connect", {"host": "127.0.0.1", "port": str(port)})

        for request in (
            {"type": "join", "username": "alice"},
            {"type": "groupjoin", "group": "Music"},
            {"type": "grouppost", "group": 3, "subject": "Hi", "body": "Hello Music"}
        ):
            self.request("POST", "/send", request)

        while (event := self.next_event(events)).get("action") != "grouppost": # Skip join and group join replies
            pass

        self.assertEqual(event["message"], "Posted message 1 to Music.")

    def test_server_closing_tells_the_browser(self):
        events = self.open_events()
        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        self.sockets.append(listener)

        self.request("POST", "/connect", {"host": "127.0.0.1", "port": str(listener.getsockname()[1])})
        accepted, _ = listener.accept()
        accepted.close() # Server side hangs up

        self.assertEqual(self.next_event(events), {"type": "bridge_disconnected"})

    def test_second_page_is_told_the_app_is_open(self):
        self.open_events()
        browser_socket = self.open_request("GET", "/events")
        second_events = browser_socket.makefile("r", encoding="utf-8")

        self.assertEqual(self.next_event(second_events), {"type": "bridge_busy"})
        self.assertEqual(second_events.read(), "\n") # Then the second page's stream is closed
        self.assertEqual(len(gui_client.event_streams), 1) # First page keeps the app

    def test_use_it_here_moves_the_app(self):
        old_events = self.open_events()
        browser_socket = self.open_request("GET", "/events/here")
        browser_socket.makefile("r", encoding="utf-8").readline() # Wait for the new stream's reply

        self.assertEqual(self.next_event(old_events), {"type": "bridge_taken_over"})
        self.assertEqual(old_events.read(), "\n") # Only the event's blank line is left, then the stream is closed
        self.assertEqual(len(gui_client.event_streams), 1)

    def test_reload_ends_the_old_session(self):
        self.open_events()
        old_page = self.sockets[-1] # Browser end of the old page's event stream
        port = self.start_server()
        self.request("POST", "/connect", {"host": "127.0.0.1", "port": str(port)})
        self.request("POST", "/send", {"type": "join", "username": "alice"})
        old_page.close() # The browser closes the old page's stream when the page reloads

        self.open_events() # The reloaded page is let in because the old page is gone

        self.assertIsNone(gui_client.server_connection)
        self.assertEqual(len(gui_client.event_streams), 1)

    def test_slow_request_is_dropped(self):
        gui_client.REQUEST_TIMEOUT = 0.2 # Short wait so the test runs quickly
        browser_socket, helper_socket = socket.socketpair()
        browser_socket.settimeout(2)
        self.sockets.append(browser_socket)
        browser_socket.sendall(b"POST /send HTTP/1.1\r\nHost: 127.0.0.1:8080\r\nContent-Length: 50\r\n\r\n{}") # Body never finishes

        gui_client.handle_browser(helper_socket) # Returns instead of waiting forever

        self.assertEqual(browser_socket.recv(100), b"") # Connection was closed

    def test_could_not_connect(self):
        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
        listener.close() # Nothing listens on this port now

        _, content = self.request("POST", "/connect", {"host": "127.0.0.1", "port": str(port)})
        reply = json.loads(content)

        self.assertFalse(reply["ok"])
        self.assertTrue(reply["message"].startswith("Could not connect:"))


if __name__ == "__main__":
    unittest.main()
