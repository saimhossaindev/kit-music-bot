# Kit Music Bot 🎵

Premium-style Discord music bot built for Sam. Runs free on his PC.

## Features
- `/play` song name, YouTube link, or Spotify track/album/playlist link
- `/spotify` — plays a Spotify playlist (default: the shared **Kit** playlist), shuffled
- `/autopick` — bot picks songs automatically in Sam's taste
- Queue, skip, pause/resume, stop, loop (song/queue), shuffle, volume 0–150
- Now-playing card with buttons (pause, skip, loop, shuffle, stop)
- `/lyrics`, audio filters (bassboost, nightcore, slowed, 8d, vaporwave)
- `/autoplay` never-ending music, `/stay247` stay in voice channel

> Spotify does not let bots stream its audio directly. The bot reads your
> Spotify playlists and plays the matching audio from YouTube, so your
> Spotify songs play in Discord.

## Setup (one time, ~10 minutes)

### 1. Create the Discord bot
1. Go to https://discord.com/developers/applications → **New Application** → name it (e.g. "Kit Music").
2. Left menu **Bot** → **Add Bot** → **Reset Token** → copy the token.
3. On the same Bot page, turn ON **Message Content Intent** (under Privileged Gateway Intents). Save.
4. Left menu **OAuth2 → URL Generator**: tick scopes `bot` and `applications.commands`.
   Bot permissions: View Channel, Send Messages, Embed Links, Read Message History,
   Connect, Speak. Copy the generated URL, open it, invite the bot to your server.

### 2. Install on your PC
1. Unzip this folder anywhere (e.g. Desktop).
2. Double-click **install.bat** — it installs Python/FFmpeg if needed and all libraries.
3. Notepad opens `.env`: paste your bot token after `DISCORD_TOKEN=`. Save, close.
   **Never paste the token in any chat. Only in this .env file on your PC.**
4. Double-click **run.bat**. You should see "Kit Music Bot online".
5. Join a voice channel in Discord and type `/spotify` — music starts 🎧

### 3. Spotify keys (recommended, free, 3 minutes)
Without these, `/spotify` uses built-in seed picks. With these, it reads your
real Kit playlist and any Spotify playlist link.
1. Go to https://developer.spotify.com/dashboard → log in → **Create app**.
2. Name: Kit Music. Redirect URI: `http://localhost:8888/callback` (not used, just required).
3. Open the app → **Settings** → copy **Client ID** and **Client Secret**.
4. Paste them into `.env` after `SPOTIFY_CLIENT_ID=` and `SPOTIFY_CLIENT_SECRET=`.
5. Restart run.bat.

## Notes
- The bot is online while run.bat is open and your PC is on. For 24/7, move
  this same folder to a VPS later — no code changes needed.
- Keep this bot separate from the Kit assistant/voice bot so music and Kit
  talking can be in the same voice channel together.
- If slash commands don't appear, wait a minute and restart Discord (Ctrl+R).

## Auto-update
The bot can update itself. One-time setup:
1. Create a free GitHub repo (e.g. `kit-music-bot`) and upload `bot.py`,
   `requirements.txt`, and `version.json` from this folder.
2. Edit `version.json` in the repo: set your real GitHub username in the URLs.
3. In `.env` set:
   `UPDATE_MANIFEST_URL=https://raw.githubusercontent.com/saimhossaindev/kit-music-bot/main/version.json`
4. Restart run.bat. From then on, every start the bot checks for a newer
   version, downloads it, backs up the old bot.py as `bot.py.bak`, installs
   any new libraries, and restarts itself. Admins can also run `/update`
   anytime, and `/version` shows the current version.
When Kit gives you a new version, upload the new bot.py to the repo and bump
the version number in version.json — your PC bot updates itself on next start.

## Deploy on Railway (24/7)
1. Push this project to GitHub (repo: saimhossaindev/kit-music-bot).
2. Go to railway.app -> New Project -> Deploy from GitHub repo -> kit-music-bot.
3. Open the service -> Variables -> add:
   - `DISCORD_TOKEN` = your bot token (only here and in local .env, never in chat/repo)
   - `SPOTIFY_CLIENT_ID` / `SPOTIFY_CLIENT_SECRET` (optional, for real Spotify playlists)
   - `KIT_PLAYLIST_ID` = 1DfEyH88rsqU0I6Qf0ByJ9
   - Leave `UPDATE_MANIFEST_URL` empty on Railway: pushing to GitHub redeploys automatically.
4. Deploy. This is a worker (no website/port needed). FFmpeg is installed
   automatically via nixpacks.toml. Check Deploy Logs for "Kit Music Bot online".
5. Stop run.bat on your PC so only one copy of the bot is online.
