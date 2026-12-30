
import os
import re
import sqlite3
import logging
import discord

from discord import app_commands
from discord.ext import commands
from google import genai

# ==========================================
# KAGURA AI BOT V3
# MULTI SERVER / OWNER APPROVAL
# AUTO REPLY CHANNEL / GEMINI
# ==========================================

DISCORD_TOKEN = os.getenv("DISCORD_TOKEN")
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
OWNER_USER_ID = os.getenv("OWNER_USER_ID")

GEMINI_MODEL = os.getenv(
    "GEMINI_MODEL",
    "gemini-3.5-flash-lite"
)

DATABASE = "kagura_ai.db"

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s"
)

if not DISCORD_TOKEN:
    raise RuntimeError("DISCORD_TOKEN が設定されていません")

if not GEMINI_API_KEY:
    raise RuntimeError("GEMINI_API_KEY が設定されていません")

if not OWNER_USER_ID or not OWNER_USER_ID.isdigit():
    raise RuntimeError("OWNER_USER_ID が正しく設定されていません")

OWNER_USER_ID = int(OWNER_USER_ID)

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

db.execute("""
CREATE TABLE IF NOT EXISTS approved_guilds (
    guild_id INTEGER PRIMARY KEY,
    guild_name TEXT NOT NULL,
    approved_at TEXT DEFAULT CURRENT_TIMESTAMP
)
""")

db.execute("""
CREATE TABLE IF NOT EXISTS guild_requests (
    guild_id INTEGER PRIMARY KEY,
    guild_name TEXT NOT NULL,
    requester_id INTEGER NOT NULL,
    requested_at TEXT DEFAULT CURRENT_TIMESTAMP
)
""")

db.commit()


def is_approved(guild_id):
    result = db.execute(
        "SELECT 1 FROM approved_guilds WHERE guild_id = ?",
        (guild_id,)
    ).fetchone()

    return result is not None


def approve_guild(guild_id, guild_name):
    db.execute("""
    INSERT INTO approved_guilds (guild_id, guild_name)
    VALUES (?, ?)
    ON CONFLICT(guild_id)
    DO UPDATE SET guild_name = excluded.guild_name
    """, (guild_id, guild_name))

    db.execute(
        "DELETE FROM guild_requests WHERE guild_id = ?",
        (guild_id,)
    )

    db.commit()


def reject_guild(guild_id):
    db.execute(
        "DELETE FROM guild_requests WHERE guild_id = ?",
        (guild_id,)
    )

    db.commit()


def revoke_guild(guild_id):
    db.execute(
        "DELETE FROM approved_guilds WHERE guild_id = ?",
        (guild_id,)
    )

    db.execute(
        "DELETE FROM guild_settings WHERE guild_id = ?",
        (guild_id,)
    )

    db.execute(
        "DELETE FROM guild_requests WHERE guild_id = ?",
        (guild_id,)
    )

    db.commit()


def get_requests():
    return db.execute("""
    SELECT guild_id, guild_name, requester_id
    FROM guild_requests
    ORDER BY requested_at
    """).fetchall()


def get_approved_guilds():
    return db.execute("""
    SELECT guild_id, guild_name
    FROM approved_guilds
    ORDER BY guild_name
    """).fetchall()


def submit_request(guild_id, guild_name, requester_id):
    db.execute("""
    INSERT INTO guild_requests
        (guild_id, guild_name, requester_id)
    VALUES (?, ?, ?)
    ON CONFLICT(guild_id)
    DO UPDATE SET
        guild_name = excluded.guild_name,
        requester_id = excluded.requester_id,
        requested_at = CURRENT_TIMESTAMP
    """, (guild_id, guild_name, requester_id))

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

bot = commands.Bot(
    command_prefix="!",
    intents=intents
)


def is_owner(interaction):
    return interaction.user.id == OWNER_USER_ID


def is_allowed_channel(guild_id, channel_id):
    allowed = get_channel(guild_id)

    return allowed is not None and allowed == channel_id


# ==========================================
# AI RESPONSE
# ==========================================

async def ask_gemini(question):
    response = await ai_client.aio.models.generate_content(
        model=GEMINI_MODEL,
        contents=question
    )

    answer = response.text

    if not answer:
        return "回答を生成できませんでした。"

    return answer


def format_answer(answer):
    if len(answer) > 1850:
        answer = answer[:1850] + "\n\n（回答を一部省略しました）"

    return f"**KAGURA AI**\n{answer}"


# ==========================================
# BOT START
# ==========================================

@bot.event
async def on_ready():
    print("================================")
    print("KAGURA AI BOT V3 ONLINE")
    print(f"BOT: {bot.user}")
    print(f"SERVER COUNT: {len(bot.guilds)}")
    print(f"APPROVED SERVERS: {len(get_approved_guilds())}")
    print(f"GEMINI MODEL: {GEMINI_MODEL}")
    print("AUTO REPLY: ENABLED")
    print("================================")

    try:
        synced = await bot.tree.sync()
        print(f"COMMANDS SYNCED: {len(synced)}")

    except Exception:
        logging.exception("Command sync failed")


# ==========================================
# SERVER APPLICATION
# ==========================================

@bot.tree.command(
    name="ai-apply",
    description="KAGURA AI BOTの利用許可を申請します"
)
@app_commands.checks.has_permissions(manage_guild=True)
async def ai_apply(interaction: discord.Interaction):

    if interaction.guild is None:
        await interaction.response.send_message(
            "サーバー内で申請してください。",
            ephemeral=True
        )
        return

    guild = interaction.guild

    if is_approved(guild.id):
        await interaction.response.send_message(
            "このサーバーはすでに利用許可されています。",
            ephemeral=True
        )
        return

    submit_request(
        guild.id,
        guild.name,
        interaction.user.id
    )

    await interaction.response.send_message(
        "利用申請を受け付けました。\n"
        "かぐら軍団長の審査・承認をお待ちください。",
        ephemeral=True
    )

    try:
        owner = await bot.fetch_user(OWNER_USER_ID)

        await owner.send(
            "**KAGURA AI BOT 利用申請**\n"
            f"サーバー名：{guild.name}\n"
            f"サーバーID：`{guild.id}`\n"
            f"申請者：{interaction.user}\n"
            f"申請者ID：`{interaction.user.id}`\n\n"
            "承認する場合は `/ai-approve` を使用してください。"
        )

    except Exception:
        logging.exception("Owner notification failed")


# ==========================================
# OWNER APPROVAL
# ==========================================

@bot.tree.command(
    name="ai-approve",
    description="サーバーの利用を許可します（軍団長専用）"
)
@app_commands.describe(
    guild_id="許可するサーバーID"
)
async def ai_approve(
    interaction: discord.Interaction,
    guild_id: str
):

    if not is_owner(interaction):
        await interaction.response.send_message(
            "この操作はかぐら軍団長専用です。",
            ephemeral=True
        )
        return

    if not guild_id.isdigit():
        await interaction.response.send_message(
            "正しいサーバーIDを入力してください。",
            ephemeral=True
        )
        return

    target_id = int(guild_id)
    guild = bot.get_guild(target_id)

    if guild is None:
        await interaction.response.send_message(
            "BOTがそのサーバーに参加していません。",
            ephemeral=True
        )
        return

    approve_guild(target_id, guild.name)

    await interaction.response.send_message(
        f"**利用許可しました！**\n"
        f"サーバー：{guild.name}\n"
        f"サーバーID：`{target_id}`",
        ephemeral=True
    )


# ==========================================
# OWNER REJECT
# ==========================================

@bot.tree.command(
    name="ai-reject",
    description="サーバーの利用申請を拒否します（軍団長専用）"
)
@app_commands.describe(
    guild_id="拒否するサーバーID"
)
async def ai_reject(
    interaction: discord.Interaction,
    guild_id: str
):

    if not is_owner(interaction):
        await interaction.response.send_message(
            "この操作はかぐら軍団長専用です。",
            ephemeral=True
        )
        return

    if not guild_id.isdigit():
        await interaction.response.send_message(
            "正しいサーバーIDを入力してください。",
            ephemeral=True
        )
        return

    target_id = int(guild_id)
    reject_guild(target_id)

    await interaction.response.send_message(
        f"サーバーID `{target_id}` の申請を拒否しました。",
        ephemeral=True
    )


# ==========================================
# OWNER REVOKE
# ==========================================

@bot.tree.command(
    name="ai-revoke",
    description="サーバーの利用許可を取り消します（軍団長専用）"
)
@app_commands.describe(
    guild_id="利用停止するサーバーID"
)
async def ai_revoke(
    interaction: discord.Interaction,
    guild_id: str
):

    if not is_owner(interaction):
        await interaction.response.send_message(
            "この操作はかぐら軍団長専用です。",
            ephemeral=True
        )
        return

    if not guild_id.isdigit():
        await interaction.response.send_message(
            "正しいサーバーIDを入力してください。",
            ephemeral=True
        )
        return

    target_id = int(guild_id)
    revoke_guild(target_id)

    await interaction.response.send_message(
        f"サーバーID `{target_id}` の利用許可を取り消しました。",
        ephemeral=True
    )


# ==========================================
# OWNER APPROVED LIST
# ==========================================

@bot.tree.command(
    name="ai-approved-list",
    description="利用許可済みサーバーを確認します（軍団長専用）"
)
async def ai_approved_list(interaction: discord.Interaction):

    if not is_owner(interaction):
        await interaction.response.send_message(
            "この操作はかぐら軍団長専用です。",
            ephemeral=True
        )
        return

    servers = get_approved_guilds()

    if not servers:
        message = "現在、利用許可済みサーバーはありません。"

    else:
        lines = [
            f"・{name} (`{guild_id}`)"
            for guild_id, name in servers
        ]

        message = "**利用許可済みサーバー一覧**\n"
        message += "\n".join(lines)

    await interaction.response.send_message(
        message[:1900],
        ephemeral=True
    )


# ==========================================
# OWNER REQUEST LIST
# ==========================================

@bot.tree.command(
    name="ai-request-list",
    description="利用申請一覧を確認します（軍団長専用）"
)
async def ai_request_list(interaction: discord.Interaction):

    if not is_owner(interaction):
        await interaction.response.send_message(
            "この操作はかぐら軍団長専用です。",
            ephemeral=True
        )
        return

    requests = get_requests()

    if not requests:
        message = "現在、利用申請はありません。"

    else:
        lines = [
            f"・{name} / ID: `{guild_id}` / "
            f"申請者: `{user_id}`"
            for guild_id, name, user_id in requests
        ]

        message = "**利用申請一覧**\n"
        message += "\n".join(lines)

    await interaction.response.send_message(
        message[:1900],
        ephemeral=True
    )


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

    guild_id = interaction.guild.id

    if not is_approved(guild_id):
        await interaction.response.send_message(
            "このサーバーはKAGURA AI BOTの利用許可を受けていません。",
            ephemeral=True
        )
        return

    if not is_allowed_channel(guild_id, interaction.channel_id):
        await interaction.response.send_message(
            "このチャンネルではAIを利用できません。",
            ephemeral=True
        )
        return

    await interaction.response.defer(thinking=True)

    try:
        answer = await ask_gemini(question)

        await interaction.followup.send(
            format_answer(answer),
            allowed_mentions=discord.AllowedMentions.none()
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
        await interaction.response.send_message(
            "サーバー内で使用してください。",
            ephemeral=True
        )
        return

    if not is_approved(interaction.guild.id):
        await interaction.response.send_message(
            "このサーバーは利用許可されていません。",
            ephemeral=True
        )
        return

    set_channel(interaction.guild.id, channel.id)

    await interaction.response.send_message(
        f"AI利用チャンネルを {channel.mention} に設定しました。\n"
        "このチャンネルではメンションなしでもAIが自動返信します。",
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
        await interaction.response.send_message(
            "サーバー内で使用してください。",
            ephemeral=True
        )
        return

    if not is_approved(interaction.guild.id):
        await interaction.response.send_message(
            "このサーバーは利用許可されていません。",
            ephemeral=True
        )
        return

    channel_id = get_channel(interaction.guild.id)

    if channel_id is None:
        message = "AI利用チャンネルは未設定です。"

    else:
        channel = interaction.guild.get_channel(channel_id)

        message = (
            f"現在のAI利用チャンネル：{channel.mention}"
            if channel else
            "設定チャンネルが見つかりません。再設定してください。"
        )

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
        await interaction.response.send_message(
            "サーバー内で使用してください。",
            ephemeral=True
        )
        return

    if not is_approved(interaction.guild.id):
        await interaction.response.send_message(
            "このサーバーは利用許可されていません。",
            ephemeral=True
        )
        return

    clear_channel(interaction.guild.id)

    await interaction.response.send_message(
        "AI利用チャンネルの設定を解除しました。",
        ephemeral=True
    )


# ==========================================
# AUTO REPLY / MENTION AI
# ==========================================

@bot.event
async def on_message(message):

    # BOT・Webhook・DMには反応しない
    if message.author.bot:
        return

    if message.guild is None:
        return

    if bot.user is None:
        return

    guild_id = message.guild.id

    # 利用許可サーバー以外は無視
    if not is_approved(guild_id):
        return

    # 設定されたAI専用チャンネル以外は無視
    if not is_allowed_channel(guild_id, message.channel.id):
        return

    # BOTへのメンションを取り除く
    question = re.sub(
        rf"<@!?{bot.user.id}>",
        "",
        message.content
    ).strip()

    # メンションだけで質問がない場合
    if not question:
        if bot.user in message.mentions:
            await message.reply(
                "質問内容を入力してください！",
                mention_author=False
            )
        return

    # メンションなしでも通常メッセージを質問として処理
    try:
        async with message.channel.typing():
            answer = await ask_gemini(question)

        await message.reply(
            format_answer(answer),
            mention_author=False,
            allowed_mentions=discord.AllowedMentions.none()
        )

    except Exception:
        logging.exception("Auto reply / Mention AI error")

        await message.reply(
            "AIの回答中にエラーが発生しました。",
            mention_author=False
        )


# ==========================================
# PERMISSION ERROR
# ==========================================

@bot.tree.error
async def on_app_command_error(interaction, error):

    if isinstance(error, app_commands.MissingPermissions):
        message = "この操作にはサーバー管理権限が必要です。"

    else:
        logging.error(
            "Command error",
            exc_info=(type(error), error, error.__traceback__)
        )

        message = "コマンドの実行中にエラーが発生しました。"

    try:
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

    except Exception:
        logging.exception("Could not send command error")


# ==========================================
# RUN
# ==========================================

bot.run(DISCORD_TOKEN)
