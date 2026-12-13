"""Kit Music Bot — premium-style Discord music bot for Sam.

Plays music in voice channels, reads Spotify playlists/Liked Songs metadata
(Spotify does not allow bots to stream its audio, so matching audio is
resolved from YouTube), and auto-picks songs in Sam's taste.
"""
import asyncio
import os
import random
import re
from collections import deque
from dataclasses import dataclass, field

import aiohttp
import discord
from discord import app_commands
from discord.ext import commands
from dotenv import load_dotenv
import yt_dlp

load_dotenv()

TOKEN = os.getenv("DISCORD_TOKEN", "").strip()
SPOTIFY_CLIENT_ID = os.getenv("SPOTIFY_CLIENT_ID", "").strip()
SPOTIFY_CLIENT_SECRET = os.getenv("SPOTIFY_CLIENT_SECRET", "").strip()
KIT_PLAYLIST_ID = os.getenv("KIT_PLAYLIST_ID", "1DfEyH88rsqU0I6Qf0ByJ9").strip()
PREFIX = os.getenv("PREFIX", "!")
VERSION = "1.6.0"
# Auto-update: URL of a version.json manifest, e.g. a GitHub raw link:
# {"version": "1.2.0", "bot_py_url": "https://raw.githubusercontent.com/USER/REPO/main/bot.py",
#  "requirements_url": "https://raw.githubusercontent.com/USER/REPO/main/requirements.txt"}
UPDATE_MANIFEST_URL = os.getenv("UPDATE_MANIFEST_URL", "").strip()

# Optional YouTube cookies (needed on datacenter hosts like Railway where
# YouTube blocks anonymous requests). Put base64 of a Netscape cookies.txt
# in YOUTUBE_COOKIES_B64 (Railway Variables / .env only, never in repo).
# Use a throwaway Google account, not your main one.
COOKIES_FILE = ""
_cookies_b64 = os.getenv("YOUTUBE_COOKIES_B64", "").strip()
if _cookies_b64:
    try:
        import base64, tempfile
        _fd, COOKIES_FILE = tempfile.mkstemp(suffix="-cookies.txt")
        with os.fdopen(_fd, "wb") as _f:
            _f.write(base64.b64decode(_cookies_b64))
        print("YouTube cookies loaded from YOUTUBE_COOKIES_B64")
    except Exception as _e:
        print(f"YouTube cookies decode failed: {_e}")
        COOKIES_FILE = ""


# Sam's taste seeds (learned 2026-12-13): dark/confident, motivational,
# Notion-style emotional. Used by /autopick when Spotify creds are absent.
SEED_SONGS = [
    "Starboy The Weeknd", "Sacrifice The Weeknd", "Out of Time The Weeknd",
    "Moth To A Flame Swedish House Mafia The Weeknd", "greedy Tate McRae",
    "Take What You Want Post Malone", "PILLOWTALK ZAYN",
    "Agora Hills Doja Cat", "Paint The Town Red Doja Cat",
    "Legends Never Die Against The Current", "Hall of Fame The Script",
    "Lose Yourself Eminem", "Warriors Imagine Dragons",
    "drivers license Olivia Rodrigo", "a thousand years Christina Perri",
    "Notion The Rare Occasions", "Another Love Tom Odell",
    "Sweater Weather The Neighbourhood", "Chamber Of Reflection Mac DeMarco",
    "Die For You The Weeknd", "Creepin Metro Boomin The Weeknd",
    "Heartless The Weeknd", "Streets Doja Cat", "Snooze SZA",
]

FILTERS = {
    "none": "",
    "bassboost": "bass=g=12:f=110:w=0.6",
    "nightcore": "asetrate=48000*1.25,aresample=48000,atempo=1.0",
    "slowed": "asetrate=48000*0.85,aresample=48000",
    "8d": "apulsator=hz=0.09",
    "vaporwave": "asetrate=48000*0.8,aresample=48000,aecho=0.8:0.9:1000:0.3",
}

YTDL_OPTS = {
    "format": "bestaudio/best",
    "http_headers": {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0 Safari/537.36"},
    "extractor_args": {"youtube": {"player_client": ["android_vr", "ios", "web_safari", "tv", "android", "web"]}},
    "quiet": True,
    "no_warnings": True,
    "default_search": "ytsearch1",
    "extract_flat": False,
    "noplaylist": True,
    "socket_timeout": 20,
    "retries": 3,
}
FFMPEG_BEFORE = ('-reconnect 1 -reconnect_streamed 1 -reconnect_delay_max 5 '
                 '-headers "User-Agent: Mozilla/5.0 (Windows NT 10.0; Win64; x64) '
                 'AppleWebKit/537.36 Chrome/131.0 Safari/537.36\r\n"')

def _find_ffmpeg() -> str:
    import shutil
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return "ffmpeg"

FFMPEG_EXE = _find_ffmpeg()

# Load libopus explicitly (missing on slim Railway images -> silent vc.play failure)
if not discord.opus.is_loaded():
    import glob as _glob
    _candidates = (_glob.glob("/usr/lib/**/libopus.so*", recursive=True)
                   + _glob.glob("/usr/local/lib/**/libopus.so*", recursive=True)
                   + ["libopus.so.0", "libopus.so", "opus", "libopus-0.dll"])
    for _lib in _candidates:
        try:
            discord.opus.load_opus(_lib)
            break
        except Exception:
            continue



@dataclass
class Track:
    query: str
    title: str = ""
    requester: str = ""
    duration: int = 0
    thumbnail: str = ""
    webpage_url: str = ""


@dataclass
class GuildPlayer:
    queue: deque = field(default_factory=deque)
    current: Track | None = None
    loop: str = "off"          # off | song | queue
    shuffle: bool = False
    volume: float = 0.7
    audio_filter: str = "none"
    autoplay: bool = False
    stay_247: bool = False
    text_channel: discord.abc.Messageable | None = None
    history: list = field(default_factory=list)


players: dict[int, GuildPlayer] = {}


def get_player(guild_id: int) -> GuildPlayer:
    if guild_id not in players:
        players[guild_id] = GuildPlayer()
    return players[guild_id]


def fmt_duration(seconds: int) -> str:
    if not seconds:
        return "?:??"
    m, s = divmod(int(seconds), 60)
    h, m = divmod(m, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


async def resolve_track(track: Track) -> dict | None:
    """Resolve a search query / URL to a playable audio stream via yt-dlp.

    Tries several strategies so one blocked/age-gated result does not kill
    the song: multiple YouTube results, plain search, then SoundCloud.
    """
    loop = asyncio.get_running_loop()
    q = track.query.strip()
    if q.startswith("http"):
        attempts = [q]
    else:
        attempts = [
            f"ytsearch5:{q} official audio",
            f"ytsearch5:{q}",
            f"scsearch3:{q}",
        ]

    def _extract(query):
        opts = dict(YTDL_OPTS)
        if COOKIES_FILE:
            opts["cookiefile"] = COOKIES_FILE
        with yt_dlp.YoutubeDL(opts) as ydl:
            return ydl.extract_info(query, download=False)

    for query in attempts:
        try:
            info = await loop.run_in_executor(None, _extract, query)
        except Exception as e:
            print(f"resolve failed [{query}]: {type(e).__name__}: {e}")
            continue
        if not info:
            continue
        if "entries" in info:
            for entry in info["entries"]:
                if entry and entry.get("url"):
                    return entry
            continue
        if info.get("url"):
            return info
    print(f"resolve gave up for: {q}")
    return None


# ---------------- Spotify metadata ----------------
_spotify_token: dict = {"value": "", "expires": 0.0}


async def spotify_token(session: aiohttp.ClientSession) -> str:
    import time
    if _spotify_token["value"] and time.time() < _spotify_token["expires"]:
        return _spotify_token["value"]
    if not (SPOTIFY_CLIENT_ID and SPOTIFY_CLIENT_SECRET):
        return ""
    async with session.post(
        "https://accounts.spotify.com/api/token",
        data={"grant_type": "client_credentials"},
        auth=aiohttp.BasicAuth(SPOTIFY_CLIENT_ID, SPOTIFY_CLIENT_SECRET),
    ) as resp:
        if resp.status != 200:
            return ""
        data = await resp.json()
    _spotify_token["value"] = data.get("access_token", "")
    _spotify_token["expires"] = time.time() + data.get("expires_in", 3600) - 60
    return _spotify_token["value"]


SPOTIFY_RE = re.compile(
    r"open\.spotify\.com/(?:intl-[a-z]+/)?(track|album|playlist)/([A-Za-z0-9]+)")


async def spotify_queries(link_or_id: str) -> tuple[list[str], str]:
    """Return (search queries, display name) for a Spotify link/playlist id."""
    m = SPOTIFY_RE.search(link_or_id)
    kind, sid = (m.group(1), m.group(2)) if m else ("playlist", link_or_id.strip())
    async with aiohttp.ClientSession() as session:
        token = await spotify_token(session)
        if token:
            headers = {"Authorization": f"Bearer {token}"}
            queries: list[str] = []
            name = "Spotify"
            if kind == "track":
                url = f"https://api.spotify.com/v1/tracks/{sid}"
                async with session.get(url, headers=headers) as r:
                    if r.status == 200:
                        t = await r.json()
                        artist = t["artists"][0]["name"] if t.get("artists") else ""
                        queries = [f"{t['name']} {artist}"]
                        name = t["name"]
            elif kind == "album":
                url = f"https://api.spotify.com/v1/albums/{sid}/tracks?limit=50"
                async with session.get(url, headers=headers) as r:
                    if r.status == 200:
                        data = await r.json()
                        for t in data.get("items", []):
                            artist = t["artists"][0]["name"] if t.get("artists") else ""
                            queries.append(f"{t['name']} {artist}")
                        name = "Spotify album"
            else:  # playlist, paginated
                url = f"https://api.spotify.com/v1/playlists/{sid}"
                async with session.get(url, headers=headers) as r:
                    if r.status == 200:
                        name = (await r.json()).get("name", "Spotify playlist")
                url = (f"https://api.spotify.com/v1/playlists/{sid}/tracks"
                       "?limit=100&fields=items(track(name,artists(name))),next")
                while url:
                    async with session.get(url, headers=headers) as r:
                        if r.status != 200:
                            break
                        data = await r.json()
                    for item in data.get("items", []):
                        t = item.get("track") or {}
                        if t.get("name"):
                            artist = t["artists"][0]["name"] if t.get("artists") else ""
                            queries.append(f"{t['name']} {artist}")
                    url = data.get("next")
            if queries:
                return queries, name
        # No Spotify credentials: oEmbed works for a single track title.
        if kind == "track":
            url = f"https://open.spotify.com/oembed?url=https://open.spotify.com/track/{sid}"
            async with session.get(url) as r:
                if r.status == 200:
                    title = (await r.json()).get("title", "")
                    if title:
                        return [title], title
    if kind == "playlist" and sid == KIT_PLAYLIST_ID:
        return list(SEED_SONGS), "Kit playlist (seed picks — add Spotify keys for the live list)"
    return [], ""


# ---------------- Playback engine ----------------
class MusicBot(commands.Bot):
    def __init__(self):
        intents = discord.Intents.default()
        intents.message_content = True
        intents.voice_states = True
        super().__init__(command_prefix=PREFIX, intents=intents)

    async def setup_hook(self):
        await self.tree.sync()


bot = MusicBot()


async def ensure_voice(interaction: discord.Interaction) -> discord.VoiceClient | None:
    if not interaction.user.voice or not interaction.user.voice.channel:
        msg = "Join a voice channel first, then use the command."
        try:
            if interaction.response.is_done():
                await interaction.followup.send(msg, ephemeral=True)
            else:
                await interaction.response.send_message(msg, ephemeral=True)
        except discord.HTTPException:
            pass
        return None
    channel = interaction.user.voice.channel
    vc = interaction.guild.voice_client
    if vc is None:
        vc = await channel.connect()
    elif vc.channel != channel:
        await vc.move_to(channel)
    return vc


async def play_next(guild: discord.Guild):
    player = get_player(guild.id)
    vc = guild.voice_client
    if vc is None:
        return
    if player.current and player.loop == "song":
        next_track = player.current
    elif player.queue:
        if player.shuffle and len(player.queue) > 1:
            idx = random.randrange(len(player.queue))
            player.queue.rotate(-idx)
            next_track = player.queue.popleft()
            player.queue.rotate(idx)
        else:
            next_track = player.queue.popleft()
        if player.current and player.loop == "queue":
            player.queue.append(player.current)
    elif player.autoplay:
        pool = [s for s in SEED_SONGS
                if not player.current or s.lower() not in player.current.query.lower()]
        next_track = Track(query=random.choice(pool), requester="Autoplay")
    else:
        player.current = None
        if not player.stay_247:
            await asyncio.sleep(60)
            if guild.voice_client and not guild.voice_client.is_playing() \
                    and not get_player(guild.id).queue:
                await guild.voice_client.disconnect()
        return

    info = await resolve_track(next_track)
    if not info or not info.get("url"):
        if player.text_channel:
            await player.text_channel.send(
                f"Couldn't play **{next_track.query}**, skipping.")
        player.current = None
        await play_next(guild)
        return
    next_track.title = info.get("title") or next_track.query
    next_track.duration = info.get("duration") or 0
    next_track.thumbnail = info.get("thumbnail") or ""
    next_track.webpage_url = info.get("webpage_url") or ""
    player.current = next_track
    player.history.append(next_track.title)

    af = FILTERS.get(player.audio_filter, "")
    ffmpeg_opts = f'-vn -af {af}' if af else '-vn'
    source = discord.PCMVolumeTransformer(
        discord.FFmpegPCMAudio(info["url"], executable=FFMPEG_EXE, before_options=FFMPEG_BEFORE,
                               options=ffmpeg_opts),
        volume=player.volume)

    def _after(error):
        if error:
            print(f"Playback error: {error}")
        asyncio.run_coroutine_threadsafe(play_next(guild), bot.loop)

    try:
        vc.play(source, after=_after)
    except Exception as e:
        print(f"vc.play failed: {type(e).__name__}: {e}")
        if player.text_channel:
            await player.text_channel.send(
                f"⚠️ Playback failed for **{next_track.title}**: {type(e).__name__}: {e!r}\n"
                "If this says ffmpeg not found, install FFmpeg / redeploy.")
        player.current = None
        return
    if player.text_channel:
        embed = now_playing_embed(player)
        await player.text_channel.send(embed=embed, view=PlayerView(guild.id))


def now_playing_embed(player: GuildPlayer) -> discord.Embed:
    t = player.current
    embed = discord.Embed(
        title="🎵 Now Playing",
        description=f"**[{t.title}]({t.webpage_url})**" if t.webpage_url else f"**{t.title}**",
        color=discord.Color.from_rgb(30, 215, 96))
    embed.add_field(name="Duration", value=fmt_duration(t.duration))
    embed.add_field(name="Requested by", value=t.requester or "—")
    embed.add_field(name="Queue", value=f"{len(player.queue)} song(s)")
    embed.add_field(name="Loop", value=player.loop)
    embed.add_field(name="Filter", value=player.audio_filter)
    embed.add_field(name="Volume", value=f"{int(player.volume * 100)}%")
    if t.thumbnail:
        embed.set_thumbnail(url=t.thumbnail)
    return embed


class PlayerView(discord.ui.View):
    def __init__(self, guild_id: int):
        super().__init__(timeout=600)
        self.guild_id = guild_id

    @discord.ui.button(label="⏯ Pause/Resume", style=discord.ButtonStyle.secondary)
    async def pause_resume(self, interaction: discord.Interaction, _btn):
        vc = interaction.guild.voice_client
        if vc and vc.is_playing():
            vc.pause()
        elif vc and vc.is_paused():
            vc.resume()
        await interaction.response.defer()

    @discord.ui.button(label="⏭ Skip", style=discord.ButtonStyle.secondary)
    async def skip(self, interaction: discord.Interaction, _btn):
        vc = interaction.guild.voice_client
        if vc and (vc.is_playing() or vc.is_paused()):
            get_player(self.guild_id).loop = \
                "off" if get_player(self.guild_id).loop == "song" else get_player(self.guild_id).loop
            vc.stop()
        await interaction.response.defer()

    @discord.ui.button(label="🔁 Loop", style=discord.ButtonStyle.secondary)
    async def loop_btn(self, interaction: discord.Interaction, _btn):
        player = get_player(self.guild_id)
        player.loop = {"off": "song", "song": "queue", "queue": "off"}[player.loop]
        await interaction.response.send_message(f"Loop: **{player.loop}**", ephemeral=True)

    @discord.ui.button(label="🔀 Shuffle", style=discord.ButtonStyle.secondary)
    async def shuffle_btn(self, interaction: discord.Interaction, _btn):
        player = get_player(self.guild_id)
        items = list(player.queue)
        random.shuffle(items)
        player.queue = deque(items)
        await interaction.response.send_message("Queue shuffled 🔀", ephemeral=True)

    @discord.ui.button(label="⏹ Stop", style=discord.ButtonStyle.danger)
    async def stop_btn(self, interaction: discord.Interaction, _btn):
        player = get_player(self.guild_id)
        player.queue.clear()
        player.loop = "off"
        player.autoplay = False
        vc = interaction.guild.voice_client
        if vc:
            vc.stop()
        await interaction.response.defer()


async def enqueue(interaction: discord.Interaction, queries: list[str],
                  label: str):
    vc = await ensure_voice(interaction)
    if vc is None:
        return
    player = get_player(interaction.guild_id)
    player.text_channel = interaction.channel
    for q in queries:
        player.queue.append(Track(query=q, requester=interaction.user.display_name))
    msg = f"✅ Added **{len(queries)}** song(s) — {label}"
    try:
        if interaction.response.is_done():
            await interaction.followup.send(msg)
        else:
            await interaction.response.send_message(msg)
    except discord.HTTPException:
        if player.text_channel:
            await player.text_channel.send(msg)
    if not vc.is_playing() and not vc.is_paused():
        await play_next(interaction.guild)


# ---------------- Slash commands ----------------
@bot.tree.command(name="play", description="Play a song by name or link (YouTube/Spotify)")
@app_commands.describe(query="Song name, YouTube link, or Spotify link")
async def play_cmd(interaction: discord.Interaction, query: str):
    await interaction.response.defer()
    if "open.spotify.com" in query:
        queries, name = await spotify_queries(query)
        if not queries:
            await interaction.followup.send(
                "Couldn't read that Spotify link. Add Spotify keys in .env "
                "for playlists/albums, or paste the song name.")
            return
        vc = await ensure_voice(interaction)
        if vc is None:
            return
        player = get_player(interaction.guild_id)
        player.text_channel = interaction.channel
        for q in queries:
            player.queue.append(Track(query=q, requester=interaction.user.display_name))
        await interaction.followup.send(f"✅ Added **{len(queries)}** song(s) from {name}")
        if not vc.is_playing() and not vc.is_paused():
            await play_next(interaction.guild)
    else:
        vc = await ensure_voice(interaction)
        if vc is None:
            return
        player = get_player(interaction.guild_id)
        player.text_channel = interaction.channel
        player.queue.append(Track(query=query, requester=interaction.user.display_name))
        await interaction.followup.send(f"✅ Queued **{query}**")
        if not vc.is_playing() and not vc.is_paused():
            await play_next(interaction.guild)


@bot.tree.command(name="spotify", description="Play from a Spotify playlist (default: Kit playlist)")
@app_commands.describe(playlist="Spotify playlist link or ID (leave empty for Kit playlist)",
                       shuffle="Shuffle the playlist")
async def spotify_cmd(interaction: discord.Interaction,
                      playlist: str = "", shuffle: bool = True):
    await interaction.response.defer()
    queries, name = await spotify_queries(playlist or KIT_PLAYLIST_ID)
    if not queries:
        await interaction.followup.send(
            "Couldn't read that playlist. Add SPOTIFY_CLIENT_ID and "
            "SPOTIFY_CLIENT_SECRET in .env (free at developer.spotify.com).")
        return
    if shuffle:
        random.shuffle(queries)
    vc = await ensure_voice(interaction)
    if vc is None:
        return
    player = get_player(interaction.guild_id)
    player.text_channel = interaction.channel
    for q in queries:
        player.queue.append(Track(query=q, requester=interaction.user.display_name))
    await interaction.followup.send(
        f"🎧 Playing **{name}** — {len(queries)} songs queued"
        + (" (shuffled)" if shuffle else ""))
    if not vc.is_playing() and not vc.is_paused():
        await play_next(interaction.guild)


@bot.tree.command(name="autopick", description="Bot picks songs automatically in Sam's taste")
@app_commands.describe(count="How many songs to queue (1-25)")
async def autopick_cmd(interaction: discord.Interaction, count: int = 10):
    await interaction.response.defer()
    count = max(1, min(25, count))
    picks = random.sample(SEED_SONGS, min(count, len(SEED_SONGS)))
    await enqueue(interaction, picks, "auto-picked for you 🎲")


@bot.tree.command(name="queue", description="Show the queue")
async def queue_cmd(interaction: discord.Interaction):
    player = get_player(interaction.guild_id)
    if not player.current and not player.queue:
        await interaction.response.send_message("Queue is empty.")
        return
    lines = []
    if player.current:
        lines.append(f"▶️ **{player.current.title}** ({fmt_duration(player.current.duration)})")
    for i, t in enumerate(list(player.queue)[:15], 1):
        lines.append(f"{i}. {t.title or t.query}")
    if len(player.queue) > 15:
        lines.append(f"…and {len(player.queue) - 15} more")
    await interaction.response.send_message(
        embed=discord.Embed(title="🎶 Queue", description="\n".join(lines),
                            color=discord.Color.blurple()))


@bot.tree.command(name="skip", description="Skip the current song")
async def skip_cmd(interaction: discord.Interaction):
    vc = interaction.guild.voice_client
    player = get_player(interaction.guild_id)
    if player.loop == "song":
        player.loop = "off"
    if vc and (vc.is_playing() or vc.is_paused()):
        vc.stop()
        await interaction.response.send_message("⏭ Skipped")
    else:
        await interaction.response.send_message("Nothing is playing.", ephemeral=True)


@bot.tree.command(name="pause", description="Pause playback")
async def pause_cmd(interaction: discord.Interaction):
    vc = interaction.guild.voice_client
    if vc and vc.is_playing():
        vc.pause()
        await interaction.response.send_message("⏸ Paused")
    else:
        await interaction.response.send_message("Nothing is playing.", ephemeral=True)


@bot.tree.command(name="resume", description="Resume playback")
async def resume_cmd(interaction: discord.Interaction):
    vc = interaction.guild.voice_client
    if vc and vc.is_paused():
        vc.resume()
        await interaction.response.send_message("▶️ Resumed")
    else:
        await interaction.response.send_message("Nothing is paused.", ephemeral=True)


@bot.tree.command(name="stop", description="Stop music and clear the queue")
async def stop_cmd(interaction: discord.Interaction):
    player = get_player(interaction.guild_id)
    player.queue.clear()
    player.loop = "off"
    player.autoplay = False
    vc = interaction.guild.voice_client
    if vc:
        vc.stop()
    await interaction.response.send_message("⏹ Stopped and queue cleared")


@bot.tree.command(name="leave", description="Disconnect the bot from voice")
async def leave_cmd(interaction: discord.Interaction):
    vc = interaction.guild.voice_client
    if vc:
        await vc.disconnect()
    await interaction.response.send_message("👋 Left the voice channel")


@bot.tree.command(name="loop", description="Loop mode: off, song, or queue")
@app_commands.choices(mode=[
    app_commands.Choice(name="off", value="off"),
    app_commands.Choice(name="song", value="song"),
    app_commands.Choice(name="queue", value="queue")])
async def loop_cmd(interaction: discord.Interaction, mode: str):
    get_player(interaction.guild_id).loop = mode
    await interaction.response.send_message(f"🔁 Loop: **{mode}**")


@bot.tree.command(name="shuffle", description="Shuffle the queue")
async def shuffle_cmd(interaction: discord.Interaction):
    player = get_player(interaction.guild_id)
    items = list(player.queue)
    random.shuffle(items)
    player.queue = deque(items)
    player.shuffle = not player.shuffle
    await interaction.response.send_message(
        f"🔀 Queue shuffled (shuffle mode {'on' if player.shuffle else 'off'})")


@bot.tree.command(name="volume", description="Set volume 0-150")
async def volume_cmd(interaction: discord.Interaction, percent: int):
    percent = max(0, min(150, percent))
    player = get_player(interaction.guild_id)
    player.volume = percent / 100
    vc = interaction.guild.voice_client
    if vc and isinstance(vc.source, discord.PCMVolumeTransformer):
        vc.source.volume = player.volume
    await interaction.response.send_message(f"🔊 Volume: **{percent}%**")


@bot.tree.command(name="nowplaying", description="Show the current song")
async def nowplaying_cmd(interaction: discord.Interaction):
    player = get_player(interaction.guild_id)
    if not player.current:
        await interaction.response.send_message("Nothing is playing.")
        return
    await interaction.response.send_message(
        embed=now_playing_embed(player), view=PlayerView(interaction.guild_id))


@bot.tree.command(name="filter", description="Audio filter (applies from next song)")
@app_commands.choices(name=[app_commands.Choice(name=k, value=k) for k in FILTERS])
async def filter_cmd(interaction: discord.Interaction, name: str):
    get_player(interaction.guild_id).audio_filter = name
    await interaction.response.send_message(
        f"🎛 Filter: **{name}** (starts from the next song; /skip to apply now)")


@bot.tree.command(name="autoplay", description="Keep playing similar songs when queue ends")
async def autoplay_cmd(interaction: discord.Interaction, enabled: bool):
    get_player(interaction.guild_id).autoplay = enabled
    await interaction.response.send_message(
        f"♾️ Autoplay {'**on** — music never stops' if enabled else '**off**'}")


@bot.tree.command(name="stay247", description="Stay in voice channel 24/7")
async def stay_cmd(interaction: discord.Interaction, enabled: bool):
    get_player(interaction.guild_id).stay_247 = enabled
    await interaction.response.send_message(
        f"🕐 24/7 mode {'**on**' if enabled else '**off**'}")


@bot.tree.command(name="lyrics", description="Lyrics for the current song")
async def lyrics_cmd(interaction: discord.Interaction):
    await interaction.response.defer()
    player = get_player(interaction.guild_id)
    if not player.current:
        await interaction.followup.send("Nothing is playing.")
        return
    title = re.sub(r"\(.*?\)|\[.*?\]", "", player.current.title).strip()
    async with aiohttp.ClientSession() as session:
        async with session.get("https://lrclib.net/api/search",
                               params={"q": title}) as r:
            results = await r.json() if r.status == 200 else []
    lyrics = ""
    for item in results or []:
        if item.get("plainLyrics"):
            lyrics = item["plainLyrics"]
            break
    if not lyrics:
        await interaction.followup.send(f"No lyrics found for **{title}**.")
        return
    if len(lyrics) > 3800:
        lyrics = lyrics[:3800] + "\n…"
    await interaction.followup.send(embed=discord.Embed(
        title=f"🎤 {title}", description=lyrics, color=discord.Color.blurple()))


@bot.tree.command(name="musichelp", description="All music commands")
async def help_cmd(interaction: discord.Interaction):
    await interaction.response.send_message(embed=discord.Embed(
        title="🎵 Kit Music Bot",
        description=(
            "**/play** name or link • **/spotify** playlist (Kit by default)\n"
            "**/autopick** bot chooses in Sam's taste • **/queue**\n"
            "**/skip /pause /resume /stop /leave**\n"
            "**/loop** off/song/queue • **/shuffle** • **/volume**\n"
            "**/nowplaying** • **/lyrics** • **/filter** bassboost/nightcore/slowed/8d\n"
            "**/autoplay** never-ending music • **/stay247** stay in VC"),
        color=discord.Color.from_rgb(30, 215, 96)))



# ---------------- Auto-update ----------------
def _ver_tuple(v: str):
    return tuple(int(x) for x in re.findall(r"\d+", v)[:3]) or (0,)


async def check_for_update(apply: bool = False) -> str:
    """Check UPDATE_MANIFEST_URL for a newer bot.py; optionally apply + restart."""
    if not UPDATE_MANIFEST_URL:
        return "Auto-update is not set up yet (UPDATE_MANIFEST_URL is empty in .env)."
    async with aiohttp.ClientSession() as session:
        async with session.get(UPDATE_MANIFEST_URL) as r:
            if r.status != 200:
                return f"Update check failed (HTTP {r.status})."
            manifest = await r.json(content_type=None)
        latest = str(manifest.get("version", ""))
        if _ver_tuple(latest) <= _ver_tuple(VERSION):
            return f"Already up to date (v{VERSION})."
        if not apply:
            return f"Update available: v{VERSION} -> v{latest}. Use /update to install."
        bot_url = manifest.get("bot_py_url", "")
        if not bot_url:
            return "Manifest has no bot_py_url."
        async with session.get(bot_url) as r:
            if r.status != 200:
                return f"Download failed (HTTP {r.status})."
            new_code = await r.text()
    if "MusicBot" not in new_code or len(new_code) < 5000:
        return "Downloaded file does not look like bot.py — update cancelled, nothing changed."
    here = os.path.dirname(os.path.abspath(__file__))
    target = os.path.join(here, "bot.py")
    backup = os.path.join(here, "bot.py.bak")
    with open(target, "r", encoding="utf-8") as f:
        old_code = f.read()
    with open(backup, "w", encoding="utf-8") as f:
        f.write(old_code)
    with open(target, "w", encoding="utf-8") as f:
        f.write(new_code)
    req_url = manifest.get("requirements_url", "")
    if req_url:
        async with aiohttp.ClientSession() as session:
            async with session.get(req_url) as r:
                if r.status == 200:
                    with open(os.path.join(here, "requirements.txt"), "wb") as f:
                        f.write(await r.read())
        proc = await asyncio.create_subprocess_shell(
            f'"{os.sys.executable}" -m pip install -r requirements.txt', cwd=here)
        await proc.wait()
    print(f"Updated v{VERSION} -> v{latest}. Restarting...")
    os.execv(os.sys.executable, [os.sys.executable, target])
    return f"Updated to v{latest}, restarting."


@bot.tree.command(name="update", description="Check for bot updates and install (admin only)")
async def update_cmd(interaction: discord.Interaction):
    if not interaction.user.guild_permissions.administrator:
        await interaction.response.send_message(
            "Only a server admin can update the bot.", ephemeral=True)
        return
    await interaction.response.defer()
    result = await check_for_update(apply=True)
    await interaction.followup.send(f"🔄 {result}")


@bot.tree.command(name="version", description="Bot version and update status")
async def version_cmd(interaction: discord.Interaction):
    await interaction.response.defer(ephemeral=True)
    status = await check_for_update(apply=False)
    await interaction.followup.send(f"Kit Music Bot **v{VERSION}**\n{status}", ephemeral=True)

@bot.event
async def on_ready():
    import shutil
    print(f"Kit Music Bot v{VERSION} online as {bot.user} — {len(bot.guilds)} server(s)")
    print(f"ffmpeg: {shutil.which('ffmpeg')} | opus loaded: {discord.opus.is_loaded()}")
    if UPDATE_MANIFEST_URL:
        try:
            print("Auto-update:", await check_for_update(apply=True))
        except Exception as e:
            print("Auto-update check failed:", e)
    await bot.change_presence(activity=discord.Activity(
        type=discord.ActivityType.listening, name="/play 🎵"))


if __name__ == "__main__":
    if not TOKEN:
        raise SystemExit("DISCORD_TOKEN is empty. Copy .env.example to .env "
                         "and paste your bot token there (never in chat).")
    bot.run(TOKEN)
