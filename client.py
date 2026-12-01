import json
import socket
import threading

HOST = "127.0.0.1"
PORT = 5000

def receive_messages(reader):
    try:
        for line in reader:
            try:
                response = json.loads(line)
            except json.JSONDecodeError:
                print("\nReceived invalid JSON from server.")
                continue

            response_type = response.get("type")

            if response_type == "user_joined":
                print(f"\n{response['username']} joined the board.")

            elif response_type == "user_left":
                print(f"\n{response['username']} left the board.")

            elif response_type == "users":
                names = ", ".join(response["users"])
                print(f"\nUsers: {names or '(none)'}")

            elif response_type == "new_post":
                print(
                    f"\n{response['id']}, "
                    f"{response['sender']}, "
                    f"{response['post_date']}, "
                    f"{response['subject']}"
                )

            else:
                print(f"\nServer: {response.get('message', response)}")

    except (OSError, UnicodeError) as error:
        print(f"\nConnection ended: {error}")

    print("\nConnection closed.")

def main():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as client_socket:
        client_socket.connect((HOST, PORT))
        print(f"Connected to {HOST}:{PORT}")

        with client_socket.makefile("r", encoding="utf-8") as reader:
            while True:
                username = input("Enter a username: ").strip()

                request = {
                    "type": "join",
                    "username": username
                }

                outgoing = json.dumps(request) + "\n"
                client_socket.sendall(outgoing.encode("utf-8"))

                while True:
                    line = reader.readline()

                    if not line:
                        print("Server closed the connection.")
                        return

                    response = json.loads(line)
                    response_type = response.get("type")

                    if response_type == "user_joined":
                        print(f"{response['username']} joined the board.")
                        continue

                    if response_type == "user_left":
                        print(f"{response['username']} left the board.")
                        continue

                    print(f"Server: {response['message']}")
                    break

                if (
                    response.get("type") == "ok"
                    and response.get("action") == "join"
                ):
                    break

            receiver = threading.Thread(
                target=receive_messages,
                args=(reader,),
                daemon=True
            )
            receiver.start()

            print("Commands: %users, %post, %exit")

            try:
                while receiver.is_alive():
                    command = input("> ").strip()

                    if command == "%exit":
                        break

                    elif command == "%users":
                        request = {"type": "users"}
                        outgoing = json.dumps(request) + "\n"
                        client_socket.sendall(outgoing.encode("utf-8"))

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

                    else:
                        print("Commands: %users, %post, %exit")

            except (KeyboardInterrupt, EOFError):
                print("\nExiting...")

            finally:
                # Unblock receiving thread before closing its reader
                try:
                    client_socket.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass

                receiver.join()

if __name__ == "__main__":
    main()