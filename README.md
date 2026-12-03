Logan Doyle, Pratham Prabhu, Joey Grace

# CS4065 Programming Assignment 2

The Java console client connects to the Python bulletin board server over TCP.
The original `client.py` remains available for comparison and interoperability testing.
Both clients use the same UTF-8, newline-delimited JSON protocol.

## Requirements

- Python 3 for the server and automated tests (standard library only).
- JDK 17 or newer for the Java client; both `java` and `javac` must be on PATH.
- Gson **2.11.0**, downloaded from Maven Central by the build instructions below.
- On Linux/macOS: GNU Make and curl for `make` commands.

## Run the server

```sh
python server.py
```

The server listens on `0.0.0.0:5000`. Keep it running while clients are connected.
Use `127.0.0.1` as the client address for local testing. For a separate computer,
enter the server computer's LAN address and allow inbound TCP port 5000 in its firewall.

## Build and run the Java client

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
java -Dfile.encoding=UTF-8 -cp "build;lib/gson-2.11.0.jar" Client
```

Run the final command in another terminal to open another client. On Linux/macOS,
the manual Java command uses `:` instead of `;` between classpath entries.

Enter the server address and port when prompted; press Enter to use
`127.0.0.1:5000`. Enter a unique username to join. If the username is taken,
the client lets you try another one without reconnecting.

To run the original Python client instead:

```sh
python client.py
```

## Commands

| Command | Action |
| --- | --- |
| `%join` | Prompt for a username and join the public board again |
| `%leave` | Leave the public board and all groups; keep the connection open |
| `%users` | List public board members |
| `%post` | Prompt for the public post subject and body |
| `%message <id>` | Retrieve a public message, including its body |
| `%exit` | Disconnect and exit |
| `%groups` | List the five available private groups |
| `%groupjoin <group>` | Join a group by ID or name |
| `%groupusers <group>` | List members of a group you joined |
| `%grouppost <group>` | Prompt for the group post subject and body |
| `%groupmessage <group> <id>` | Retrieve a group message, including its body |
| `%groupleave <group>` | Leave one group while keeping other memberships |

For example, `%groupjoin 2` and `%groupjoin Sports` select the same group.
Names ignore capitalization. Subjects and bodies are entered at separate prompts,
so quotes, spaces, and Unicode text need no command-line escaping. Each prompt
accepts one line. Message IDs must be positive integers.

Joining shows existing members and the latest two post summaries. Live post
notifications show summaries only; use `%message` or `%groupmessage` for the body.
Private responses are labeled with the group name. Leaving or disconnecting clears
memberships before the username becomes available again. Posts are stored in memory
and reset when the server restarts.

## Local automated tests

These tests use loopback TCP connections or local socket pairs and start their own
server instances. You do not need to run `server.py` separately.

```sh
make test
```

After building on Windows, run:

```powershell
python -B -m unittest -v test_server test_client test_java_client
```

The Java test suite uses `make all` when Make is installed. Without Make, build with
the PowerShell commands above before running the tests. Tests cover public and group
commands, Python/Java interoperability, membership cleanup, input validation,
UTF-8/quoted text, fragmented and combined responses, and clean disconnects.

## Source files and submission

- `Client.java`: startup, command validation, console input, and client lifecycle.
- `ServerConnection.java`: sockets, UTF-8 streams, JSON encoding, and request flushing.
- `ResponseHandler.java`: server responses and public/group display labels.
- `server.py`: Python server; `client.py`: original Python client.
- `test_server.py`, `test_client.py`, `test_java_client.py`: local regression tests.
- `Makefile`: dependency download, compile, run, and test commands.

Submit source files, README, and Makefile. Do not submit `build/`, `lib/`, `.class`,
`.jar`, or Python cache files. These generated files are excluded by `.gitignore`.

## Major Issues Encountered
- One simple but troublesome issue we encountered with our project came from our choice to use JSON. Coordination of formatting was one of the most important parts of the project, and also one of the leading causes of errors. For example, we accidentally swapped "id" for "message_id" in a new method, so it failed. This helped us understand the importance of tracking important guidelines and changes between all group members.
- Another issue that we ran into was group membership cleanup when a user exits the server. The main issue we were facing was that a new client with the same name as an old, disconnected client would inherit that previous client's group memberships. We had to make sure that the user was removed from all groups BEFORE we released that username again; otherwise, the username would not be in the list of users and therefore could not be removed from the groups. After some testing, this implementation worked as expected and cleaned up memberships upon leaving.
- Handling simultaneous socket communications was a difficult challenge to get implemented. We had to use newline characters to mark the end of a message object, paired with client specific send locks to prevent data from being mixed when being sent out. We used separate threads for each TCP connection so the server could accept new clients while responding to current ones. We had to add locks around the user list, group memberships, and stored messages since they were shared by the threads. This prevented issues such as messages getting the same id. The receiving side goes line by line one at a time so the newline ending the JSON object was the easiest way to keep objects together.
- One challenge we encountered was keeping public board messages seperate from messages posted withing individual groups. Each group needed its own message storage and message ID counter so that message from different groups would not get mixed around. We had to ensure that when a user requested a message, the server check the correct message collection based on where the request was for the public board or a private group.
- Another issue was that we had to prevent users from joining a group multiple times and allowing the user to join mutliple different groups. We had to make sure that when a user joined a new group it did not affect the membership in another group, and that users could leave and join groups at will. We finally handled this by mainting separate membership lists for each group and checking membership befoore processing join and leave requests.
