import os
import sqlite3
from datetime import datetime
from zoneinfo import ZoneInfo

import discord
from discord import app_commands
from discord.ext import commands
from dotenv import load_dotenv

load_dotenv()

TOKEN = os.getenv("DISCORD_TOKEN")
DB_FILE = "jgw_awards.sqlite3"
TZ = ZoneInfo("Asia/Kolkata")

AWARDS = {
    "yapper": "🗣️ Certified Yapper",
    "astrologer": "🔮 Best Astrologer",
    "chaos": "🌀 Agent of Chaos",
    "comedian": "😂 Server Comedian",
    "beyond": "🌌 Beyond the Stars",
}

AWARD_DESCRIPTIONS = {
    "yapper": "The person keeping the server alive with their yappology.",
    "astrologer": (
        "The most intellectual astrologer, with insightful predictions "
        "and an impressive depth of knowledge."
    ),
    "chaos": (
        "The unpredictable force behind the server's wildest moments, "
        "random plot twists and beautiful chaos."
    ),
    "comedian": (
        "The one who never misses a chance to make the server laugh, "
        "with impeccable timing and legendary humour."
    ),
    "beyond": "For the member bringing the best conversations beyond astrology.",
}

if not TOKEN:
    raise RuntimeError("DISCORD_TOKEN is missing. Add it to your .env file.")


def db():
    return sqlite3.connect(DB_FILE)


def init_db():
    with db() as con:
        con.execute(
            "CREATE TABLE IF NOT EXISTS settings "
            "(key TEXT PRIMARY KEY, value TEXT NOT NULL)"
        )
        con.execute("""
            CREATE TABLE IF NOT EXISTS votes (
                cycle TEXT NOT NULL,
                category TEXT NOT NULL,
                voter_id INTEGER NOT NULL,
                nominee_id INTEGER NOT NULL,
                PRIMARY KEY (cycle, category, voter_id)
            )
        """)


def get_setting(key):
    with db() as con:
        row = con.execute(
            "SELECT value FROM settings WHERE key=?", (key,)
        ).fetchone()
    return row[0] if row else ""


def set_setting(key, value):
    with db() as con:
        con.execute(
            "INSERT INTO settings(key,value) VALUES(?,?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, value),
        )


class AwardUserSelect(discord.ui.UserSelect):
    def __init__(self, category, row):
        super().__init__(
            placeholder=f"Vote: {AWARDS[category]}",
            min_values=1,
            max_values=1,
            custom_id=f"jgw_awards:{category}",
            row=row,
        )
        self.category = category

    async def callback(self, interaction: discord.Interaction):
        cycle = get_setting("active_cycle")
        active_message_id = get_setting("active_message_id")

        # Stops old monthly panels from accepting votes for a newer month.
        if (
            not cycle
            or not interaction.message
            or str(interaction.message.id) != active_message_id
        ):
            await interaction.response.send_message(
                "This voting panel is closed.", ephemeral=True
            )
            return

        nominee = self.values[0]  # Discord resolves this to a guild Member.
        if nominee.bot:
            await interaction.response.send_message(
                "Bots aren't eligible for awards.", ephemeral=True
            )
            return
        if nominee.id == interaction.user.id:
            await interaction.response.send_message(
                "You can't vote for yourself.", ephemeral=True
            )
            return

        with db() as con:
            con.execute(
                "INSERT INTO votes(cycle,category,voter_id,nominee_id) "
                "VALUES(?,?,?,?) "
                "ON CONFLICT(cycle,category,voter_id) "
                "DO UPDATE SET nominee_id=excluded.nominee_id",
                (cycle, self.category, interaction.user.id, nominee.id),
            )

        await interaction.response.send_message(
            f"Your vote for **{AWARDS[self.category]}** has been recorded "
            f"for {nominee.mention}. You can change it before voting closes.",
            ephemeral=True,
        )


class AwardsView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)
        for row, category in enumerate(AWARDS):
            self.add_item(AwardUserSelect(category, row))


class JGWBot(commands.Bot):
    async def setup_hook(self):
        # Re-registers the persistent dropdowns after a bot restart.
        self.add_view(AwardsView())
        await self.tree.sync()


intents = discord.Intents.default()
bot = JGWBot(command_prefix="!", intents=intents)


@bot.tree.command(
    name="awards_open",
    description="Open this month's JGW award voting"
)
@app_commands.default_permissions(manage_guild=True)
async def awards_open(interaction: discord.Interaction):
    if not interaction.guild:
        await interaction.response.send_message(
            "Use this command inside the JGW server.", ephemeral=True
        )
        return
    if not interaction.user.guild_permissions.manage_guild:
        await interaction.response.send_message(
            "You need Manage Server permission.", ephemeral=True
        )
        return
    if get_setting("active_cycle"):
        await interaction.response.send_message(
            "An awards vote is already open. Close it first.", ephemeral=True
        )
        return

    now = datetime.now(TZ)
    cycle = now.strftime("%Y-%m")
    set_setting("active_cycle", cycle)
    set_setting("last_cycle", cycle)

    embed = discord.Embed(
        title="🏆 JGW Monthly Awards",
        description=(
            f"**Voting for {now.strftime('%B %Y')} is now open!**\n\n"
            "Choose one server member in each category using the menus below. "
            "You can change your vote until voting closes. "
            "Bots and self-votes aren't eligible."
        ),
        color=discord.Color.blurple(),
    )

    for category, label in AWARDS.items():
        embed.add_field(
            name=label,
            value=AWARD_DESCRIPTIONS[category],
            inline=False,
        )

    await interaction.response.send_message(
        "Creating the voting panel…", ephemeral=True
    )
    message = await interaction.channel.send(embed=embed, view=AwardsView())
    set_setting("active_message_id", str(message.id))


@bot.tree.command(
    name="awards_close",
    description="Close the current JGW award voting"
)
@app_commands.default_permissions(manage_guild=True)
async def awards_close(interaction: discord.Interaction):
    if not interaction.guild:
        await interaction.response.send_message(
            "Use this command inside the JGW server.", ephemeral=True
        )
        return
    if not interaction.user.guild_permissions.manage_guild:
        await interaction.response.send_message(
            "You need Manage Server permission.", ephemeral=True
        )
        return

    cycle = get_setting("active_cycle")
    if not cycle:
        await interaction.response.send_message(
            "There isn't an open awards vote.", ephemeral=True
        )
        return

    set_setting("active_cycle", "")
    set_setting("active_message_id", "")
    set_setting("last_cycle", cycle)
    await interaction.response.send_message(
        f"Voting for **{cycle}** is closed. Run `/awards_results` to post the winners."
    )


@bot.tree.command(
    name="awards_results",
    description="Post the most recently closed JGW award results"
)
@app_commands.default_permissions(manage_guild=True)
async def awards_results(interaction: discord.Interaction):
    if not interaction.guild:
        await interaction.response.send_message(
            "Use this command inside the JGW server.", ephemeral=True
        )
        return
    if not interaction.user.guild_permissions.manage_guild:
        await interaction.response.send_message(
            "You need Manage Server permission.", ephemeral=True
        )
        return
    if get_setting("active_cycle"):
        await interaction.response.send_message(
            "Close voting before posting results.", ephemeral=True
        )
        return

    cycle = get_setting("last_cycle")
    if not cycle:
        await interaction.response.send_message(
            "No awards results are available yet.", ephemeral=True
        )
        return

    embed = discord.Embed(
        title=f"🏆 JGW Awards Results — {cycle}",
        color=discord.Color.gold(),
    )
    with db() as con:
        for category, label in AWARDS.items():
            rows = con.execute(
                "SELECT nominee_id, COUNT(*) AS total FROM votes "
                "WHERE cycle=? AND category=? "
                "GROUP BY nominee_id ORDER BY total DESC",
                (cycle, category),
            ).fetchall()

            if not rows:
                result = "No votes received."
            else:
                top_count = rows[0][1]
                winners = [
                    f"<@{user_id}>"
                    for user_id, count in rows
                    if count == top_count
                ]
                result = " 🏅 ".join(winners) + f" — **{top_count} vote(s)**"

            embed.add_field(name=label, value=result, inline=False)

    await interaction.response.send_message(embed=embed)


@bot.tree.command(
    name="awards_status",
    description="Privately check who has voted in the current awards"
)
@app_commands.default_permissions(manage_guild=True)
async def awards_status(interaction: discord.Interaction):
    if not interaction.guild:
        await interaction.response.send_message(
            "Use this command inside the JGW server.", ephemeral=True
        )
        return
    if not interaction.user.guild_permissions.manage_guild:
        await interaction.response.send_message(
            "You need Manage Server permission.", ephemeral=True
        )
        return

    cycle = get_setting("active_cycle")
    if not cycle:
        await interaction.response.send_message(
            "There isn't an open awards vote.", ephemeral=True
        )
        return

    with db() as con:
        voters = con.execute(
            "SELECT DISTINCT voter_id FROM votes WHERE cycle=?",
            (cycle,),
        ).fetchall()

    voter_ids = [row[0] for row in voters]

    if voter_ids:
        voter_mentions = "\n".join(f"<@{voter_id}>" for voter_id in voter_ids)
    else:
        voter_mentions = "No one has voted yet."

    embed = discord.Embed(
        title="🗳️ Private Voting Status",
        description=(
            f"**Awards cycle:** `{cycle}`\n"
            f"**Members who have voted:** `{len(voter_ids)}`\n\n"
            f"{voter_mentions}"
        ),
        color=discord.Color.blurple(),
    )

    await interaction.response.send_message(embed=embed, ephemeral=True)


@bot.event
async def on_ready():
    print(f"Logged in as {bot.user} (ID: {bot.user.id})")


init_db()
bot.run(TOKEN)
