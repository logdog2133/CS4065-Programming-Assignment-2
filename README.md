Logan Doyle, Pratham Prabhu, Joey Grace

# CS4065-Programming-Assignment-2

## Installation and Requirements:
This project uses Python 3 and the built-in libraries.
No additional packages or installations are required.

## Running the server:
1. Open a terminal in the project directory
2. Run the following command:
python server.py
3. The server will start listening for client connections at the default address of 127.0.0.1 on port 5000.
Keep the server running while clients are connected.

## Running the client:
1. Open a separate terminal in the project directory.
2. Run the following command:
python client.py
3. Enter the server address and port when prompted. (Press Enter to use the default values 127.0.0.1 and 5000)
4. Enter a username to join the public bulletin board.
To connect multiple clients, open a separate terminal and run python client.py again.
Each client needs a unique username

### Available Commands:
- %join Joins the public board
- %leave Leaves the public board
- %users Displays public board members
- %post Create a public post
- %message <id> REtrieve a public message
- %exit Disconnect from the server

### Private Group Commands:
- %groups Displays available groups
- %groupjoin <group> Join a group using the group ID
- %groupusers <group> Displays members of a group
- %grouppost <group> Create a post in a group
- %groupmessage <group> <id> Retrieve a group message
- %groupleave <group> Leaves a group


Post and group post will prompt the user to enter a subject and message body separately.<br/>
Groups can be identified using the ID or name.<br/>
The %leave command removes the user from the public board but keeps the connection open; the user can rejoin using %join.<br/>
%exit command disconnects the client from the server.<br/>

## Major Issues Encountered
- One simple but troublesome issue we encountered with our project came from our choice to use JSON. Coordination of formatting was one of the most important parts of the project, and also one of the leading causes of errors. For example, we accidentally swapped "id" for "message_id" in a new method, so it failed. This helped us understand the importance of tracking important guidelines and changes between all group members.
- Another issue that we ran into was group membership cleanup when a user exits the server. The main issue we were facing was that a new client with the same name as an old, disconnected client would inherit that previous client's group memberships. We had to make sure that the user was removed from all groups BEFORE we released that username again; otherwise, the username would not be in the list of users and therefore could not be removed from the groups. After some testing, this implementation worked as expected and cleaned up memberships upon leaving.
- Handling simultaneous socket communications was a difficult challenge to get implemented. We had to use newline characters to mark the end of a message object, paired with client specific send locks to prevent data from being mixed when being sent out. We used separate threads for each TCP connection so the server could accept new clients while responding to current ones. We had to add locks around the user list, group memberships, and stored messages since they were shared by the threads. This prevented issues such as messages getting the same id. The receiving side goes line by line one at a time so the newline ending the JSON object was the easiest way to keep objects together.
- One challenge we encountered was keeping public board messages seperate from messages posted withing individual groups. Each group needed its own message storage and message ID counter so that message from different groups would not get mixed around. We had to ensure that when a user requested a message, the server check the correct message collection based on where the request was for the public board or a private group.
- Another issue was that we had to prevent users from joining a group multiple times and allowing the user to join mutliple different groups. We had to make sure that when a user joined a new group it did not affect the membership in another group, and that users could leave and join groups at will. We finally handled this by mainting separate membership lists for each group and checking membership befoore processing join and leave requests.
