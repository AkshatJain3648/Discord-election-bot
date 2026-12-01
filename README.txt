# JGW Awards Bot

A small Discord bot for the five JGW monthly awards.

## Features
- Five award categories in one Discord message.
- Each category uses Discord's native member picker (no manually typed usernames).
- One vote per person per category; a voter can change their choice until voting closes.
- Bots and self-votes are excluded.
- Results are hidden from members until an admin runs `/awards_results`.
- Votes are stored in a local SQLite database.
- New server members are selectable through Discord's member picker without editing a nominee list.

## Setup (Windows)

1. Install Python 3.11 or newer from https://www.python.org/downloads/.
2. In the Discord Developer Portal, create an application and add a Bot user.
3. Copy the bot token. Keep it private; never paste it into Discord or a public chat.
4. In the app's OAuth2 URL Generator, select scopes `bot` and `applications.commands`.
5. Give the bot only these permissions:
   - View Channels
   - Send Messages
   - Embed Links
6. Use the generated invite URL to add it to your JGW server.
7. Extract this ZIP into a folder.
8. Copy `.env.example` to a file named `.env` and paste your token after `DISCORD_TOKEN=`.
9. Open Command Prompt in that folder and run:

   ```bat
   py -m pip install -r requirements.txt
   py bot.py
   ```

10. Keep that terminal window open while the bot is running.

## Commands
- `/awards_open` — opens the current month's voting panel.
- `/awards_close` — closes voting.
- `/awards_results` — posts the winners and any ties.

The commands are restricted in Discord's command permissions to members with Manage Server permission. The code also checks that permission when a command is used.

## Important
- The bot must be running for people to vote.
- Keep `jgw_awards.sqlite3` in the same folder as `bot.py`; it stores the votes. Back it up before moving the bot.
- If you close the terminal or shut down the computer hosting it, the bot goes offline.
- This version is designed for one server. Do not invite the same bot to multiple servers without changing the database design.
- The bot stores voter IDs and nominee IDs so it can enforce one vote per category and count results. Other server members cannot see individual votes, but the bot/database owner technically can.
- The bot uses Discord's built-in User Select component; Discord supplies the current server-member choices. No privileged Members or Message Content intent is required for this implementation.
