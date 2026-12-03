import json
import socket
import threading
from datetime import datetime, timezone

HOST = "0.0.0.0" # Default host address
PORT = 5000 # Default port for client connections
users = {}  # Maps active usernames to their client socket and send lock
users_lock = threading.Lock() # User list lock
messages = {} # Holds messages that were posted to the board
messages_lock = threading.Lock() # Lock for stored messages and the message ID tracker
next_message_id = 1 # Message id tracker gets incremented as messages are posted
groups = { # The five private groups, each with its own member list
    group_id: {
        "name": name,
        "members": {}, # Maps usernames in this group to their client socket and send lock
        "messages": {}, # Holds messages that were posted to this group's board
        "next_message_id": 1 # Each group numbers its own posts
    }
    for group_id, name in enumerate(
        ["General", "Sports", "Music", "Movies", "Gaming"],
        start=1 # Group IDs start at 1
    )
}
groups_lock = threading.Lock() # Lock for group member lists
group_list = [ # Group IDs and names that get sent to clients
    {"id": group_id, "name": group["name"]}
    for group_id, group in groups.items()
]

# Finds a group by its ID or its name (any capitalization). Returns the group ID, or None if no group matches
def find_group(group_key):
    if type(group_key) is int and group_key in groups: # Exact int check so True isn't treated as group 1
        return group_key

    if isinstance(group_key, str):
        for group_id, group in groups.items():
            if group["name"].lower() == group_key.strip().lower():
                return group_id

    return None

# Checks whether a user is a member of a group
def is_member(group_id, username):
    with groups_lock:
        return username in groups[group_id]["members"]

# Main function for sending messages. Requires the socket of the client that is receiving the message,
# the message itself, and that client's send lock
def send_message(client_socket, message, send_lock):
    outgoing = json.dumps(message) + "\n" # Convert to json with newline marking the end of the message

    # Grab the lock so threads do not send overlapping data to this client
    with send_lock:
        client_socket.sendall(outgoing.encode("utf-8")) # Send out the message

# Broadcast functionality sends to users on the board unless recipients are given, can exclude one socket
def broadcast(message, exclude_socket=None, recipients=None):
    if recipients is None:
        with users_lock: # Grab the user lock
            recipients = list(users.values()) # Copy current recipients before releasing the lock

    for recipient in recipients:
        # Exclusion check
        if recipient["socket"] is exclude_socket:
            continue

        # Try sending the message to recipients
        try:
            send_message(
                recipient["socket"],
                message,
                recipient["send_lock"]
            )
        except OSError:
            # Client thread handles disconnect cleanup
            continue

# Removes a user from every group they are in and notifies each group's remaining members
def leave_all_groups(username):
    left_groups = [] # Group IDs and remaining members to notify after releasing the lock

    with groups_lock:
        for group_id, group in groups.items():
            if group["members"].pop(username, None) is not None: # Only groups the user was actually in
                left_groups.append((group_id, list(group["members"].values())))

    for group_id, group_recipients in left_groups:
        broadcast(
            {
                "type": "user_left",
                "group": group_id,
                "username": username
            },
            recipients=group_recipients
        )

# Client handling. Needs the socket of the connected client and its address
def handle_client(client_socket, address):
    global next_message_id # Use the shared message ID tracker when assigning new IDs
    print(f"Client connected: {address}") # Connection confirmation
    username = None # Initial val gets updated when the server accepts a username
    send_lock = threading.Lock() # Set the lock for sending messages to this client

    try:
        # Close socket and reader when client handling finishes
        with client_socket:
            with client_socket.makefile("r", encoding="utf-8") as reader:
                for line in reader: # Read requests until the client disconnects
                    try:
                        request = json.loads(line) # Convert json string to a Python object
                    except json.JSONDecodeError:
                        # Reject requests that are invalid json
                        response = {
                            "type": "error",
                            "message": "Invalid JSON."
                        }
                    else:
                        # Requests must be objects so fields can be accessed by name
                        if not isinstance(request, dict):
                            response = {
                                "type": "error",
                                "message": "Request must be a JSON object."
                            }

                        # Join functionality gets the requested username and checks if it's available
                        elif request.get("type") == "join":
                            proposed_name = request.get("username")

                            if username is not None: # Client already on the board
                                response = {
                                    "type": "error",
                                    "message": "You have already joined."
                                }

                            # Username must be a string with something besides spaces
                            elif (
                                    not isinstance(proposed_name, str)
                                    or not proposed_name.strip()
                            ):
                                response = {
                                    "type": "error",
                                    "message": "Username cannot be empty."
                                }

                            else:
                                proposed_name = proposed_name.strip() # Remove surrounding spaces from the username

                                with users_lock: # Keep the username check and registration together so it can't be interrupted
                                    if proposed_name in users:
                                        response = {
                                            "type": "error",
                                            "message": "Username already in use."
                                        }
                                    else:
                                        existing_users = list(users.keys()) # Get users who already joined

                                        with messages_lock:
                                            # Get the last two post summaries
                                            recent_messages = [
                                                {
                                                    "id": message["id"],
                                                    "sender": message["sender"],
                                                    "post_date": message["post_date"],
                                                    "subject": message["subject"]
                                                }
                                                for message in list(messages.values())[-2:]
                                            ]

                                            username = proposed_name # Accept the username
                                            # Add client to the board
                                            users[username] = {
                                                "socket": client_socket,
                                                "send_lock": send_lock
                                            }
                                        response = {
                                            "type": "ok",
                                            "action": "join",
                                            "message": f"Joined as {username}."
                                        }

                        # Leave functionality removes the user from the board but keeps them connected to the server
                        elif request.get("type") == "leave":
                            if username is None:
                                response = {
                                    "type": "error",
                                    "message": "You are not on the board."
                                }
                            else:
                                left_username = username # Save the name for the leave notification
                                leave_all_groups(left_username) # Leave groups before the name is freed for someone else

                                with users_lock:
                                    users.pop(left_username, None) # Remove the user from future broadcasts/active lists

                                username = None # Allows the connection to join again

                                response = {
                                    "type": "ok",
                                    "action": "leave",
                                    "message": "Left the public board. Use %join to rejoin."
                                }

                        # Post functionality gets the subject and body from the request
                        elif request.get("type") == "post":
                            subject = request.get("subject")
                            body = request.get("body")

                            if username is None: # Must be on the board to post
                                response = {
                                    "type": "error",
                                    "message": "Join the board first."
                                }

                            # Subject and body must both be strings and not empty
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
                                with messages_lock: # Grab the message lock before assigning an ID and storing the post
                                    message_id = next_message_id
                                    next_message_id += 1 # Set next ID for a future post

                                    # Store sender, post date in UTC, subject, and body
                                    posted_message = {
                                        "id": message_id,
                                        "sender": username,
                                        "post_date": datetime.now(timezone.utc).strftime(
                                            "%Y-%m-%dT%H:%M:%SZ"
                                        ),
                                        "subject": subject.strip(),
                                        "body": body
                                    }

                                    messages[message_id] = posted_message # Save post under its ID

                                response = {
                                    "type": "ok",
                                    "action": "post",
                                    "id": message_id,
                                    "message": f"Posted message {message_id}."
                                }

                        # Users functionality returns current board members
                        elif request.get("type") == "users":
                            if username is None:
                                response = {
                                    "type": "error",
                                    "message": "Join the board first."
                                }
                            else:
                                with users_lock:
                                    current_users = list(users.keys()) # Copy names while holding the lock

                                response = {
                                    "type": "users",
                                    "users": current_users
                                }

                        # Groups functionality returns the IDs and names of all groups
                        elif request.get("type") == "groups":
                            response = {
                                "type": "groups",
                                "groups": group_list
                            }

                        # Group join functionality adds the user to a group picked by ID or name
                        elif request.get("type") == "groupjoin":
                            group_id = find_group(request.get("group")) # None if the group doesn't exist

                            if username is None: # Must be on the board to join a group
                                response = {
                                    "type": "error",
                                    "message": "Join the board first."
                                }

                            elif group_id is None:
                                response = {
                                    "type": "error",
                                    "message": "Group not found."
                                }

                            else:
                                with groups_lock: # Keep the membership check and add together so it can't be interrupted
                                    members = groups[group_id]["members"]

                                    if username in members: # Client already in this group
                                        response = {
                                            "type": "error",
                                            "message": "You are already in that group."
                                        }
                                    else:
                                        existing_members = list(members.keys()) # Get members who joined earlier
                                        group_recipients = list(members.values()) # Copy who to notify before releasing the lock
                                        # Get the last two post summaries from this group
                                        recent_messages = [
                                            {
                                                "id": message["id"],
                                                "sender": message["sender"],
                                                "post_date": message["post_date"],
                                                "subject": message["subject"]
                                            }
                                            for message in list(groups[group_id]["messages"].values())[-2:]
                                        ]
                                        # Add client to the group
                                        members[username] = {
                                            "socket": client_socket,
                                            "send_lock": send_lock
                                        }
                                        response = {
                                            "type": "ok",
                                            "action": "groupjoin",
                                            "group": group_id,
                                            "message": f"Joined group {groups[group_id]['name']}."
                                        }

                        # Group leave functionality removes the user from one group but keeps them on the board and in other groups
                        elif request.get("type") == "groupleave":
                            group_id = find_group(request.get("group")) # None if the group doesn't exist

                            if username is None:
                                response = {
                                    "type": "error",
                                    "message": "Join the board first."
                                }

                            elif group_id is None:
                                response = {
                                    "type": "error",
                                    "message": "Group not found."
                                }

                            elif not is_member(group_id, username): # Can only leave a group the user is in
                                response = {
                                    "type": "error",
                                    "message": "You are not in that group."
                                }

                            else:
                                with groups_lock:
                                    members = groups[group_id]["members"]
                                    members.pop(username) # Remove the user from this group only
                                    group_recipients = list(members.values()) # Copy who to notify before releasing the lock

                                response = {
                                    "type": "ok",
                                    "action": "groupleave",
                                    "group": group_id,
                                    "message": f"Left group {groups[group_id]['name']}."
                                }

                        # Group users functionality returns the members of a group the user is in
                        elif request.get("type") == "groupusers":
                            group_id = find_group(request.get("group")) # None if the group doesn't exist

                            if username is None:
                                response = {
                                    "type": "error",
                                    "message": "Join the board first."
                                }

                            elif group_id is None:
                                response = {
                                    "type": "error",
                                    "message": "Group not found."
                                }

                            else:
                                with groups_lock:
                                    group_members = list(groups[group_id]["members"].keys()) # Copy names while holding the lock

                                if username not in group_members: # Only members can see who is in a group
                                    response = {
                                        "type": "error",
                                        "message": "You are not in that group."
                                    }
                                else:
                                    response = {
                                        "type": "users",
                                        "group": group_id,
                                        "users": group_members
                                    }

                        # Group post functionality stores a post on one group's board
                        elif request.get("type") == "grouppost":
                            group_id = find_group(request.get("group")) # None if the group doesn't exist
                            subject = request.get("subject")
                            body = request.get("body")

                            if username is None:
                                response = {
                                    "type": "error",
                                    "message": "Join the board first."
                                }

                            elif group_id is None:
                                response = {
                                    "type": "error",
                                    "message": "Group not found."
                                }

                            elif not is_member(group_id, username): # Only members can post to a group
                                response = {
                                    "type": "error",
                                    "message": "You are not in that group."
                                }

                            # Subject and body must both be strings and not empty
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
                                with groups_lock: # Grab the group lock before assigning an ID and storing the post
                                    group = groups[group_id]
                                    message_id = group["next_message_id"]
                                    group["next_message_id"] += 1 # Set next ID for a future post in this group

                                    # Store sender, post date in UTC, subject, and body
                                    posted_message = {
                                        "id": message_id,
                                        "sender": username,
                                        "post_date": datetime.now(timezone.utc).strftime(
                                            "%Y-%m-%dT%H:%M:%SZ"
                                        ),
                                        "subject": subject.strip(),
                                        "body": body
                                    }

                                    group["messages"][message_id] = posted_message # Save post under its ID
                                    group_recipients = list(group["members"].values()) # Copy who to notify before releasing the lock

                                response = {
                                    "type": "ok",
                                    "action": "grouppost",
                                    "group": group_id,
                                    "id": message_id,
                                    "message": f"Posted message {message_id} to {groups[group_id]['name']}."
                                }

                        # Group message functionality retrieves a post from one group's board using its ID
                        elif request.get("type") == "groupmessage":
                            group_id = find_group(request.get("group")) # None if the group doesn't exist
                            message_id = request.get("id")

                            if username is None:
                                response = {
                                    "type": "error",
                                    "message": "Join the board first."
                                }

                            elif group_id is None:
                                response = {
                                    "type": "error",
                                    "message": "Group not found."
                                }

                            elif not is_member(group_id, username): # Only members can read a group's posts
                                response = {
                                    "type": "error",
                                    "message": "You are not in that group."
                                }

                            # Require a positive integer
                            elif type(message_id) is not int or message_id < 1:
                                response = {
                                    "type": "error",
                                    "message": "Message ID must be a positive integer."
                                }

                            else:
                                with groups_lock:
                                    stored_message = groups[group_id]["messages"].get(message_id) # Look up requested post in this group

                                if stored_message is None:
                                    response = {
                                        "type": "error",
                                        "message": "Message not found."
                                    }
                                else:
                                    response = dict(stored_message) # Copy the post so the stored version isn't changed
                                    response["type"] = "message"
                                    response["group"] = group_id

                        # Ping confirms the server received a request
                        elif request.get("type") == "ping":
                            response = {
                                "type": "ok",
                                "action": "ping",
                                "message": "Server received your request."
                            }
                        # Message functionality retrieves a post using its ID
                        elif request.get("type") == "message":
                            message_id = request.get("id")

                            if username is None:
                                response = {
                                    "type": "error",
                                    "message": "Join the board first."
                                }

                            # Require a positive integer
                            elif type(message_id) is not int or message_id < 1:
                                response = {
                                    "type": "error",
                                    "message": "Message ID must be a positive integer."
                                }

                            else:
                                with messages_lock:
                                    stored_message = messages.get(message_id) # Look up requested post

                                if stored_message is None:
                                    response = {
                                        "type": "error",
                                        "message": "Message not found."
                                    }
                                else:
                                    response = dict(stored_message) # Copy the post so the stored version isn't changed
                                    response["type"] = "message"

                        # Request type didn't match supported commands
                        else:
                            response = {
                                "type": "error",
                                "message": "Unknown request type."
                            }

                    send_message(client_socket, response, send_lock) # Send result back to the requesting client

                    # Successful join also sends the user list, recent posts, and a notification to other active users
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

                        # Send the groups that can be joined
                        send_message(
                            client_socket,
                            {
                                "type": "groups",
                                "groups": group_list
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
                    # A successful post sends its summary to others on the board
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
                    # Successful group join sends the group's member list and recent posts, and notifies only that group
                    elif (
                            response.get("type") == "ok"
                            and response.get("action") == "groupjoin"
                    ):
                        send_message(
                            client_socket,
                            {
                                "type": "users",
                                "group": group_id,
                                "users": existing_members
                            },
                            send_lock
                        )

                        send_message(
                            client_socket,
                            {
                                "type": "history",
                                "group": group_id,
                                "messages": recent_messages
                            },
                            send_lock
                        )

                        broadcast(
                            {
                                "type": "user_joined",
                                "group": group_id,
                                "username": username
                            },
                            recipients=group_recipients
                        )
                    # A successful group post sends its summary to the other members of that group
                    elif (
                            response.get("type") == "ok"
                            and response.get("action") == "grouppost"
                    ):
                        broadcast(
                            {
                                "type": "new_post",
                                "group": group_id,
                                "id": posted_message["id"],
                                "sender": posted_message["sender"],
                                "post_date": posted_message["post_date"],
                                "subject": posted_message["subject"]
                            },
                            exclude_socket=client_socket,
                            recipients=group_recipients
                        )
                    # A successful group leave notifies the remaining members of that group
                    elif (
                            response.get("type") == "ok"
                            and response.get("action") == "groupleave"
                    ):
                        broadcast(
                            {
                                "type": "user_left",
                                "group": group_id,
                                "username": username
                            },
                            recipients=group_recipients
                        )
                    # Successful leave notifies remaining users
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
            leave_all_groups(username) # Leave groups before the name is freed for someone else
            with users_lock:
                users.pop(username, None) # Release the username if the client was still active on the board

            # Notify other users that this client disconnected
            broadcast(
                {
                    "type": "user_left",
                    "username": username
                },
                exclude_socket=client_socket
            )

            print(f"Username released: {username}")

        print(f"Client disconnected: {address}")
# Run client handling and report connection or text decoding errors
def serve_client(client_socket, address):
    try:
        handle_client(client_socket, address)
    except (OSError, UnicodeError) as error:
        print(f"Connection ended for {address}: {error}")

def main():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as server_socket: # IPv4 TCP socket
        server_socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1) # Allows a restart right after the server stops
        server_socket.bind((HOST, PORT)) # Set the address and port for incoming connections
        server_socket.listen() # Start listening for clients

        print(f"Server listening on {HOST}:{PORT}")

        while True:
            client_socket, address = server_socket.accept() # Wait for next client connection

            # Give each client its own thread so the server can handle multiple clients
            client_thread = threading.Thread(
                target=serve_client,
                args=(client_socket, address),
                daemon=True # Client threads don't keep the process running after the main thread ends
            )
            client_thread.start() # Start handling this client and accepting other connections

if __name__ == "__main__": 
    main()
