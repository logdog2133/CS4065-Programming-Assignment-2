Logan Doyle, Pratham Prabhu, Joey Grace

CS4065-Programming-Assignment-2

Installation and Requirements:
This project uses Python 3 and the built-in libraries.
No additional packages or installations are required.

Running the server:
1. Open a terminal in the project directory
2. Run the following command:
python server.py
3. The server will start listening for client connections at the defaul address of 127.0.0.1 on port 5000.
Keep the server running while clients are connected.

Running the client:
1. Open a seperate terminal in the project directory.
2. Run the following command:
pythong client.py
3. Enter the server address and port when prompted. (Press Enter to use the defualt values 127.0.0.1 and 5000)
4. Enter a username to join the public bulletin board.
To connect multiple clients, open a seperate terminal and run python client.py again.
Each client needs a useique username

Available Commands:
%join Joins the public board
%leave Leaves the public board
%users Display public board members
$post Create a public post
%message <id> REtrieve a public message
%exit Disconnect from the server

Private Group Commands:
%groups Displays avialable groups
%groupjoin <group> Join a group using the group ID
%groupusers <group> Dsiaplys membors of a group
%grouppost <group> Create a post in a group
$groupmessage <group> <id> Retrieve a group message
%groupleave <group> Leaves a group

Post and group post will promot the user to enter a subject and message body separately
Groups can be identified using the ID or name
The %leave command removes the user from the public board but keeps the connection open, can rejoin using %join.
%exit commands disconnects the client from the server

