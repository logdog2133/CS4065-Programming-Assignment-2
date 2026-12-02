import json
import socket
import threading

HOST = "127.0.0.1" # Default server address
PORT = 5000 # Default server port

# Receiving functionality reads server responses while main thread handles user input
def receive_messages(reader):
    try:
        for line in reader: # Read complete messages until server closes connection
            try:
                response = json.loads(line) # Convert json string to a Python object
            except json.JSONDecodeError:
                print("\nReceived invalid JSON from server.")
                continue # Skip invalid message and keep receiving

            response_type = response.get("type") # Check which kind of response was received

            # Display notifications when another user joins or leaves the board
            if response_type == "user_joined":
                print(f"\n{response['username']} joined the board.")

            elif response_type == "user_left":
                print(f"\n{response['username']} left the board.")

            elif response_type == "group_user_left":
                print(f"\n{response['username']} left group {response['group']}")

            elif response_type == "users":
                names = ", ".join(response["users"]) # Separate usernames with commas
                print(f"\nUsers: {names or '(none)'}")

            # Print groups when you join the server
            elif response_type == "groups":
                print("\nAvailable Groups:")

                for group in response["groups"]:
                    print(f"{group['id']}. {group['name']}")

            # New post notifications show summary without message body
            elif response_type == "new_post":
                print(
                    f"\n{response['id']}, "
                    f"{response['sender']}, "
                    f"{response['post_date']}, "
                    f"{response['subject']}"
                )

            # Requested messages show summary and the full body
            elif response_type == "message":
                print(
                    f"\n{response['id']}, "
                    f"{response['sender']}, "
                    f"{response['post_date']}, "
                    f"{response['subject']}"
                )
                print(response["body"])

            # History contains recent post summaries sent after joining
            elif response_type == "history":
                if not response["messages"]:
                    print("\nNo previous posts.")
                else:
                    print("\nLatest posts:")

                    for message in response["messages"]: # Display each recent post
                        print(
                            f"{message['id']}, "
                            f"{message['sender']}, "
                            f"{message['post_date']}, "
                            f"{message['subject']}"
                        )

            # Display confirmations and error messages from the server
            else:
                print(f"\nServer: {response.get('message', response)}")

    except (OSError, UnicodeError) as error: # Report connection or text decoding errors
        print(f"\nConnection ended: {error}")

    print("\nConnection closed.")

# Main client function connects to the server, joins the board, and handles commands
def main():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as client_socket: # IPv4 TCP socket
        host = input(f"Server address [{HOST}]: ").strip() or HOST # Blank input uses default address
        port_text = input(f"Server port [{PORT}]: ").strip()

        # Use port from input or fall back to default
        try:
            port = int(port_text) if port_text else PORT

            if not 1 <= port <= 65535: # Check for a valid port range
                print("Port must be between 1 and 65535.")
                return

            client_socket.connect((host, port)) # Try connecting to selected server
        except ValueError: # Port input couldn't be converted to an int
            print("Port must be an integer.")
            return
        except OSError as error: # Report connection failure and exit
            print(f"Could not connect: {error}")
            return

        print(f"Connected to {host}:{port}")

        with client_socket.makefile("r", encoding="utf-8") as reader: # Read server messages one line at a time
            while True: # Keep asking for username until the server accepts it
                username = input("Enter a username: ").strip()

                # Send the requested username to join with
                request = {
                    "type": "join",
                    "username": username
                }

                outgoing = json.dumps(request) + "\n" # Convert to json with newline as the end
                client_socket.sendall(outgoing.encode("utf-8"))

                while True: # Wait for join request result
                    line = reader.readline()

                    if not line: # Empty read means server closed its sending side
                        print("Server closed the connection.")
                        return

                    response = json.loads(line)
                    response_type = response.get("type")

                    # Display notifications that arrive before the join response
                    if response_type == "user_joined":
                        print(f"{response['username']} joined the board.")
                        continue

                    if response_type == "user_left":
                        print(f"{response['username']} left the board.")
                        continue

                    if response_type == "new_post":
                        print(
                            f"\n{response['id']}, "
                            f"{response['sender']}, "
                            f"{response['post_date']}, "
                            f"{response['subject']}"
                        )
                        continue

                    print(f"Server: {response['message']}")
                    break # Return to checking whether the join succeeded

                # Stop asking for username once join confirmed
                if (
                    response.get("type") == "ok"
                    and response.get("action") == "join"
                ):
                    break

            # Start a separate thread to receive server messages while the user enters commands
            receiver = threading.Thread(
                target=receive_messages,
                args=(reader,),
                daemon=True # Receiving thread doesn't keep the process running after main thread ends
            )
            receiver.start()

            print("Commands: %join, %leave, %users,"
                  " %post, %message <id>, %exit")
            try:
                while receiver.is_alive(): # Check if the receiving thread is still running before prompting
                    command = input("> ").strip() # Get the next command and remove surrounding spaces

                    if command == "%exit":
                        break # Exit command loop and run connection cleanup

                    # Users functionality asks the server for current board members
                    elif command == "%users":
                        request = {"type": "users"}
                        outgoing = json.dumps(request) + "\n"
                        client_socket.sendall(outgoing.encode("utf-8"))

                    # Post functionality prompts for the subject and body before sending the request
                    elif command == "%post":
                        subject = input("Subject: ")
                        body = input("Body: ")

                        request = {
                            "type": "post",
                            "subject": subject,
                            "body": body
                        }

                        outgoing = json.dumps(request) + "\n"
                        client_socket.sendall(outgoing.encode("utf-8"))

                    # Message functionality requires message ID after the command
                    elif command == "%message" or command.startswith("%message "):
                        parts = command.split() # Separate the command from its ID

                        if len(parts) != 2: # Must have exactly one ID
                            print("Usage: %message <id>")
                            continue

                        try:
                            message_id = int(parts[1]) # Convert the ID before sending to the server
                        except ValueError:
                            print("Message ID must be an integer.")
                            continue

                        request = {
                            "type": "message",
                            "id": message_id
                        }

                        outgoing = json.dumps(request) + "\n"
                        client_socket.sendall(outgoing.encode("utf-8"))

                    # Leave functionality exits the board while keeping the server connection open
                    elif command == "%leave":
                        request = {"type": "leave"}

                        outgoing = json.dumps(request) + "\n"
                        client_socket.sendall(outgoing.encode("utf-8"))

                    # Join functionality lets the user request another join after they leave
                    elif command == "%join":
                        username = input("Enter a username: ").strip()

                        request = {
                            "type": "join",
                            "username": username
                        }

                        outgoing = json.dumps(request) + "\n"
                        client_socket.sendall(outgoing.encode("utf-8"))

                    # Groups command to display available groups
                    elif command == "%groups":
                        request = {"type": "groups"}
                        outgoing = json.dumps(request) + "\n"
                        client_socket.sendall(outgoing.encode("utf-8"))

                    # Functionality to join a group
                    elif command.startswith("%groupjoin"):
                        parts = command.split()

                        if len(parts) != 2:
                            print("Usage: %groupjoin <group_id>")
                            continue
                        
                        request = {
                            "type": "groupjoin",
                            "group": int(parts[1])
                        }

                        outgoing = json.dumps(request) + "\n"
                        client_socket.sendall(outgoing.encode("utf-8"))


                    # Shows users in a group
                    elif command.startswith("%groupusers"):
                        parts = command.split()

                        if len(parts) != 2:
                            print("Usage: %groupusers <group_id>")
                            continue
                        
                        request = {
                            "type": "groupusers",
                            "group": int(parts[1])
                        }

                        outgoing = json.dumps(request) + "\n"
                        client_socket.sendall(outgoing.encode("utf-8"))

                    # Allow user to post to a group
                    elif command.startswith("%grouppost"):
                        parts = command.split()

                        if len(parts) < 4:
                            print("Usage: %grouppost <group_id> <subject> <body>")
                            continue

                        request = {
                            "type": "grouppost",
                            "group": int(parts[1]),
                            "subject": parts[2],
                            "body": " ".join(parts[3:])
                        }

                        outgoing = json.dumps(request) + "\n"
                        client_socket.sendall(outgoing.encode("utf-8"))

                    # View the group message
                    elif command.startswith("%groupmessage"):
                        parts = command.split()

                        if len(parts) != 3:
                            print("Usage: %groupmessage <group_id> <message_id>")
                            continue

                        request = {
                            "type": "groupmessage",
                            "group": int(parts[1]),
                            "message_id": int(parts[2])
                        }

                        outgoing = json.dumps(request) + "\n"
                        client_socket.sendall(outgoing.encode("utf-8"))

                    # Functionality to leave a group
                    elif command.startswith("%groupleave"):
                        parts = command.split()

                        if len(parts) != 2:
                            print("Usage: %groupleave <group_id>")
                            continue

                        request = {
                            "type": "groupleave",
                            "group": int(parts[1])
                        }
                        
                        outgoing = json.dumps(request) + "\n"
                        client_socket.sendall(outgoing.encode("utf-8"))

                    # Display supported commands if the input does not match
                    else:
                        print("Commands: %join, %leave, %users,"
                              " %post, %message <id>, %exit")

            except (KeyboardInterrupt, EOFError): # Handle Ctrl+C or the end of input
                print("\nExiting...")

            finally:
                # Shut down the connection so the receiving thread can finish before its reader closes
                try:
                    client_socket.shutdown(socket.SHUT_RDWR)
                except OSError: # Connection may already be closed
                    pass

                receiver.join() # Wait for receiving thread to finish

if __name__ == "__main__":
    main()
