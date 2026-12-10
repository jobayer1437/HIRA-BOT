import os
import random
import asyncio
import tempfile
from pathlib import Path
from datetime import timedelta

import discord
from discord import app_commands

TOKEN = os.getenv("DISCORD_TOKEN")
GUILD_ID = 1536465238076170402

if not TOKEN:
    raise RuntimeError("DISCORD_TOKEN environment variable is missing!")

# HIRA music currently accepts audio files attached to /play.
# The hosting environment must have the FFmpeg executable installed.
AUDIO_EXTENSIONS = {".mp3", ".wav", ".ogg", ".m4a", ".flac"}
MAX_AUDIO_SIZE = 25 * 1024 * 1024  # 25 MB safety limit


class Track:
    def __init__(self, path: str, title: str, requester: str):
        self.path = path
        self.title = title
        self.requester = requester


class GuildPlayer:
    def __init__(self):
        self.queue = []
        self.current = None
        self.last_track = None
        self.loop_current = False
        self.auto = False
        self.volume = 0.5
        self.panel_message = None
        self.lock = asyncio.Lock()


players = {}


def get_player(guild_id: int) -> GuildPlayer:
    if guild_id not in players:
        players[guild_id] = GuildPlayer()
    return players[guild_id]


class HiraClient(discord.Client):
    def __init__(self):
        intents = discord.Intents.default()
        super().__init__(intents=intents)
        self.tree = app_commands.CommandTree(self)

    async def setup_hook(self):
        guild = discord.Object(id=GUILD_ID)
        self.tree.copy_global_to(guild=guild)
        await self.tree.sync(guild=guild)
        print("HIRA commands synced!")


client = HiraClient()


async def update_panel(guild: discord.Guild):
    player = get_player(guild.id)
    message = player.panel_message
    if message is None:
        return
    current = player.current.title if player.current else "Nothing playing"
    embed = discord.Embed(title="🎧 HIRA MUSIC PLAYER", color=discord.Color.blurple())
    embed.add_field(name="Now Playing", value=current, inline=False)
    embed.add_field(name="Queue", value=f"{len(player.queue)} track(s)", inline=True)
    embed.add_field(name="Volume", value=f"{int(player.volume * 100)}%", inline=True)
    embed.add_field(name="Loop", value="On" if player.loop_current else "Off", inline=True)
    embed.add_field(name="Auto", value="On" if player.auto else "Off", inline=True)
    try:
        await message.edit(embed=embed, view=MusicControls(guild.id))
    except (discord.NotFound, discord.Forbidden, discord.HTTPException):
        player.panel_message = None


async def play_track(guild: discord.Guild):
    player = get_player(guild.id)
    async with player.lock:
        voice = guild.voice_client
        if voice is None or not voice.is_connected() or voice.is_playing() or voice.is_paused():
            return
        if player.current is None:
            if player.queue:
                player.current = player.queue.pop(0)
            elif player.auto and player.last_track and Path(player.last_track.path).exists():
                player.current = player.last_track
            else:
                await update_panel(guild)
                return
        track = player.current
        if not Path(track.path).exists():
            player.current = None
            asyncio.create_task(play_track(guild))
            return
        source = discord.PCMVolumeTransformer(
            discord.FFmpegPCMAudio(track.path), volume=player.volume
        )

        def after_play(error):
            if error:
                print(f"HIRA music playback error: {error}")
            asyncio.run_coroutine_threadsafe(finish_track(guild), client.loop)

        try:
            voice.play(source, after=after_play)
        except Exception as exc:
            print(f"Could not start audio: {exc}")
            player.current = None
            asyncio.create_task(play_track(guild))
            return
    await update_panel(guild)


async def finish_track(guild: discord.Guild):
    player = get_player(guild.id)
    async with player.lock:
        finished = player.current
        if player.loop_current and finished and Path(finished.path).exists():
            # Keep the same track and replay it.
            pass
        elif player.queue:
            if finished:
                try:
                    Path(finished.path).unlink(missing_ok=True)
                except OSError:
                    pass
            player.current = None
        elif player.auto and finished and Path(finished.path).exists():
            # Auto mode repeats the last track after the queue becomes empty.
            player.last_track = finished
            player.current = None
        else:
            if finished:
                try:
                    Path(finished.path).unlink(missing_ok=True)
                except OSError:
                    pass
            player.current = None
    await play_track(guild)
    await update_panel(guild)


async def ensure_voice(interaction: discord.Interaction):
    if not interaction.guild:
        await interaction.response.send_message("Use this command in a server.", ephemeral=True)
        return None
    if not interaction.user.voice or not interaction.user.voice.channel:
        await interaction.response.send_message("Join a voice channel first!", ephemeral=True)
        return None
    channel = interaction.user.voice.channel
    voice = interaction.guild.voice_client
    try:
        if voice and voice.is_connected():
            if voice.channel != channel:
                await voice.move_to(channel)
        else:
            await channel.connect(timeout=20, reconnect=True)
        return channel
    except Exception as exc:
        print(f"Voice connection error: {exc}")
        await interaction.followup.send(
            "Could not join that voice channel. Check HIRA's Connect and Speak permissions, and make sure FFmpeg is installed.",
            ephemeral=True,
        )
        return None


class VolumeModal(discord.ui.Modal, title="HIRA Volume"):
    volume = discord.ui.TextInput(
        label="Volume (0 to 100)", placeholder="Example: 60", min_length=1, max_length=3
    )

    def __init__(self, guild_id: int):
        super().__init__()
        self.guild_id = guild_id

    async def on_submit(self, interaction: discord.Interaction):
        try:
            value = int(str(self.volume.value))
            if not 0 <= value <= 100:
                raise ValueError
        except ValueError:
            await interaction.response.send_message("Enter a number from 0 to 100.", ephemeral=True)
            return
        player = get_player(self.guild_id)
        player.volume = value / 100
        voice = interaction.guild.voice_client if interaction.guild else None
        if voice and voice.source and isinstance(voice.source, discord.PCMVolumeTransformer):
            voice.source.volume = player.volume
        await interaction.response.send_message(f"🔊 Volume set to {value}%", ephemeral=True)
        if interaction.guild:
            await update_panel(interaction.guild)


class MusicControls(discord.ui.View):
    def __init__(self, guild_id: int):
        super().__init__(timeout=3600)
        self.guild_id = guild_id

    async def get_voice(self, interaction: discord.Interaction):
        if not interaction.guild or interaction.guild.id != self.guild_id:
            await interaction.response.send_message("This player belongs to another server.", ephemeral=True)
            return None
        voice = interaction.guild.voice_client
        if not voice or not voice.is_connected():
            await interaction.response.send_message("HIRA is not in a voice channel. Use /join first.", ephemeral=True)
            return None
        return voice

    @discord.ui.button(label="Pause / Resume", emoji="▶️", style=discord.ButtonStyle.success, row=0)
    async def resume_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        voice = await self.get_voice(interaction)
        if voice is None:
            return
        if voice.is_paused():
            voice.resume()
            await interaction.response.send_message("▶️ Resumed.", ephemeral=True)
        elif voice.is_playing():
            voice.pause()
            await interaction.response.send_message("⏸️ Paused.", ephemeral=True)
        else:
            await interaction.response.send_message("Nothing is playing. Use /play to add audio.", ephemeral=True)

    @discord.ui.button(label="Skip", emoji="⏭️", style=discord.ButtonStyle.primary, row=0)
    async def skip_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        voice = await self.get_voice(interaction)
        if voice is None:
            return
        if voice.is_playing() or voice.is_paused():
            get_player(self.guild_id).loop_current = False
            voice.stop()
            await interaction.response.send_message("⏭️ Skipped.", ephemeral=True)
        else:
            await interaction.response.send_message("Nothing is playing.", ephemeral=True)

    @discord.ui.button(label="Stop", emoji="⏹️", style=discord.ButtonStyle.danger, row=0)
    async def stop_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        voice = await self.get_voice(interaction)
        if voice is None:
            return
        player = get_player(self.guild_id)
        player.queue.clear()
        player.loop_current = False
        player.auto = False
        if voice.is_playing() or voice.is_paused():
            voice.stop()
        else:
            player.current = None
        await interaction.response.send_message("⏹️ Playback stopped and queue cleared.", ephemeral=True)
        await update_panel(interaction.guild)

    @discord.ui.button(label="Queue", emoji="📜", style=discord.ButtonStyle.secondary, row=0)
    async def queue_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        player = get_player(self.guild_id)
        lines = []
        if player.current:
            lines.append(f"**Now:** {player.current.title}")
        lines.extend(f"{i}. {track.title}" for i, track in enumerate(player.queue, start=1))
        await interaction.response.send_message("\n".join(lines) if lines else "Queue is empty.", ephemeral=True)

    @discord.ui.button(label="Volume", emoji="🔊", style=discord.ButtonStyle.secondary, row=1)
    async def volume_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(VolumeModal(self.guild_id))

    @discord.ui.button(label="Loop", emoji="🔁", style=discord.ButtonStyle.secondary, row=1)
    async def loop_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        player = get_player(self.guild_id)
        player.loop_current = not player.loop_current
        await interaction.response.send_message(f"🔁 Loop {'enabled' if player.loop_current else 'disabled'}.", ephemeral=True)
        await update_panel(interaction.guild)

    @discord.ui.button(label="Auto", emoji="🤖", style=discord.ButtonStyle.secondary, row=1)
    async def auto_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        player = get_player(self.guild_id)
        player.auto = not player.auto
        await interaction.response.send_message(
            f"🤖 Auto-repeat {'enabled' if player.auto else 'disabled'}. When the queue is empty, the last track will {'repeat' if player.auto else 'not repeat'}.",
            ephemeral=True,
        )
        await update_panel(interaction.guild)


@client.event
async def on_ready():
    print(f"HIRA is online: {client.user}")


@client.tree.command(name="ping", description="Check HIRA bot")
async def ping(interaction: discord.Interaction):
    await interaction.response.send_message("Pong! HIRA is online ✨")


@client.tree.command(name="help", description="Show HIRA commands")
async def help_command(interaction: discord.Interaction):
    await interaction.response.send_message(
        "**HIRA BOT COMMANDS ✨**\n"
        "/ping - Check bot\n/help - Show commands\n/join - Join your voice channel\n/leave - Leave voice channel\n"
        "/play - Play an attached audio file\n/kick - Kick member\n/ban - Ban member\n/unban - Unban by user ID\n"
        "/timeout - Timeout member\n/serverinfo - Server information\n/userinfo - Member information\n"
        "/avatar - Show avatar\n/roll - Roll dice\n/coinflip - Flip coin\n/eightball - Ask a question"
    )


@client.tree.command(name="join", description="Join your voice channel")
async def join(interaction: discord.Interaction):
    if not interaction.user.voice:
        await interaction.response.send_message("Join a voice channel first!", ephemeral=True)
        return
    await interaction.response.defer()
    channel = interaction.user.voice.channel
    try:
        if interaction.guild.voice_client:
            await interaction.guild.voice_client.move_to(channel)
        else:
            await channel.connect(timeout=20, reconnect=True)
        await interaction.followup.send(f"Joined **{channel.name}** 🎧")
    except Exception as exc:
        print(f"Join error: {exc}")
        await interaction.followup.send("Could not join. Check voice permissions and hosting logs.")


@client.tree.command(name="leave", description="Leave voice channel")
async def leave(interaction: discord.Interaction):
    voice = interaction.guild.voice_client
    if voice:
        await voice.disconnect()
        player = get_player(interaction.guild.id)
        player.queue.clear()
        player.current = None
        player.last_track = None
        await interaction.response.send_message("HIRA left the voice channel 👋")
    else:
        await interaction.response.send_message("I am not in a voice channel.", ephemeral=True)


@client.tree.command(name="play", description="Play an audio file in your voice channel")
@app_commands.describe(audio="Attach an audio file you are allowed to use")
async def play(interaction: discord.Interaction, audio: discord.Attachment):
    ext = Path(audio.filename).suffix.lower()
    if ext not in AUDIO_EXTENSIONS:
        await interaction.response.send_message(
            "Please attach an MP3, WAV, OGG, M4A, or FLAC audio file.", ephemeral=True
        )
        return
    if audio.size > MAX_AUDIO_SIZE:
        await interaction.response.send_message("Audio file must be 25 MB or smaller.", ephemeral=True)
        return
    await interaction.response.defer()
    channel = await ensure_voice(interaction)
    if channel is None:
        return
    try:
        temp = tempfile.NamedTemporaryFile(delete=False, suffix=ext, prefix="hira_")
        temp_path = temp.name
        temp.close()
        await audio.save(temp_path)
    except Exception as exc:
        print(f"Audio download error: {exc}")
        await interaction.followup.send("Could not read that audio attachment.", ephemeral=True)
        return
    player = get_player(interaction.guild.id)
    track = Track(temp_path, Path(audio.filename).stem, interaction.user.display_name)
    player.queue.append(track)
    if player.panel_message is None:
        embed = discord.Embed(title="🎧 HIRA MUSIC PLAYER", color=discord.Color.blurple())
        embed.description = "Use the buttons below to control music."
        player.panel_message = await interaction.channel.send(embed=embed, view=MusicControls(interaction.guild.id))
    await interaction.followup.send(f"➕ Added **{track.title}** to the queue. HIRA is in **{channel.name}**.")
    await play_track(interaction.guild)
    await update_panel(interaction.guild)


@client.tree.command(name="kick", description="Kick a member")
@app_commands.default_permissions(kick_members=True)
async def kick(interaction: discord.Interaction, member: discord.Member, reason: str = "No reason"):
    if not interaction.guild.me.guild_permissions.kick_members:
        await interaction.response.send_message("I need Kick Members permission.")
        return
    await member.kick(reason=reason)
    await interaction.response.send_message(f"{member} was kicked. Reason: {reason}")


@client.tree.command(name="ban", description="Ban a member")
@app_commands.default_permissions(ban_members=True)
async def ban(interaction: discord.Interaction, member: discord.Member, reason: str = "No reason"):
    if not interaction.guild.me.guild_permissions.ban_members:
        await interaction.response.send_message("I need Ban Members permission.")
        return
    await member.ban(reason=reason)
    await interaction.response.send_message(f"{member} was banned. Reason: {reason}")


@client.tree.command(name="unban", description="Unban using user ID")
@app_commands.default_permissions(ban_members=True)
async def unban(interaction: discord.Interaction, user_id: str):
    try:
        user = discord.Object(id=int(user_id))
        await interaction.guild.unban(user)
        await interaction.response.send_message(f"Unbanned user ID: {user_id}")
    except Exception as exc:
        await interaction.response.send_message(f"Could not unban: {exc}", ephemeral=True)


@client.tree.command(name="timeout", description="Timeout a member")
@app_commands.default_permissions(moderate_members=True)
async def timeout(interaction: discord.Interaction, member: discord.Member, minutes: app_commands.Range[int, 1, 40320]):
    await member.timeout(timedelta(minutes=minutes))
    await interaction.response.send_message(f"{member} timed out for {minutes} minutes.")


@client.tree.command(name="serverinfo", description="Show server information")
async def serverinfo(interaction: discord.Interaction):
    g = interaction.guild
    await interaction.response.send_message(f"**{g.name}**\nMembers: {g.member_count}\nServer ID: {g.id}")


@client.tree.command(name="userinfo", description="Show member information")
async def userinfo(interaction: discord.Interaction, member: discord.Member = None):
    member = member or interaction.user
    await interaction.response.send_message(f"**{member}**\nID: {member.id}\nJoined: {member.joined_at}")


@client.tree.command(name="avatar", description="Show avatar")
async def avatar(interaction: discord.Interaction, member: discord.Member = None):
    member = member or interaction.user
    await interaction.response.send_message(member.display_avatar.url)


@client.tree.command(name="roll", description="Roll a dice")
async def roll(interaction: discord.Interaction):
    await interaction.response.send_message(f"🎲 You rolled: **{random.randint(1, 6)}**")


@client.tree.command(name="coinflip", description="Flip a coin")
async def coinflip(interaction: discord.Interaction):
    await interaction.response.send_message(f"🪙 **{random.choice(['Heads', 'Tails'])}**")


@client.tree.command(name="eightball", description="Ask the magic 8 ball")
async def eightball(interaction: discord.Interaction, question: str):
    answers = ["Yes!", "No!", "Maybe!", "Definitely!", "Ask again later!", "It looks good!"]
    await interaction.response.send_message(f"**Question:** {question}\n🎱 {random.choice(answers)}")


@client.tree.error
async def on_app_command_error(interaction: discord.Interaction, error: app_commands.AppCommandError):
    print(f"Command error: {error}")
    message = "Something went wrong. Check bot permissions and hosting logs."
    if interaction.response.is_done():
        await interaction.followup.send(message, ephemeral=True)
    else:
        await interaction.response.send_message(message, ephemeral=True)


client.run(TOKEN)
    
