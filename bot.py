
import os
import random
import discord
from discord import app_commands
from datetime import timedelta

TOKEN = os.getenv("DISCORD_TOKEN")
GUILD_ID = 1536465238076170402

if not TOKEN:
    raise RuntimeError("DISCORD_TOKEN environment variable is missing!")


class HiraClient(discord.Client):
    def __init__(self):
        super().__init__(intents=discord.Intents.default())
        self.tree = app_commands.CommandTree(self)

    async def setup_hook(self):
        guild = discord.Object(id=GUILD_ID)
        self.tree.copy_global_to(guild=guild)
        await self.tree.sync(guild=guild)
        print("HIRA commands synced!")


client = HiraClient()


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
        "/ping - Check bot\n"
        "/help - Show commands\n"
        "/join - Join your voice channel\n"
        "/leave - Leave voice channel\n"
        "/kick - Kick member\n"
        "/ban - Ban member\n"
        "/unban - Unban by user ID\n"
        "/timeout - Timeout member\n"
        "/serverinfo - Server information\n"
        "/userinfo - Member information\n"
        "/avatar - Show avatar\n"
        "/roll - Roll dice\n"
        "/coinflip - Flip coin\n"
        "/eightball - Ask a question"
    )


@client.tree.command(name="join", description="Join your voice channel")
async def join(interaction: discord.Interaction):
    if not interaction.user.voice:
        await interaction.response.send_message(
            "Join a voice channel first!", ephemeral=True
        )
        return

    channel = interaction.user.voice.channel
    await interaction.response.defer()

    try:
        if interaction.guild.voice_client:
            await interaction.guild.voice_client.move_to(channel)
        else:
            await channel.connect(timeout=20, reconnect=True)

        await interaction.followup.send(f"Joined **{channel.name}** 🎧")

    except Exception as e:
        print(f"Join error: {e}")
        await interaction.followup.send(
            "Could not join. Check voice permissions and hosting logs."
        )


@client.tree.command(name="leave", description="Leave voice channel")
async def leave(interaction: discord.Interaction):
    voice = interaction.guild.voice_client

    if voice:
        await voice.disconnect()
        await interaction.response.send_message("HIRA left the voice channel 👋")
    else:
        await interaction.response.send_message(
            "I am not in a voice channel.", ephemeral=True
        )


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
    except Exception as e:
        await interaction.response.send_message(f"Could not unban: {e}", ephemeral=True)


@client.tree.command(name="timeout", description="Timeout a member")
@app_commands.default_permissions(moderate_members=True)
async def timeout(interaction: discord.Interaction, member: discord.Member, minutes: app_commands.Range[int, 1, 40320]):
    await member.timeout(timedelta(minutes=minutes))
    await interaction.response.send_message(
        f"{member} timed out for {minutes} minutes."
    )


@client.tree.command(name="serverinfo", description="Show server information")
async def serverinfo(interaction: discord.Interaction):
    g = interaction.guild
    await interaction.response.send_message(
        f"**{g.name}**\nMembers: {g.member_count}\nServer ID: {g.id}"
    )


@client.tree.command(name="userinfo", description="Show member information")
async def userinfo(interaction: discord.Interaction, member: discord.Member = None):
    member = member or interaction.user
    await interaction.response.send_message(
        f"**{member}**\nID: {member.id}\nJoined: {member.joined_at}"
    )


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
    answers = [
        "Yes!", "No!", "Maybe!", "Definitely!",
        "Ask again later!", "It looks good!"
    ]
    await interaction.response.send_message(
        f"**Question:** {question}\n🎱 {random.choice(answers)}"
    )


@client.tree.error
async def on_app_command_error(interaction: discord.Interaction, error: app_commands.AppCommandError):
    print(f"Command error: {error}")
    message = "Something went wrong. Check bot permissions and hosting logs."

    if interaction.response.is_done():
        await interaction.followup.send(message, ephemeral=True)
    else:
        await interaction.response.send_message(message, ephemeral=True)


client.run(TOKEN)
