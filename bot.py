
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

# Short nickname titles
AWARD_NICKNAMES = {
    "yapper": "🗣️ Yapper",
    "astrologer": "🔮 Astro",
    "chaos": "🌀 Chaos",
    "comedian": "😂 Comic",
    "beyond": "🌌 Beyond",
}

if not TOKEN:
    raise RuntimeError("DISCORD_TOKEN is missing. Add it to your .env file.")


# ---------------- DATABASE ----------------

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

        # Stores original nicknames for restoration
        con.execute("""
            CREATE TABLE IF NOT EXISTS nickname_titles (
                guild_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                original_nick TEXT,
                applied_nick TEXT NOT NULL,
                cycle TEXT NOT NULL,
                PRIMARY KEY (guild_id, user_id)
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


def get_winners(cycle):
    winners = {}

    with db() as con:
        for category in AWARDS:
            rows = con.execute(
                "SELECT nominee_id, COUNT(*) AS total FROM votes "
                "WHERE cycle=? AND category=? "
                "GROUP BY nominee_id ORDER BY total DESC",
                (cycle, category),
            ).fetchall()

            if not rows:
                continue

            highest = rows[0][1]

            # Supports tied winners
            for user_id, count in rows:
                if count == highest:
                    winners.setdefault(user_id, []).append(category)

    return winners


# ---------------- NICKNAME MANAGEMENT ----------------

async def restore_titles(guild):
    """
    Restore original nicknames from the previous awards cycle.

    If someone has manually changed their nickname since the bot
    applied a title, the bot leaves that nickname untouched.
    """

    with db() as con:
        rows = con.execute(
            "SELECT user_id, original_nick, applied_nick "
            "FROM nickname_titles WHERE guild_id=?",
            (guild.id,),
        ).fetchall()

    restored = 0
    blocked = set()

    for user_id, original_nick, applied_nick in rows:

        try:
            member = await guild.fetch_member(user_id)

        except discord.NotFound:
            with db() as con:
                con.execute(
                    "DELETE FROM nickname_titles "
                    "WHERE guild_id=? AND user_id=?",
                    (guild.id, user_id),
                )
            continue

        except discord.HTTPException:
            blocked.add(user_id)
            continue

        # Don't overwrite a nickname changed manually
        if member.nick != applied_nick:
            with db() as con:
                con.execute(
                    "DELETE FROM nickname_titles "
                    "WHERE guild_id=? AND user_id=?",
                    (guild.id, user_id),
                )
            continue

        try:
            await member.edit(
                nick=original_nick,
                reason="JGW Awards: restoring previous nickname",
            )

            with db() as con:
                con.execute(
                    "DELETE FROM nickname_titles "
                    "WHERE guild_id=? AND user_id=?",
                    (guild.id, user_id),
                )

            restored += 1

        except discord.Forbidden:
            blocked.add(user_id)

        except discord.HTTPException:
            blocked.add(user_id)

    return restored, blocked


def bot_can_manage_nicknames(guild):
    if bot.user is None:
        return False

    bot_member = guild.get_member(bot.user.id)

    return (
        bot_member is not None
        and bot_member.guild_permissions.manage_nicknames
    )


# ---------------- VOTING SYSTEM ----------------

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

        if (
            not cycle
            or not interaction.message
            or str(interaction.message.id) != active_message_id
        ):
            await interaction.response.send_message(
                "This voting panel is closed.",
                ephemeral=True,
            )
            return

        nominee = self.values[0]

        if nominee.bot:
            await interaction.response.send_message(
                "Bots aren't eligible for awards.",
                ephemeral=True,
            )
            return

        if nominee.id == interaction.user.id:
            await interaction.response.send_message(
                "You can't vote for yourself.",
                ephemeral=True,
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
        self.add_view(AwardsView())
        await self.tree.sync()


intents = discord.Intents.default()

bot = JGWBot(
    command_prefix="!",
    intents=intents,
)


# ---------------- OPEN AWARDS ----------------

@bot.tree.command(
    name="awards_open",
    description="Open this month's JGW award voting"
)
@app_commands.default_permissions(manage_guild=True)
async def awards_open(interaction: discord.Interaction):

    if not interaction.guild:
        await interaction.response.send_message(
            "Use this command inside the JGW server.",
            ephemeral=True,
        )
        return

    if not interaction.user.guild_permissions.manage_guild:
        await interaction.response.send_message(
            "You need Manage Server permission.",
            ephemeral=True,
        )
        return

    if get_setting("active_cycle"):
        await interaction.response.send_message(
            "An awards vote is already open. Close it first.",
            ephemeral=True,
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
        "Creating the voting panel…",
        ephemeral=True,
    )

    message = await interaction.channel.send(
        embed=embed,
        view=AwardsView(),
    )

    set_setting("active_message_id", str(message.id))


# ---------------- CLOSE AWARDS ----------------

@bot.tree.command(
    name="awards_close",
    description="Close the current JGW award voting"
)
@app_commands.default_permissions(manage_guild=True)
async def awards_close(interaction: discord.Interaction):

    if not interaction.guild:
        await interaction.response.send_message(
            "Use this command inside the JGW server.",
            ephemeral=True,
        )
        return

    if not interaction.user.guild_permissions.manage_guild:
        await interaction.response.send_message(
            "You need Manage Server permission.",
            ephemeral=True,
        )
        return

    cycle = get_setting("active_cycle")

    if not cycle:
        await interaction.response.send_message(
            "There isn't an open awards vote.",
            ephemeral=True,
        )
        return

    set_setting("active_cycle", "")
    set_setting("active_message_id", "")
    set_setting("last_cycle", cycle)

    await interaction.response.send_message(
        f"Voting for **{cycle}** is closed. "
        "Run `/awards_results` to post the winners."
    )


# ---------------- AWARDS RESULTS ----------------

@bot.tree.command(
    name="awards_results",
    description="Post the most recently closed JGW award results"
)
@app_commands.default_permissions(manage_guild=True)
async def awards_results(interaction: discord.Interaction):

    if not interaction.guild:
        await interaction.response.send_message(
            "Use this command inside the JGW server.",
            ephemeral=True,
        )
        return

    if not interaction.user.guild_permissions.manage_guild:
        await interaction.response.send_message(
            "You need Manage Server permission.",
            ephemeral=True,
        )
        return

    if get_setting("active_cycle"):
        await interaction.response.send_message(
            "Close voting before posting results.",
            ephemeral=True,
        )
        return

    cycle = get_setting("last_cycle")

    if not cycle:
        await interaction.response.send_message(
            "No awards results are available yet.",
            ephemeral=True,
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

                result = (
                    " 🏅 ".join(winners)
                    + f" — **{top_count} vote(s)**"
                )

            embed.add_field(
                name=label,
                value=result,
                inline=False,
            )

    await interaction.response.send_message(embed=embed)


# ---------------- AUTOMATIC WINNER TITLES ----------------

@bot.tree.command(
    name="awards_apply_titles",
    description="Apply award titles to this month's winners"
)
@app_commands.default_permissions(manage_guild=True)
async def awards_apply_titles(interaction: discord.Interaction):

    if not interaction.guild:
        await interaction.response.send_message(
            "Use this command inside JGW.",
            ephemeral=True,
        )
        return

    if not interaction.user.guild_permissions.manage_guild:
        await interaction.response.send_message(
            "You need Manage Server permission.",
            ephemeral=True,
        )
        return

    if get_setting("active_cycle"):
        await interaction.response.send_message(
            "Close voting before applying award titles.",
            ephemeral=True,
        )
        return

    cycle = get_setting("last_cycle")

    if not cycle:
        await interaction.response.send_message(
            "No closed awards cycle found.",
            ephemeral=True,
        )
        return

    guild = interaction.guild

    if not bot_can_manage_nicknames(guild):
        await interaction.response.send_message(
            "I need the Manage Nicknames permission.",
            ephemeral=True,
        )
        return

    await interaction.response.defer(ephemeral=True)

    winners = get_winners(cycle)

    if not winners:
        await interaction.followup.send(
            "No winners found in the voting database."
        )
        return

    # Restore previous cycle's titles before applying new ones
    restored, blocked = await restore_titles(guild)

    applied = []
    failed = []

    for user_id, categories in winners.items():

        if user_id in blocked:
            failed.append(
                f"<@{user_id}> — previous nickname couldn't be restored."
            )
            continue

        try:
            member = await guild.fetch_member(user_id)

        except discord.NotFound:
            failed.append(f"<@{user_id}> — member not found.")
            continue

        except discord.HTTPException:
            failed.append(f"<@{user_id}> — couldn't fetch member.")
            continue

        # One award or multiple awards
        if len(categories) == 1:
            title = AWARD_NICKNAMES[categories[0]]
        else:
            title = "🏆 Multi-award"

        prefix = f"{title} · "
        original_display_name = member.display_name

        # Discord nickname limit is 32 characters
        nickname = (
            prefix
            + original_display_name[:max(0, 32 - len(prefix))]
        )

        original_nick = member.nick

        try:
            await member.edit(
                nick=nickname,
                reason=f"JGW {cycle} Awards winner",
            )

            with db() as con:
                con.execute(
                    """
                    INSERT INTO nickname_titles
                    (guild_id, user_id, original_nick, applied_nick, cycle)
                    VALUES (?, ?, ?, ?, ?)
                    ON CONFLICT(guild_id, user_id)
                    DO UPDATE SET
                        original_nick=excluded.original_nick,
                        applied_nick=excluded.applied_nick,
                        cycle=excluded.cycle
                    """,
                    (
                        guild.id,
                        user_id,
                        original_nick,
                        nickname,
                        cycle,
                    ),
                )

            applied.append(nickname)

        except discord.Forbidden:
            failed.append(
                f"<@{user_id}> — check my role hierarchy."
            )

        except discord.HTTPException:
            failed.append(
                f"<@{user_id}> — Discord API error."
            )

    message = (
        f"🏆 **JGW {cycle} Award Titles**\n\n"
        f"Successfully applied: **{len(applied)}**\n"
        f"Previous titles restored: **{restored}**\n"
    )

    if applied:
        message += "\n" + "\n".join(
            f"• {name}" for name in applied
        )

    if failed:
        message += "\n\n**Could not update:**\n"
        message += "\n".join(failed)

    await interaction.followup.send(message)


# ---------------- MANUAL RESTORE ----------------

@bot.tree.command(
    name="awards_restore_titles",
    description="Restore original nicknames of award winners"
)
@app_commands.default_permissions(manage_guild=True)
async def awards_restore_titles(interaction: discord.Interaction):

    if not interaction.guild:
        await interaction.response.send_message(
            "Use this inside JGW.",
            ephemeral=True,
        )
        return

    if not interaction.user.guild_permissions.manage_guild:
        await interaction.response.send_message(
            "You need Manage Server permission.",
            ephemeral=True,
        )
        return

    if not bot_can_manage_nicknames(interaction.guild):
        await interaction.response.send_message(
            "I need Manage Nicknames permission.",
            ephemeral=True,
        )
        return

    await interaction.response.defer(ephemeral=True)

    restored, blocked = await restore_titles(interaction.guild)

    await interaction.followup.send(
        f"**Nickname restoration complete.**\n"
        f"Restored: **{restored}**\n"
        f"Could not restore: **{len(blocked)}**"
    )


# ---------------- DEBUG VOTING ----------------

@bot.tree.command(
    name="awards_debug",
    description="Private test view of who voted for whom this month"
)
@app_commands.default_permissions(manage_guild=True)
async def awards_debug(interaction: discord.Interaction):

    if not interaction.guild:
        await interaction.response.send_message(
            "Use this command inside JGW.",
            ephemeral=True,
        )
        return

    if not interaction.user.guild_permissions.manage_guild:
        await interaction.response.send_message(
            "You need Manage Server permission.",
            ephemeral=True,
        )
        return

    cycle = get_setting("active_cycle")

    if not cycle:
        await interaction.response.send_message(
            "There isn't an open awards vote.",
            ephemeral=True,
        )
        return

    with db() as con:
        rows = con.execute(
            "SELECT category, voter_id, nominee_id FROM votes "
            "WHERE cycle=? ORDER BY category, voter_id",
            (cycle,),
        ).fetchall()

    if not rows:
        await interaction.response.send_message(
            "No votes have been recorded yet.",
            ephemeral=True,
        )
        return

    text = f"🔍 **Private test — {cycle}**\n\n"

    for category, voter_id, nominee_id in rows:
        text += (
            f"**{AWARDS[category]}**\n"
            f"<@{voter_id}> voted for <@{nominee_id}>\n\n"
        )

    await interaction.response.send_message(
        text,
        ephemeral=True,
    )


# ---------------- BOT EVENTS ----------------

@bot.event
async def on_ready():
    print(f"Logged in as {bot.user} (ID: {bot.user.id})")


init_db()
bot.run(TOKEN)
