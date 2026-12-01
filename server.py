import json
import socket
import threading
from datetime import datetime, timezone

HOST = "127.0.0.1"
PORT = 5000
users = {}  # Maps active usernames to their client socket
users_lock = threading.Lock()
messages = {}
messages_lock = threading.Lock()
next_message_id = 1

def send_message(client_socket, message, send_lock):
    outgoing = json.dumps(message) + "\n"

    with send_lock:
        client_socket.sendall(outgoing.encode("utf-8"))

def broadcast(message, exclude_socket=None):
    with users_lock:
        recipients = list(users.values())

    for recipient in recipients:
        if recipient["socket"] is exclude_socket:
            continue

        try:
            send_message(
                recipient["socket"],
                message,
                recipient["send_lock"]
            )
        except OSError:
            # Client thread handles disconnect cleanup
            continue

def handle_client(client_socket, address):
    global next_message_id
    print(f"Client connected: {address}")
    username = None
    send_lock = threading.Lock()

    try:
        with client_socket:
            with client_socket.makefile("r", encoding="utf-8") as reader:
                for line in reader:
                    try:
                        request = json.loads(line)
                    except json.JSONDecodeError:
                        response = {
                            "type": "error",
                            "message": "Invalid JSON."
                        }
                    else:
                        if not isinstance(request, dict):
                            response = {
                                "type": "error",
                                "message": "Request must be a JSON object."
                            }

                        elif request.get("type") == "join":
                            proposed_name = request.get("username")

                            if username is not None:
                                response = {
                                    "type": "error",
                                    "message": "You have already joined."
                                }

                            elif (
                                not isinstance(proposed_name, str)
                                or not proposed_name.strip()
                            ):
                                response = {
                                    "type": "error",
                                    "message": "Username cannot be empty."
                                }

                            else:
                                proposed_name = proposed_name.strip()

                                with users_lock:
                                    if proposed_name in users:
                                        response = {
                                            "type": "error",
                                            "message": "Username already in use."
                                        }
                                    else:
                                        existing_users = list(users.keys())

                                        with messages_lock:
                                            recent_messages = [
                                                {
                                                    "id": message["id"],
                                                    "sender": message["sender"],
                                                    "post_date": message["post_date"],
                                                    "subject": message["subject"]
                                                }
                                                for message in list(messages.values())[-2:]
                                            ]

                                            username = proposed_name
                                            users[username] = {
                                                "socket": client_socket,
                                                "send_lock": send_lock
                                            }
                                        response = {
                                            "type": "ok",
                                            "action": "join",
                                            "message": f"Joined as {username}."
                                        }

                        elif request.get("type") == "leave":
                            if username is None:
                                response = {
                                    "type": "error",
                                    "message": "You are not on the board."
                                }
                            else:
                                left_username = username

                                with users_lock:
                                    users.pop(left_username, None)

                                username = None

                                response = {
                                    "type": "ok",
                                    "action": "leave",
                                    "message": "Left the public board. Use %join to rejoin."
                                }

                        elif request.get("type") == "post":
                            subject = request.get("subject")
                            body = request.get("body")

                            if username is None:
                                response = {
                                    "type": "error",
                                    "message": "Join the board first."
                                }

                            elif (
                                    not isinstance(subject, str)
                                    or not subject.strip()
                                    or not isinstance(body, str)
                                    or not body.strip()
                            ):
                                response = {
                                    "type": "error",
                                    "message": "Subject and body cannot be empty."
                                }

                            else:
                                with messages_lock:
                                    message_id = next_message_id
                                    next_message_id += 1

                                    posted_message = {
                                        "id": message_id,
                                        "sender": username,
                                        "post_date": datetime.now(timezone.utc).strftime(
                                            "%Y-%m-%dT%H:%M:%SZ"
                                        ),
                                        "subject": subject.strip(),
                                        "body": body
                                    }

                                    messages[message_id] = posted_message

                                response = {
                                    "type": "ok",
                                    "action": "post",
                                    "id": message_id,
                                    "message": f"Posted message {message_id}."
                                }

                        elif request.get("type") == "users":
                            if username is None:
                                response = {
                                    "type": "error",
                                    "message": "Join the board first."
                                }
                            else:
                                with users_lock:
                                    current_users = list(users.keys())

                                response = {
                                    "type": "users",
                                    "users": current_users
                                }

                        elif request.get("type") == "ping":
                            response = {
                                "type": "ok",
                                "action": "ping",
                                "message": "Server received your request."
                            }
                        elif request.get("type") == "message":
                            message_id = request.get("id")

                            if username is None:
                                response = {
                                    "type": "error",
                                    "message": "Join the board first."
                                }

                            elif type(message_id) is not int or message_id < 1:
                                response = {
                                    "type": "error",
                                    "message": "Message ID must be a positive integer."
                                }

                            else:
                                with messages_lock:
                                    stored_message = messages.get(message_id)

                                if stored_message is None:
                                    response = {
                                        "type": "error",
                                        "message": "Message not found."
                                    }
                                else:
                                    response = dict(stored_message)
                                    response["type"] = "message"

                        else:
                            response = {
                                "type": "error",
                                "message": "Unknown request type."
                            }

                    send_message(client_socket, response, send_lock)

                    if (
                            response.get("type") == "ok"
                            and response.get("action") == "join"
                    ):
                        send_message(
                            client_socket,
                            {
                                "type": "users",
                                "users": existing_users
                            },
                            send_lock
                        )

                        send_message(
                            client_socket,
                            {
                                "type": "history",
                                "messages": recent_messages
                            },
                            send_lock
                        )

                        broadcast(
                            {
                                "type": "user_joined",
                                "username": username
                            },
                            exclude_socket=client_socket
                        )
                    elif (
                            response.get("type") == "ok"
                            and response.get("action") == "post"
                    ):
                        broadcast(
                            {
                                "type": "new_post",
                                "id": posted_message["id"],
                                "sender": posted_message["sender"],
                                "post_date": posted_message["post_date"],
                                "subject": posted_message["subject"]
                            },
                            exclude_socket=client_socket
                        )
                    elif (
                            response.get("type") == "ok"
                            and response.get("action") == "leave"
                    ):
                        broadcast(
                            {
                                "type": "user_left",
                                "username": left_username
                            },
                            exclude_socket=client_socket
                        )

    finally:
        if username is not None:
            with users_lock:
                users.pop(username, None)

            broadcast(
                {
                    "type": "user_left",
                    "username": username
                },
                exclude_socket=client_socket
            )

            print(f"Username released: {username}")

        print(f"Client disconnected: {address}")
def serve_client(client_socket, address):
    try:
        handle_client(client_socket, address)
    except (OSError, UnicodeError) as error:
        print(f"Connection ended for {address}: {error}")

def main():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as server_socket:
        server_socket.bind((HOST, PORT))
        server_socket.listen()

        print(f"Server listening on {HOST}:{PORT}")

        while True:
            client_socket, address = server_socket.accept()

            client_thread = threading.Thread(
                target=serve_client,
                args=(client_socket, address),
                daemon=True
            )
            client_thread.start()

if __name__ == "__main__":
    main()
