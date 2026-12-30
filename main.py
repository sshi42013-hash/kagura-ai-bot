
import os
import sqlite3
import logging
import discord

from discord import app_commands
from discord.ext import commands
from google import genai

# ==========================================
# KAGURA AI BOT
# MULTI SERVER EDITION V1
# ==========================================

DISCORD_TOKEN = os.getenv("DISCORD_TOKEN")
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
GEMINI_MODEL = os.getenv(
    "GEMINI_MODEL",
    "gemini-2.5-flash"
)

DATABASE = "kagura_ai.db"

logging.basicConfig(level=logging.INFO)

if not DISCORD_TOKEN:
    raise RuntimeError("DISCORD_TOKEN が設定されていません")

if not GEMINI_API_KEY:
    raise RuntimeError("GEMINI_API_KEY が設定されていません")

ai_client = genai.Client(api_key=GEMINI_API_KEY)

# ==========================================
# DATABASE
# ==========================================

db = sqlite3.connect(DATABASE)
db.execute("""
CREATE TABLE IF NOT EXISTS guild_settings (
    guild_id INTEGER PRIMARY KEY,
    channel_id INTEGER NOT NULL
)
""")
db.commit()


def get_channel(guild_id):
    result = db.execute(
        "SELECT channel_id FROM guild_settings WHERE guild_id = ?",
        (guild_id,)
    ).fetchone()

    return result[0] if result else None


def set_channel(guild_id, channel_id):
    db.execute("""
    INSERT INTO guild_settings (guild_id, channel_id)
    VALUES (?, ?)
    ON CONFLICT(guild_id)
    DO UPDATE SET channel_id = excluded.channel_id
    """, (guild_id, channel_id))
    db.commit()


def clear_channel(guild_id):
    db.execute(
        "DELETE FROM guild_settings WHERE guild_id = ?",
        (guild_id,)
    )
    db.commit()


# ==========================================
# DISCORD
# ==========================================

intents = discord.Intents.default()
intents.message_content = True
intents.guild_messages = True

bot = commands.Bot(
    command_prefix="!",
    intents=intents
)


# ==========================================
# AI RESPONSE
# ==========================================

async def ask_gemini(question):

    response = await ai_client.aio.models.generate_content(
        model=GEMINI_MODEL,
        contents=question
    )

    return response.text or "回答を生成できませんでした。"


# ==========================================
# CHANNEL CHECK
# ==========================================

def is_allowed_channel(guild_id, channel_id):
    allowed = get_channel(guild_id)
    return allowed is not None and allowed == channel_id


# ==========================================
# BOT START
# ==========================================

@bot.event
async def on_ready():
    print("================================")
    print("KAGURA AI BOT ONLINE")
    print(f"BOT: {bot.user}")
    print(f"SERVER COUNT: {len(bot.guilds)}")
    print("================================")

    try:
        synced = await bot.tree.sync()
        print(f"COMMANDS SYNCED: {len(synced)}")
    except Exception:
        logging.exception("Command sync failed")


# ==========================================
# AI COMMAND
# ==========================================

@bot.tree.command(
    name="ai",
    description="Gemini AIに質問します"
)
@app_commands.describe(
    question="AIへの質問内容"
)
async def ai_command(
    interaction: discord.Interaction,
    question: str
):

    if interaction.guild is None:
        await interaction.response.send_message(
            "サーバー内で使用してください。",
            ephemeral=True
        )
        return

    if not is_allowed_channel(
        interaction.guild.id,
        interaction.channel_id
    ):
        await interaction.response.send_message(
            "このチャンネルではAIを利用できません。",
            ephemeral=True
        )
        return

    await interaction.response.defer(thinking=True)

    try:
        answer = await ask_gemini(question)

        if len(answer) > 1900:
            answer = answer[:1900] + "\n\n（回答を一部省略しました）"

        await interaction.followup.send(
            f"**KAGURA AI**\n{answer}"
        )

    except Exception:
        logging.exception("Gemini error")
        await interaction.followup.send(
            "AIの回答中にエラーが発生しました。"
        )


# ==========================================
# CHANNEL SET
# ==========================================

@bot.tree.command(
    name="ai-channel-set",
    description="AIを使用できるチャンネルを指定します"
)
@app_commands.checks.has_permissions(manage_guild=True)
@app_commands.describe(
    channel="AIを使用するチャンネル"
)
async def channel_set(
    interaction: discord.Interaction,
    channel: discord.TextChannel
):

    if interaction.guild is None:
        return

    set_channel(
        interaction.guild.id,
        channel.id
    )

    await interaction.response.send_message(
        f"AI利用チャンネルを {channel.mention} に設定しました。",
        ephemeral=True
    )


# ==========================================
# CHANNEL CHECK
# ==========================================

@bot.tree.command(
    name="ai-channel-check",
    description="AI利用チャンネルを確認します"
)
@app_commands.checks.has_permissions(manage_guild=True)
async def channel_check(interaction: discord.Interaction):

    if interaction.guild is None:
        return

    channel_id = get_channel(interaction.guild.id)

    if channel_id is None:
        message = "AI利用チャンネルは未設定です。"
    else:
        channel = interaction.guild.get_channel(channel_id)

        if channel:
            message = f"現在のAI利用チャンネル：{channel.mention}"
        else:
            message = "設定チャンネルが見つかりません。再設定してください。"

    await interaction.response.send_message(
        message,
        ephemeral=True
    )


# ==========================================
# CHANNEL CLEAR
# ==========================================

@bot.tree.command(
    name="ai-channel-clear",
    description="AI利用チャンネルの設定を解除します"
)
@app_commands.checks.has_permissions(manage_guild=True)
async def channel_clear(interaction: discord.Interaction):

    if interaction.guild is None:
        return

    clear_channel(interaction.guild.id)

    await interaction.response.send_message(
        "AI利用チャンネルの設定を解除しました。AIは反応しなくなります。",
        ephemeral=True
    )


# ==========================================
# MENTION AI
# ==========================================

@bot.event
async def on_message(message):

    if message.author.bot:
        return

    if message.guild is None:
        return

    if bot.user is None:
        return

    if bot.user not in message.mentions:
        return

    if not is_allowed_channel(
        message.guild.id,
        message.channel.id
    ):
        return

    question = message.content.replace(
        f"<@{bot.user.id}>", ""
    ).replace(
        f"<@!{bot.user.id}>", ""
    ).strip()

    if not question:
        await message.reply(
            "質問内容を入力してください！"
        )
        return

    try:
        async with message.channel.typing():
            answer = await ask_gemini(question)

        if len(answer) > 1900:
            answer = answer[:1900] + "\n\n（回答を一部省略しました）"

        await message.reply(
            f"**KAGURA AI**\n{answer}",
            mention_author=False
        )

    except Exception:
        logging.exception("Mention AI error")
        await message.reply(
            "AIの回答中にエラーが発生しました。"
        )


# ==========================================
# PERMISSION ERROR
# ==========================================

@bot.tree.error
async def on_app_command_error(
    interaction,
    error
):

    if isinstance(
        error,
        app_commands.MissingPermissions
    ):
        message = "この操作にはサーバー管理権限が必要です。"

    else:
        logging.exception(
            "Command error",
            exc_info=error
        )
        message = "コマンドの実行中にエラーが発生しました。"

    if interaction.response.is_done():
        await interaction.followup.send(
            message,
            ephemeral=True
        )
    else:
        await interaction.response.send_message(
            message,
            ephemeral=True
        )


# ==========================================
# RUN
# ==========================================

bot.run(DISCORD_TOKEN)
