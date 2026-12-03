import json
import os
import select
import socket
import sys
import threading
import webbrowser

GUI_HOST = "127.0.0.1" # The GUI page is only reachable from this computer
GUI_PORT = 8080 # Default port the browser page is served on
SERVER_HOST = "127.0.0.1" # Default bulletin board server address
REQUEST_TIMEOUT = 10 # Seconds to wait for a browser request before dropping it
GUI_FOLDER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "gui") # Folder holding the page files
GUI_FILES = { # Paths the browser may ask for, mapped to the file name and its content type
    "/": ("index.html", "text/html; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8")
}

gui_port = GUI_PORT # Port the page is served on, used to check where requests come from
server_connection = None # TCP socket connected to the bulletin board server, None when not connected
server_lock = threading.Lock() # Lock for the server connection
server_send_lock = threading.Lock() # Keeps two requests from mixing on the server connection
event_streams = [] # Browser connection that receives server messages as events (one page at a time)
streams_lock = threading.Lock() # Lock for the event stream list
push_lock = threading.Lock() # Keeps two events from mixing on a browser connection

# Checks whether a browser closed an event stream. Pages never send on it, so readable with no data means closed
def stream_closed(stream):
    try:
        readable, _, _ = select.select([stream], [], [], 0)
        return bool(readable) and stream.recv(1, socket.MSG_PEEK) == b""
    except OSError:
        return True

# Sends one message to every open browser page as a server-sent event
def push_event(message):
    data = f"data: {json.dumps(message)}\n\n".encode("utf-8")

    with streams_lock:
        streams = list(event_streams) # Copy the list so sending happens after releasing the lock

    with push_lock:
        for stream in streams:
            try:
                stream.sendall(data)
            except OSError: # Page was closed, so stop sending to it
                with streams_lock:
                    if stream in event_streams:
                        event_streams.remove(stream)

# Receiving functionality reads server messages line by line and passes each one to the browser
def receive_messages(connection):
    global server_connection

    try:
        with connection.makefile("r", encoding="utf-8") as reader:
            for line in reader: # Read complete messages until the server closes the connection
                try:
                    message = json.loads(line)
                except json.JSONDecodeError:
                    continue # Skip invalid message and keep receiving

                push_event(message)
    except (OSError, UnicodeError): # Connection ended or sent bad text, reported below
        pass

    connection.close()

    with server_lock:
        lost = server_connection is connection # False when the user disconnected or reconnected on purpose

        if lost:
            server_connection = None

    if lost:
        push_event({"type": "bridge_disconnected"}) # Lets the page show that the server went away

# Connects to the bulletin board server. Returns an error message, or None when connected
def connect_to_server(host, port_text):
    global server_connection

    if not isinstance(host, str) or not host.strip(): # Blank address uses the default like client.py
        host = SERVER_HOST

    try:
        port = int(port_text)
    except (TypeError, ValueError): # Port couldn't be converted to an int
        return "Port must be an integer."

    if not 1 <= port <= 65535: # Check for a valid port range
        return "Port must be between 1 and 65535."

    connection = socket.socket(socket.AF_INET, socket.SOCK_STREAM) # IPv4 TCP socket

    try:
        connection.settimeout(5) # Don't leave the page waiting forever on an unreachable address
        connection.connect((host.strip(), port))
        connection.settimeout(None) # Back to blocking reads for the receiving thread
    except OSError as error:
        connection.close()
        return f"Could not connect: {error}"

    disconnect_from_server() # Only one server connection is open at a time

    with server_lock:
        server_connection = connection

    # Start a separate thread to receive server messages while the browser sends requests
    threading.Thread(target=receive_messages, args=(connection,), daemon=True).start()
    return None

# Closes the server connection, if there is one
def disconnect_from_server():
    global server_connection

    with server_lock:
        connection = server_connection
        server_connection = None # Set first so the receiving thread knows this was on purpose

    if connection is not None:
        try:
            connection.shutdown(socket.SHUT_RDWR) # Wakes the receiving thread so it can close the socket
        except OSError: # Connection may already be closed
            pass

# Sends one protocol request to the server. Returns an error message, or None when sent
def send_to_server(request):
    with server_lock:
        connection = server_connection

    if connection is None:
        return "Not connected to a server."

    outgoing = json.dumps(request) + "\n" # Convert to json with newline as the end

    try:
        with server_send_lock:
            connection.sendall(outgoing.encode("utf-8"))
    except OSError as error:
        return f"Could not send: {error}"

    return None

# Reads one HTTP request. Returns the method, path, headers, and body, or None if it is malformed
def read_request(browser_socket):
    with browser_socket.makefile("rb") as reader:
        request_line = reader.readline(8192).decode("latin-1").split()

        if len(request_line) != 3: # Must be method, path, and version
            return None

        headers = {}

        while True: # Headers end at the first blank line
            line = reader.readline(8192).decode("latin-1").strip()

            if not line:
                break

            name, _, value = line.partition(":")
            headers[name.strip().lower()] = value.strip()

        try:
            length = int(headers.get("content-length", "0"))
        except ValueError:
            return None

        if not 0 <= length <= 65536: # Requests from the page are small
            return None

        body = reader.read(length) if length else b""

    path = request_line[1].partition("?")[0] # The query string isn't used, so /?name=x serves the same page as /
    return request_line[0], path, headers, body

# Sends a complete HTTP response and lets the caller close the connection
def send_response(browser_socket, status, content_type, content):
    head = (
        f"HTTP/1.1 {status}\r\n"
        f"Content-Type: {content_type}\r\n"
        f"Content-Length: {len(content)}\r\n"
        "Cache-Control: no-store\r\n"
        "Connection: close\r\n\r\n"
    )
    browser_socket.sendall(head.encode("latin-1") + content)

# Sends a JSON reply to the page
def send_json(browser_socket, status, reply):
    send_response(browser_socket, status, "application/json", json.dumps(reply).encode("utf-8"))

# Handles one browser connection: page files, the event stream, and requests for the server
def handle_browser(browser_socket):
    keep_open = False # Event streams stay open after the handler returns

    try:
        browser_socket.settimeout(REQUEST_TIMEOUT) # A request that never finishes doesn't hold the thread forever
        request = read_request(browser_socket)

        if request is None:
            send_response(browser_socket, "400 Bad Request", "text/plain", b"Bad request.")
            return

        method, path, headers, body = request
        allowed = (f"{GUI_HOST}:{gui_port}", f"localhost:{gui_port}") # Addresses this page is served from
        origin = headers.get("origin")

        # Only answer this computer's page, so other websites can't send requests through the helper
        if headers.get("host") not in allowed or (origin is not None and origin.removeprefix("http://") not in allowed):
            send_response(browser_socket, "403 Forbidden", "text/plain", b"Forbidden.")

        # Page files are sent from the gui folder
        elif method == "GET" and path in GUI_FILES:
            file_name, content_type = GUI_FILES[path]

            with open(os.path.join(GUI_FOLDER, file_name), "rb") as page_file:
                send_response(browser_socket, "200 OK", content_type, page_file.read())

        # Event stream stays open and receives every server message as it arrives
        elif method == "GET" and path in ("/events", "/events/here"):
            browser_socket.settimeout(None) # Event streams stay open with nothing to read
            stream_headers = (
                b"HTTP/1.1 200 OK\r\n"
                b"Content-Type: text/event-stream\r\n"
                b"Cache-Control: no-store\r\n\r\n"
            )

            with streams_lock:
                open_pages = [stream for stream in event_streams if not stream_closed(stream)]

            # One helper is one user, so a second page is told instead of taking over (/events/here moves it on purpose)
            if open_pages and path == "/events":
                browser_socket.sendall(stream_headers + b'data: {"type": "bridge_busy"}\n\n')
                return

            disconnect_from_server() # The new page starts without a session, so any old user leaves the board
            push_event({"type": "bridge_taken_over"}) # Tells the old page, if it is still open

            with push_lock: # No event can reach the new page before its headers
                with streams_lock:
                    old_streams = list(event_streams)
                    event_streams[:] = [browser_socket]

                browser_socket.sendall(stream_headers)

            for old_stream in old_streams:
                old_stream.close()

            keep_open = True

        # Connect, send, and disconnect requests carry JSON from the page
        elif method == "POST" and path in ("/connect", "/send", "/disconnect"):
            try:
                data = json.loads(body or b"{}")
            except (json.JSONDecodeError, UnicodeError):
                data = None

            if not isinstance(data, dict): # Protocol requests are always JSON objects
                send_json(browser_socket, "400 Bad Request", {"ok": False, "message": "Request must be a JSON object."})
                return

            if path == "/connect":
                error = connect_to_server(data.get("host"), data.get("port"))
            elif path == "/send":
                error = send_to_server(data) # The page builds the protocol request, so it is sent as is
            else:
                disconnect_from_server()
                error = None

            send_json(browser_socket, "200 OK", {"ok": True} if error is None else {"ok": False, "message": error})

        # Any other path doesn't exist
        else:
            send_response(browser_socket, "404 Not Found", "text/plain", b"Not found.")

    except OSError: # Browser closed the connection early
        pass

    finally:
        if not keep_open:
            browser_socket.close()

# Main function serves the page on this computer and opens it in the browser
def main():
    global gui_port

    # An optional port argument lets several GUI clients run at once, one per user
    if len(sys.argv) > 1:
        try:
            gui_port = int(sys.argv[1])
        except ValueError:
            print("Port must be an integer.")
            return

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener: # IPv4 TCP socket
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1) # Allows a quick restart on the same port

        try:
            listener.bind((GUI_HOST, gui_port))
        except OSError as error: # Port already in use or not allowed
            print(f"Could not start the GUI on port {gui_port}: {error}")
            return

        listener.listen()
        url = f"http://{GUI_HOST}:{gui_port}/"
        print(f"GUI running at {url} (Ctrl+C to quit)")
        webbrowser.open(url)

        try:
            while True:
                browser_socket, _ = listener.accept() # Wait for the next browser request

                # Give each browser request its own thread so the event stream doesn't block other requests
                threading.Thread(target=handle_browser, args=(browser_socket,), daemon=True).start()

        except KeyboardInterrupt: # Handle Ctrl+C
            print("\nExiting...")

        finally:
            disconnect_from_server()

if __name__ == "__main__":
    main()
