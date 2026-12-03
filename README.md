Logan Doyle, Pratham Prabhu, Joey Grace

# CS4065-Programming-Assignment-2

## Installation and Requirements:
- The server, terminal client, and GUI client use Python 3 and its built-in libraries only. No packages need to be installed.
- The Java client needs a JDK (Java 17 or newer). The first `make` downloads the Gson library, so it needs an internet connection.
- The GUI client also needs a web browser (Chrome, Safari, Firefox, or Edge).

## Running the Python server:
1. Open a terminal in the project directory
2. Run the following command:
`python3 server.py`
3. The server listens for client connections on port 5000, on all of the computer's addresses (clients on the same computer use 127.0.0.1).
Keep the server running while clients are connected.

On a Mac, port 5000 is used by the AirPlay Receiver. Either turn it off (System Settings > General > AirDrop & Handoff),
or start the server on another port, for example 5055: `python3 -c "import server; server.PORT=5055; server.main()"`
and enter that port in the clients.

## Running the Python terminal client:
1. Open a new terminal in the project directory (one terminal per user)
2. Run: `python3 client.py`
3. Enter the server address and port when prompted (press Enter for `127.0.0.1` and `5000`), then a unique username.
If the username is taken, the client lets you try another one without reconnecting.

## Building and running the Java client

### Linux/macOS

From the project directory:

```sh
make
make run
```

The first build downloads Gson to `lib/` and compiles the three Java source files
into `build/`. Start `make run` in a separate terminal for each client.

### Windows PowerShell

From the project directory:

```powershell
New-Item -ItemType Directory -Force lib, build
curl.exe --fail --location https://repo.maven.apache.org/maven2/com/google/code/gson/gson/2.11.0/gson-2.11.0.jar --output lib/gson-2.11.0.jar
javac --release 17 -encoding UTF-8 -cp "lib/gson-2.11.0.jar" -d build Client.java ServerConnection.java ResponseHandler.java
java "-Dfile.encoding=UTF-8" -cp "build;lib/gson-2.11.0.jar" Client
```

Run the final command in another terminal to open another client. On Linux/macOS,
the manual Java command uses `:` instead of `;` between classpath entries.

Enter the server address and port when prompted; press Enter to use
`127.0.0.1:5000`. Enter a unique username to join. If the username is taken,
the client lets you try another one without reconnecting.

### Available Commands (terminal and Java clients):
- %join: Joins the public board
- %leave: Leaves the public board
- %users: Displays public board members
- %post: Create a public post
- %message <id>: Retrieve a public message
- %exit: Disconnect from the server

### Private Group Commands:
- %groups: Displays available groups
- %groupjoin <group>: Join a group using the group ID or name
- %groupusers <group>: Displays members of a group
- %grouppost <group>: Create a post in a group
- %groupmessage <group> <id>: Retrieve a group message
- %groupleave <group>: Leaves a group


Post and group post will prompt the user to enter a subject and message body separately.<br/>
Groups can be identified using the ID or name.<br/>
The %leave command removes the user from the public board but keeps the connection open; the user can rejoin using %join.<br/>
%exit command disconnects the client from the server.<br/>

## Running the GUI client (extra credit)

The GUI is a browser page served by `gui_client.py`, which uses only the Python standard library.
Browsers can't open raw TCP sockets, so `gui_client.py` holds the TCP socket to the server and
passes the same JSON requests and replies between the page and the server.

1. Start **one** server (see "Running the Python server" above, including the note about port 5000 on a Mac)
2. In another terminal run: `python3 gui_client.py`. Your browser opens http://127.0.0.1:8080/
3. Enter the server address and port, pick a username, then select **Connect and join**.

Each running `gui_client.py` is one user, and one browser tab. For a second user on the same computer,
run `python3 gui_client.py 8081` and open http://127.0.0.1:8081/.

**Everyone must use the same server address and port to be on the same board.** Two servers on
different ports are two separate boards that can't see each other.

**Teammates on other computers** (same Wi-Fi): clone the repo, run `python3 gui_client.py` on their own
computer, and enter the server computer's IP address (find it with `ipconfig getifaddr en0` on a Mac) and the server's port.

Everything the terminal client does is in the GUI: public posts, opening a message by ID, leaving and
rejoining the board, and joining, posting in, and leaving the 5 private groups.

## Running the tests
`python3 -m unittest` runs the tests for the server, the terminal client, and the GUI client.
`make test` runs the same tests after building the Java client, so it needs a JDK.

## Major Issues Encountered
- One simple but troublesome issue we encountered with our project came from our choice to use JSON. Coordination of formatting was one of the most important parts of the project, and also one of the leading causes of errors. For example, we accidentally swapped "id" for "message_id" in a new method, so it failed. This helped us understand the importance of tracking important guidelines and changes between all group members.
- Another issue that we ran into was group membership cleanup when a user exits the server. The main issue we were facing was that a new client with the same name as an old, disconnected client would inherit that previous client's group memberships. We had to make sure that the user was removed from all groups BEFORE we released that username again; otherwise, the username would not be in the list of users and therefore could not be removed from the groups. After some testing, this implementation worked as expected and cleaned up memberships upon leaving.
- Handling simultaneous socket communications was a difficult challenge to get implemented. We had to use newline characters to mark the end of a message object, paired with client specific send locks to prevent data from being mixed when being sent out. We used separate threads for each TCP connection so the server could accept new clients while responding to current ones. We had to add locks around the user list, group memberships, and stored messages since they were shared by the threads. This prevented issues such as messages getting the same id. The receiving side goes line by line one at a time so the newline ending the JSON object was the easiest way to keep objects together.
- One challenge we encountered was keeping public board messages separate from messages posted within individual groups. Each group needed its own message storage and message ID counter so that messages from different groups would not get mixed around. We had to ensure that when a user requested a message, the server checked the correct message collection based on where the request was for the public board or a private group.
- Another issue was that we had to prevent users from joining a group multiple times and allowing the user to join multiple different groups. We had to make sure that when a user joined a new group it did not affect the membership in another group, and that users could leave and join groups at will. We finally handled this by maintaining separate membership lists for each group and checking membership before processing join and leave requests.
- Making the Java client work with the Python server was a challenge. We had to preserve JSON formatting, group id types, and UTF-8 for both so special characters didn't cause issues. UTF-8 was necessary for command processing. Reading complete messages from TCP was also difficult, but we used the newline character to serve as the end of an object as stated above. This helped track objects that got split across reads. Keyboard input and notification handling also took some special care. We used separate threads for reading server responses and input with a shared event queue so the main thread was able to handle both.
- Building the GUI was a challenge because browsers can't open raw TCP sockets, and the assignment requires sockets for all networking. We solved this with `gui_client.py`, a small helper written with only the Python standard library. It holds a raw TCP socket to the server, the same way `client.py` does, and passes the exact same JSON requests and replies to the browser page running on the same computer. The page and helper only accept requests from that local page. While testing on macOS, the server seemed to accept connections but never replied: port 5000 is used by the AirPlay Receiver. The GUI now reports when a server doesn't reply, and the README explains how to run the server on another port.
