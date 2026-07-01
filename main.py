import logging
import os
import json
import re
from datetime import datetime, timedelta, timezone
from typing import Any

import discord
from discord.ext import commands
from dotenv import load_dotenv


load_dotenv()

token = (
    os.getenv("DISCORD_TOKEN")
    or os.getenv("TOKEN")
    or os.getenv("BOT_TOKEN")
)

if not token:
    raise RuntimeError(
        "Aucun token Discord trouvé. Ajoute DISCORD_TOKEN, TOKEN ou BOT_TOKEN dans le fichier .env."
    )


def setup_logger() -> logging.Logger:
    logger = logging.getLogger("server_logs")
    logger.setLevel(logging.INFO)

    if logger.handlers:
        return logger

    formatter = logging.Formatter(
        "%(asctime)s | %(levelname)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    file_handler = logging.FileHandler("server_logs.log", encoding="utf-8")
    file_handler.setFormatter(formatter)

    stream_handler = logging.StreamHandler()
    stream_handler.setFormatter(formatter)

    logger.addHandler(file_handler)
    logger.addHandler(stream_handler)
    logger.propagate = False
    return logger


server_logger = setup_logger()
discord_handler = logging.FileHandler(filename="discord.log", encoding="utf-8", mode="w")
LOG_CATEGORY_NAME = "Logs"
MESSAGE_LOG_CHANNEL_NAME = "message-logs"
VOICE_LOG_CHANNEL_NAME = "voice-logs"
WELCOME_CHANNEL_NAME = "welcome"
WARNINGS_FILE = "warnings.json"
AUTOROLES_FILE = "autoroles.json"
BOT_BUILD = "2026-03-18 autorole-v2"

intents = discord.Intents.default()
intents.message_content = True
intents.members = True
intents.voice_states = True
intents.guilds = True
intents.messages = True

bot = commands.Bot(command_prefix="!", intents=intents, help_command=None)
snipe_cache: dict[int, dict[str, Any]] = {}


def load_warnings() -> dict[str, dict[str, list[dict[str, str]]]]:
    if not os.path.exists(WARNINGS_FILE):
        return {}

    try:
        with open(WARNINGS_FILE, "r", encoding="utf-8") as warnings_file:
            return json.load(warnings_file)
    except (json.JSONDecodeError, OSError):
        return {}


def save_warnings() -> None:
    with open(WARNINGS_FILE, "w", encoding="utf-8") as warnings_file:
        json.dump(warnings_data, warnings_file, ensure_ascii=True, indent=2)


warnings_data: dict[str, dict[str, list[dict[str, str]]]] = load_warnings()


def load_autorole_panels() -> list[dict[str, Any]]:
    if not os.path.exists(AUTOROLES_FILE):
        return []

    try:
        with open(AUTOROLES_FILE, "r", encoding="utf-8") as autoroles_file:
            return json.load(autoroles_file)
    except (json.JSONDecodeError, OSError):
        return []


def save_autorole_panels() -> None:
    with open(AUTOROLES_FILE, "w", encoding="utf-8") as autoroles_file:
        json.dump(autorole_panels, autoroles_file, ensure_ascii=True, indent=2)


autorole_panels: list[dict[str, Any]] = load_autorole_panels()
persistent_views_loaded = False


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


EMBED_COLORS = {
    "info": discord.Color.blurple(),
    "success": discord.Color.green(),
    "warning": discord.Color.gold(),
    "error": discord.Color.red(),
    "neutral": discord.Color.dark_embed(),
}

EMBED_TITLES = {
    "info": "Information",
    "success": "Action terminée",
    "warning": "Attention",
    "error": "Erreur",
    "neutral": "Détails",
}


def format_datetime(dt: datetime | None) -> str:
    if dt is None:
        return "aucune suppression planifiée"
    return dt.astimezone().strftime("%Y-%m-%d %H:%M:%S %Z")


def clean_content(content: str) -> str:
    cleaned = content.strip()
    return cleaned if cleaned else "<message sans texte>"


def truncate_text(content: str, limit: int = 1000) -> str:
    content = clean_content(content)
    if len(content) <= limit:
        return content
    return content[: limit - 3] + "..."


def build_command_embed(
    title: str,
    description: str | None = None,
    *,
    tone: str = "info",
    user: discord.abc.User | None = None,
    thumbnail_url: str | None = None,
) -> discord.Embed:
    embed = discord.Embed(
        title=title,
        description=description,
        color=EMBED_COLORS.get(tone, discord.Color.blurple()),
        timestamp=utc_now(),
    )

    if thumbnail_url:
        embed.set_thumbnail(url=thumbnail_url)

    if user is not None:
        embed.set_footer(text=f"Demande par {user.display_name}", icon_url=user.display_avatar.url)
    else:
        embed.set_footer(text=f"Be Mogged • {BOT_BUILD}")

    return embed


def parse_duration(duration: str) -> timedelta | None:
    match = re.fullmatch(r"(\d+)(s|m|h|d)", duration.lower())
    if not match:
        return None

    value = int(match.group(1))
    unit = match.group(2)
    multipliers = {"s": 1, "m": 60, "h": 3600, "d": 86400}
    return timedelta(seconds=value * multipliers[unit])


def format_reason(reason: str | None, moderator: discord.abc.User) -> str:
    clean_reason = reason.strip() if reason else "Aucune raison fournie"
    return f"{clean_reason} | Modérateur : {moderator}"


def format_user_reference(user: discord.abc.User) -> str:
    return f"{user.mention}\nID : `{user.id}`"


def can_manage_target(ctx, member: discord.Member) -> tuple[bool, str | None]:
    bot_member = ctx.guild.me or ctx.guild.get_member(bot.user.id)
    if bot_member is None:
        return False, "Le bot n'est pas encore prêt sur ce serveur. Réessaie dans quelques secondes."

    if member == ctx.author:
        return False, "Tu ne peux pas te cibler toi-même."

    if member == bot_member:
        return False, "Tu ne peux pas utiliser cette commande sur le bot."

    if member == ctx.guild.owner:
        return False, "Tu ne peux pas modérer le propriétaire du serveur."

    if ctx.author != ctx.guild.owner and member.top_role >= ctx.author.top_role:
        return False, "Ce membre a un rôle égal ou supérieur au tien."

    if member.top_role >= bot_member.top_role:
        return False, "Le bot ne peut pas agir sur ce membre à cause de la hiérarchie des rôles."

    return True, None


def get_guild_warnings(guild_id: int) -> dict[str, list[dict[str, str]]]:
    return warnings_data.setdefault(str(guild_id), {})


def add_warning(guild_id: int, member: discord.Member, moderator: discord.abc.User, reason: str) -> int:
    guild_warnings = get_guild_warnings(guild_id)
    member_warnings = guild_warnings.setdefault(str(member.id), [])
    member_warnings.append(
        {
            "reason": clean_content(reason),
            "moderator": str(moderator),
            "timestamp": utc_now().isoformat(),
        }
    )
    save_warnings()
    return len(member_warnings)


def parse_target_channel_and_reason(
    ctx,
    raw_input: str | None,
) -> tuple[discord.abc.GuildChannel, str | None]:
    target_channel = ctx.message.channel_mentions[0] if ctx.message.channel_mentions else ctx.channel
    reason = raw_input.strip() if raw_input else None

    if ctx.message.channel_mentions and reason:
        channel_mention = f"<#{target_channel.id}>"
        reason = reason.replace(channel_mention, "", 1).strip() or None

    return target_channel, reason


def apply_lock_overwrite(channel: discord.abc.GuildChannel, locked: bool) -> discord.PermissionOverwrite:
    overwrite = channel.overwrites_for(channel.guild.default_role)
    permission_value = False if locked else None

    if isinstance(channel, discord.CategoryChannel):
        overwrite.send_messages = permission_value
        overwrite.connect = permission_value
        return overwrite

    if isinstance(channel, (discord.VoiceChannel, discord.StageChannel)):
        overwrite.connect = permission_value
        return overwrite

    overwrite.send_messages = permission_value
    return overwrite


def extract_autorole_names(raw_input: str, mentioned_roles: list[discord.Role]) -> list[str]:
    roles_part = raw_input.split("|", 1)[0].strip()
    for role in mentioned_roles:
        roles_part = roles_part.replace(role.mention, " ")

    roles_part = re.sub(r"\s+", " ", roles_part).strip()
    if not roles_part:
        return []

    if "," in roles_part:
        candidates = [part.strip() for part in roles_part.split(",")]
    elif "@" in roles_part:
        candidates = [part.strip() for part in re.split(r"\s+(?=@)", roles_part) if part.strip()]
    else:
        candidates = [roles_part]

    parsed_names = []
    for candidate in candidates:
        cleaned_name = candidate.lstrip("@").strip()
        if cleaned_name:
            parsed_names.append(cleaned_name[:100])

    return parsed_names


async def resolve_autorole_roles(ctx, raw_input: str) -> tuple[list[discord.Role], list[discord.Role]]:
    resolved_roles = []
    created_roles = []
    seen_roles = set()

    for role in ctx.message.role_mentions:
        if role.id in seen_roles or role == ctx.guild.default_role:
            continue
        resolved_roles.append(role)
        seen_roles.add(role.id)

    typed_role_names = extract_autorole_names(raw_input, ctx.message.role_mentions)
    for role_name in typed_role_names:
        existing_role = discord.utils.find(lambda guild_role: guild_role.name.lower() == role_name.lower(), ctx.guild.roles)
        role = existing_role
        if role is None:
            role = await ctx.guild.create_role(
                name=role_name,
                mentionable=False,
                reason=format_reason(f"Création auto du rôle {role_name}", ctx.author),
            )
            created_roles.append(role)

        if role.id in seen_roles or role == ctx.guild.default_role:
            continue

        resolved_roles.append(role)
        seen_roles.add(role.id)

    return resolved_roles, created_roles


def resolve_member_by_query(guild: discord.Guild, query: str) -> discord.Member | None:
    cleaned_query = query.strip()
    if not cleaned_query:
        return None

    mention_match = re.fullmatch(r"<@!?(\d+)>", cleaned_query)
    if mention_match:
        return guild.get_member(int(mention_match.group(1)))

    if cleaned_query.isdigit():
        return guild.get_member(int(cleaned_query))

    lowered_query = cleaned_query.lower()

    exact_match = discord.utils.find(
        lambda member: (
            member.display_name.lower() == lowered_query
            or member.name.lower() == lowered_query
            or str(member).lower() == lowered_query
            or (member.global_name is not None and member.global_name.lower() == lowered_query)
        ),
        guild.members,
    )
    if exact_match is not None:
        return exact_match

    partial_matches = [
        member
        for member in guild.members
        if lowered_query in member.display_name.lower()
        or lowered_query in member.name.lower()
        or (member.global_name is not None and lowered_query in member.global_name.lower())
    ]

    if len(partial_matches) == 1:
        return partial_matches[0]

    return None


def can_assign_role_to_member(
    ctx,
    member: discord.Member,
    role: discord.Role,
) -> tuple[bool, str | None]:
    bot_member = ctx.guild.me or ctx.guild.get_member(bot.user.id)
    if bot_member is None:
        return False, "Le bot n'est pas encore prêt sur ce serveur. Réessaie dans quelques secondes."

    if member == bot_member:
        return False, "Tu ne peux pas attribuer un rôle au bot avec cette commande."

    if role == ctx.guild.default_role:
        return False, "Le rôle @everyone ne peut pas être utilisé ici."

    if role.managed:
        return False, f"Le rôle `{role.name}` est géré par une intégration et ne peut pas être attribué avec cette commande."

    if role >= bot_member.top_role:
        return False, f"Je ne peux pas gérer le rôle `{role.name}` car il est au-dessus de mon rôle."

    if ctx.author != ctx.guild.owner and role >= ctx.author.top_role:
        return False, f"Tu ne peux pas attribuer le rôle `{role.name}` car il est au-dessus de ton rôle."

    if member != ctx.author and ctx.author != ctx.guild.owner and member.top_role >= ctx.author.top_role:
        return False, "Tu ne peux pas gérer ce membre à cause de la hiérarchie des rôles."

    if member.top_role >= bot_member.top_role:
        return False, "Le bot ne peut pas modifier ce membre à cause de la hiérarchie des rôles."

    return True, None


def cache_deleted_message(message: discord.Message) -> None:
    snipe_cache[message.channel.id] = {
        "author_id": message.author.id,
        "author_name": str(message.author),
        "content": clean_content(message.content),
        "created_at": message.created_at,
        "deleted_at": utc_now(),
        "attachments": [attachment.url for attachment in message.attachments[:3]],
    }


def log_message_event(action: str, message: discord.Message, deletion_time: datetime | None = None) -> None:
    guild_name = message.guild.name if message.guild else "DM"
    channel_name = getattr(message.channel, "name", str(message.channel))
    author = str(message.author)
    content = clean_content(message.content)

    server_logger.info(
        "[MESSAGE_%s] serveur=%s canal=%s auteur=%s contenu=%r suppression=%s",
        action,
        guild_name,
        channel_name,
        author,
        content,
        format_datetime(deletion_time),
    )


async def send_logged_message(destination, *args, delete_after: float | None = None, **kwargs):
    tone = kwargs.pop("tone", "info")
    title = kwargs.pop("title", None)
    thumbnail_url = kwargs.pop("thumbnail_url", None)

    if "embed" not in kwargs and args and isinstance(args[0], str):
        description = args[0]
        args = args[1:]
        request_user = destination.author if isinstance(destination, commands.Context) else None
        kwargs["embed"] = build_command_embed(
            title or EMBED_TITLES.get(tone, "Information"),
            description,
            tone=tone,
            user=request_user,
            thumbnail_url=thumbnail_url,
        )

    message = await destination.send(*args, delete_after=delete_after, **kwargs)
    deletion_time = utc_now() + timedelta(seconds=delete_after) if delete_after is not None else None
    log_message_event("BOT_SENT", message, deletion_time)
    await send_message_log_embed(message, deletion_time=deletion_time, action="envoyé")
    return message


def is_log_channel(channel: discord.abc.GuildChannel | discord.abc.PrivateChannel | None) -> bool:
    return getattr(channel, "name", "") in {MESSAGE_LOG_CHANNEL_NAME, VOICE_LOG_CHANNEL_NAME}


def get_log_channels(guild: discord.Guild) -> tuple[discord.TextChannel | None, discord.TextChannel | None]:
    category = discord.utils.get(guild.categories, name=LOG_CATEGORY_NAME)
    if category is None:
        return None, None

    message_channel = discord.utils.get(guild.text_channels, name=MESSAGE_LOG_CHANNEL_NAME, category=category)
    voice_channel = discord.utils.get(guild.text_channels, name=VOICE_LOG_CHANNEL_NAME, category=category)
    return message_channel, voice_channel


async def create_log_channels(guild: discord.Guild) -> tuple[discord.TextChannel, discord.TextChannel]:
    category = discord.utils.get(guild.categories, name=LOG_CATEGORY_NAME)
    if category is None:
        category = await guild.create_category(LOG_CATEGORY_NAME, reason="Configuration des logs du bot")

    message_channel = discord.utils.get(guild.text_channels, name=MESSAGE_LOG_CHANNEL_NAME, category=category)
    if message_channel is None:
        message_channel = await guild.create_text_channel(
            MESSAGE_LOG_CHANNEL_NAME,
            category=category,
            reason="Configuration des logs du bot",
        )

    voice_channel = discord.utils.get(guild.text_channels, name=VOICE_LOG_CHANNEL_NAME, category=category)
    if voice_channel is None:
        voice_channel = await guild.create_text_channel(
            VOICE_LOG_CHANNEL_NAME,
            category=category,
            reason="Configuration des logs du bot",
        )

    return message_channel, voice_channel


async def send_embed_to_log_channel(guild: discord.Guild, channel_name: str, embed: discord.Embed) -> None:
    if guild is None:
        return

    message_channel, voice_channel = get_log_channels(guild)
    if message_channel is None or voice_channel is None:
        return

    target_channel = message_channel if channel_name == MESSAGE_LOG_CHANNEL_NAME else voice_channel
    await target_channel.send(embed=embed)


async def send_message_log_embed(
    message: discord.Message,
    *,
    title: str = "Message envoyé",
    action: str = "envoyé",
    before_content: str | None = None,
    deletion_time: datetime | None = None,
) -> None:
    if message.guild is None or is_log_channel(message.channel):
        return

    embed = discord.Embed(
        title=title,
        color=discord.Color.blurple(),
        timestamp=utc_now(),
    )
    embed.set_thumbnail(url=message.author.display_avatar.url)
    embed.add_field(name="Salon", value=message.channel.mention, inline=False)
    embed.add_field(name="Auteur", value=format_user_reference(message.author), inline=False)

    if before_content is not None:
        embed.add_field(name="Avant", value=f"```{truncate_text(before_content)}```", inline=False)
        embed.add_field(name="Après", value=f"```{truncate_text(message.content)}```", inline=False)
    else:
        embed.add_field(name="Contenu", value=f"```{truncate_text(message.content)}```", inline=False)

    if deletion_time is not None:
        embed.add_field(
            name="Suppression prévue",
            value=discord.utils.format_dt(deletion_time, style="F"),
            inline=False,
        )

    embed.set_footer(text=f"Message {action}")
    await send_embed_to_log_channel(message.guild, MESSAGE_LOG_CHANNEL_NAME, embed)


async def send_voice_log_embed(member: discord.Member, title: str, details: str) -> None:
    embed = discord.Embed(
        title=title,
        description=details,
        color=discord.Color.green(),
        timestamp=utc_now(),
    )
    embed.set_thumbnail(url=member.display_avatar.url)
    embed.add_field(name="Membre", value=format_user_reference(member), inline=False)
    await send_embed_to_log_channel(member.guild, VOICE_LOG_CHANNEL_NAME, embed)


async def send_moderation_log_embed(
    guild: discord.Guild,
    title: str,
    description: str,
    color: discord.Color = discord.Color.orange(),
    thumbnail_url: str | None = None,
) -> None:
    embed = discord.Embed(
        title=title,
        description=description,
        color=color,
        timestamp=utc_now(),
    )
    if thumbnail_url:
        embed.set_thumbnail(url=thumbnail_url)
    await send_embed_to_log_channel(guild, MESSAGE_LOG_CHANNEL_NAME, embed)


class AutoRoleButton(discord.ui.Button):
    def __init__(self, panel_id: str, role_id: int, label: str, row: int):
        super().__init__(
            label=label[:80],
            style=discord.ButtonStyle.secondary,
            custom_id=f"autorole:{panel_id}:{role_id}",
            row=row,
        )
        self.role_id = role_id

    async def callback(self, interaction: discord.Interaction):
        if interaction.guild is None or not isinstance(interaction.user, discord.Member):
            await interaction.response.send_message("Cette interaction doit être utilisée dans un serveur.", ephemeral=True)
            return

        role = interaction.guild.get_role(self.role_id)
        if role is None:
            await interaction.response.send_message("Ce rôle n'existe plus.", ephemeral=True)
            return

        bot_member = interaction.guild.me or interaction.guild.get_member(bot.user.id)
        if bot_member is None or role >= bot_member.top_role:
            await interaction.response.send_message("Je ne peux pas gérer ce rôle.", ephemeral=True)
            return

        if role in interaction.user.roles:
            await interaction.user.remove_roles(role, reason=f"AutoRole | utilisateur={interaction.user}")
            server_logger.info(
                "[AUTOROLE_REMOVE] serveur=%s membre=%s role=%s",
                interaction.guild.name,
                str(interaction.user),
                role.name,
            )
            await interaction.response.send_message(f"Le rôle {role.mention} a été retiré.", ephemeral=True)
            return

        await interaction.user.add_roles(role, reason=f"AutoRole | utilisateur={interaction.user}")
        server_logger.info(
            "[AUTOROLE_ADD] serveur=%s membre=%s role=%s",
            interaction.guild.name,
            str(interaction.user),
            role.name,
        )
        await interaction.response.send_message(f"Le rôle {role.mention} a été ajouté.", ephemeral=True)


class AutoRoleView(discord.ui.View):
    def __init__(self, panel_id: str, roles: list[discord.Role | dict[str, Any]]):
        super().__init__(timeout=None)
        self.panel_id = panel_id

        for index, role_data in enumerate(roles[:25]):
            if isinstance(role_data, discord.Role):
                role_id = role_data.id
                role_name = role_data.name
            else:
                role_id = int(role_data["id"])
                role_name = role_data["name"]

            self.add_item(AutoRoleButton(panel_id, role_id, role_name, row=index // 5))


def register_persistent_autorole_views() -> None:
    for panel in autorole_panels:
        roles = panel.get("roles", [])
        if not roles:
            continue

        bot.add_view(AutoRoleView(panel["panel_id"], roles), message_id=panel.get("message_id"))


def build_help_catalog() -> dict[str, dict[str, str]]:
    return {
        "ping": {
            "description": "Vérifie la latence du bot",
            "usage": "!ping",
            "exemple": "!ping",
        },
        "poll": {
            "description": "Crée un sondage",
            "usage": "!poll [question]",
            "exemple": "!poll Quel est votre langage préféré ?",
        },
        "help": {
            "description": "Affiche ce message d’aide",
            "usage": "!help [commande]",
            "exemple": "!help ping",
        },
        "logs": {
            "description": "Configure les salons de logs du serveur",
            "usage": "!logs",
            "exemple": "!logs",
        },
        "snipe": {
            "description": "Affiche le dernier message supprimé dans ce salon",
            "usage": "!snipe",
            "exemple": "!snipe",
        },
        "clear": {
            "description": "Supprime jusqu’à 100 messages",
            "usage": "!clear <nombre>",
            "exemple": "!clear 20",
        },
        "kick": {
            "description": "Expulse un membre du serveur",
            "usage": "!kick <@membre> [raison]",
            "exemple": "!kick @Pseudo Spam",
        },
        "ban": {
            "description": "Bannit un membre du serveur",
            "usage": "!ban <@membre> [raison]",
            "exemple": "!ban @Pseudo Raid",
        },
        "unban": {
            "description": "Débannit un utilisateur avec son identifiant",
            "usage": "!unban <id_utilisateur> [raison]",
            "exemple": "!unban 123456789012345678 Appel accepté",
        },
        "timeout": {
            "description": "Met un membre en timeout temporaire",
            "usage": "!timeout <@membre> <durée> [raison]",
            "exemple": "!timeout @Pseudo 10m Insultes",
        },
        "untimeout": {
            "description": "Retire le timeout d’un membre",
            "usage": "!untimeout <@membre> [raison]",
            "exemple": "!untimeout @Pseudo Calme retrouvé",
        },
        "warn": {
            "description": "Ajoute un avertissement à un membre",
            "usage": "!warn <@membre> <raison>",
            "exemple": "!warn @Pseudo Langage inapproprié",
        },
        "warnings": {
            "description": "Affiche les avertissements d’un membre",
            "usage": "!warnings <@membre>",
            "exemple": "!warnings @Pseudo",
        },
        "unwarn": {
            "description": "Retire un avertissement par numéro",
            "usage": "!unwarn <@membre> <numéro>",
            "exemple": "!unwarn @Pseudo 1",
        },
        "lock": {
            "description": "Verrouille le salon actuel ou un salon cible",
            "usage": "!lock [#salon] [raison]",
            "exemple": "!lock #general Nettoyage",
        },
        "unlock": {
            "description": "Déverrouille le salon actuel ou un salon cible",
            "usage": "!unlock [#salon] [raison]",
            "exemple": "!unlock #general Réouverture",
        },
        "slowmode": {
            "description": "Définit le slowmode du salon actuel",
            "usage": "!slowmode <secondes>",
            "exemple": "!slowmode 10",
        },
        "nick": {
            "description": "Change le pseudo d’un membre",
            "usage": "!nick <@membre> <nouveau_pseudo>",
            "exemple": "!nick @Pseudo NouveauPseudo",
        },
        "autorole": {
            "description": "Crée un rôle puis l’attribue à un utilisateur",
            "usage": '!autorole "Nom du rôle" "Nom de l\'utilisateur"',
            "exemple": '!autorole "VIP" "CODE A."',
        },
        "rolepanel": {
            "description": "Crée un panneau de rôles cliquables",
            "usage": "!rolepanel <@role1> <@role2> ... | [titre]",
            "exemple": "!rolepanel @Notif @Events | Choisis tes rôles",
        },
    }


def build_help_sections() -> list[dict[str, Any]]:
    return [
        {
            "key": "utilitaires",
            "label": "Utilitaires",
            "title": "Help - Utilitaires",
            "summary": "Commandes utiles au quotidien.",
            "description": "Commandes utiles au quotidien.",
            "commands": ["help", "ping", "poll", "snipe"],
        },
        {
            "key": "gestion_1",
            "label": "Gestion 1",
            "title": "Help - Gestion 1",
            "summary": "Commandes staff de gestion des salons et messages.",
            "description": "Commandes staff de gestion des salons et messages.",
            "commands": ["clear", "lock", "unlock", "slowmode", "logs"],
        },
        {
            "key": "gestion_2",
            "label": "Gestion 2",
            "title": "Help - Gestion 2",
            "summary": "Commandes staff de modération et rôles.",
            "description": "Commandes staff de modération et rôles.",
            "commands": ["kick", "ban", "unban", "timeout", "untimeout", "nick"],
        },
        {
            "key": "casier",
            "label": "Casier",
            "title": "Help - Casier",
            "summary": "Suivi des sanctions et historique des joueurs.",
            "description": "Suivi des sanctions et historique des joueurs.",
            "commands": ["warn", "warnings", "unwarn"],
        },
        {
            "key": "configuration",
            "label": "Configuration",
            "title": "Help - Configuration",
            "summary": "Commandes de configuration du bot.",
            "description": "Commandes de configuration du bot.",
            "commands": ["autorole", "rolepanel"],
        },
    ]


def build_help_embed(
    commandes: dict[str, dict[str, str]],
    section: dict[str, Any],
    page_index: int,
    total_pages: int,
) -> discord.Embed:
    lines = []
    for command_name in section["commands"]:
        command_info = commandes[command_name]
        lines.append(f"`{command_info['usage']}`")
        lines.append(command_info["description"])
        lines.append("")

    embed = build_command_embed(
        section["title"],
        section["description"] + "\n\n" + "\n".join(lines).strip(),
        tone="neutral",
    )
    embed.timestamp = None
    embed.set_footer(text=f"Page {page_index}/{total_pages} | Dev par CODE A.")
    return embed


class HelpCategorySelect(discord.ui.Select):
    def __init__(self, owner_view: "HelpCategoryView"):
        self.owner_view = owner_view
        options = [
            discord.SelectOption(
                label=section["label"],
                description=section["summary"][:100],
                value=section["key"],
                default=index == 0,
            )
            for index, section in enumerate(owner_view.sections)
        ]
        super().__init__(placeholder="Utilitaires", min_values=1, max_values=1, options=options)

    async def callback(self, interaction: discord.Interaction):
        self.owner_view.set_current_section(self.values[0])
        await interaction.response.edit_message(
            embed=self.owner_view.current_embed(),
            view=self.owner_view,
        )


class HelpCategoryView(discord.ui.View):
    def __init__(self, author_id: int, commandes: dict[str, dict[str, str]], sections: list[dict[str, Any]]):
        super().__init__(timeout=180)
        self.author_id = author_id
        self.commandes = commandes
        self.sections = sections
        self.section_lookup = {section["key"]: section for section in sections}
        self.section_order = [section["key"] for section in sections]
        self.current_key = self.section_order[0]
        self.message: discord.Message | None = None
        self.selector = HelpCategorySelect(self)
        self.add_item(self.selector)

    def set_current_section(self, section_key: str) -> None:
        self.current_key = section_key
        for option in self.selector.options:
            option.default = option.value == section_key
        self.selector.placeholder = self.section_lookup[section_key]["label"]

    def current_embed(self) -> discord.Embed:
        section = self.section_lookup[self.current_key]
        page_index = self.section_order.index(self.current_key) + 1
        return build_help_embed(self.commandes, section, page_index, len(self.sections))

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.author_id:
            await interaction.response.send_message("Seul l'auteur de la commande peut changer de catégorie.", ephemeral=True)
            return False
        return True

    async def on_timeout(self) -> None:
        for child in self.children:
            child.disabled = True
        if self.message is not None:
            try:
                await self.message.edit(view=self)
            except discord.HTTPException:
                pass


@bot.event
async def on_ready():
    global persistent_views_loaded

    if not persistent_views_loaded:
        register_persistent_autorole_views()
        persistent_views_loaded = True

    server_logger.info("Bot connecté en tant que %s (id=%s) | build=%s", bot.user, bot.user.id, BOT_BUILD)
    print(f"Nous sommes prêts, {bot.user.name}")


@bot.event
async def on_member_join(member):
    welcome_channel = discord.utils.find(
        lambda channel: channel.name.lower() == WELCOME_CHANNEL_NAME,
        member.guild.text_channels,
    )
    if welcome_channel is None:
        return

    embed = discord.Embed(
        title=f"Bienvenue {member.display_name} !",
        description=f"Bienvenue sur {member.guild.name} ! Nous sommes maintenant {member.guild.member_count} membres.",
        color=discord.Color.dark_embed(),
        timestamp=utc_now(),
    )
    embed.set_thumbnail(url=member.display_avatar.url)

    await send_logged_message(welcome_channel, embed=embed)


@bot.event
async def on_message(message):
    if message.author == bot.user:
        return

    log_message_event("USER_SENT", message)
    await send_message_log_embed(message)

    if "merde" in message.content.lower():
        await message.delete()
        server_logger.info(
            "[MESSAGE_DELETED] serveur=%s canal=%s auteur=%s contenu=%r raison=mot_interdit",
            message.guild.name if message.guild else "DM",
            getattr(message.channel, "name", str(message.channel)),
            str(message.author),
            clean_content(message.content),
        )
        await send_logged_message(
            message.channel,
            f"{message.author.mention} ne dites pas ce mot!",
            delete_after=10,
        )

    await bot.process_commands(message)


@bot.event
async def on_message_edit(before, after):
    if after.author.bot or before.content == after.content:
        return

    server_logger.info(
        "[MESSAGE_EDITED] serveur=%s canal=%s auteur=%s avant=%r apres=%r",
        after.guild.name if after.guild else "DM",
        getattr(after.channel, "name", str(after.channel)),
        str(after.author),
        clean_content(before.content),
        clean_content(after.content),
    )
    await send_message_log_embed(after, title="Message modifié", action="modifié", before_content=before.content)


@bot.event
async def on_message_delete(message):
    if message.author.bot or message.guild is None or is_log_channel(message.channel):
        return

    cache_deleted_message(message)
    server_logger.info(
        "[MESSAGE_DELETED] serveur=%s canal=%s auteur=%s contenu=%r",
        message.guild.name,
        getattr(message.channel, "name", str(message.channel)),
        str(message.author),
        clean_content(message.content),
    )

    embed = discord.Embed(
        title="Message supprimé",
        color=discord.Color.red(),
        timestamp=utc_now(),
    )
    embed.set_thumbnail(url=message.author.display_avatar.url)
    embed.add_field(name="Salon", value=message.channel.mention, inline=False)
    embed.add_field(name="Auteur", value=format_user_reference(message.author), inline=False)
    embed.add_field(name="Contenu", value=f"```{truncate_text(message.content)}```", inline=False)
    embed.set_footer(text="Message supprimé")
    await send_embed_to_log_channel(message.guild, MESSAGE_LOG_CHANNEL_NAME, embed)


@bot.event
async def on_voice_state_update(member, before, after):
    if before.channel == after.channel:
        return

    guild_name = member.guild.name

    if before.channel is None and after.channel is not None:
        server_logger.info(
            "[VOICE_JOIN] serveur=%s membre=%s salon=%s",
            guild_name,
            str(member),
            after.channel.name,
        )
        await send_voice_log_embed(member, "Salon vocal rejoint", f"Salon : {after.channel.mention}")
        return

    if before.channel is not None and after.channel is None:
        server_logger.info(
            "[VOICE_LEAVE] serveur=%s membre=%s salon=%s",
            guild_name,
            str(member),
            before.channel.name,
        )
        await send_voice_log_embed(member, "Salon vocal quitté", f"Salon : `{before.channel.name}`")
        return

    server_logger.info(
        "[VOICE_MOVE] serveur=%s membre=%s de=%s vers=%s",
        guild_name,
        str(member),
        before.channel.name,
        after.channel.name,
    )
    await send_voice_log_embed(
        member,
        "Salon vocal changé",
        f"De : `{before.channel.name}`\nVers : {after.channel.mention}",
    )


@bot.command(name="help", aliases=["h", "aide", "commands"])
async def help_command(ctx, commande_specifique=None):
    """Affiche la liste des commandes disponibles ou des détails sur une commande spécifique"""
    commandes = build_help_catalog()

    if commande_specifique:
        commande_specifique = commande_specifique.lower()
        if commande_specifique in commandes:
            cmd_info = commandes[commande_specifique]

            embed = build_command_embed(
                f"Aide • !{commande_specifique}",
                cmd_info["description"],
                tone="info",
                user=ctx.author,
            )
            embed.timestamp = None
            embed.set_footer(text="Dev par CODE A.")
            embed.add_field(name="Utilisation", value=f"`{cmd_info['usage']}`", inline=False)
            embed.add_field(name="Exemple", value=f"`{cmd_info['exemple']}`", inline=False)

            await send_logged_message(ctx, embed=embed)
        else:
            await send_logged_message(
                ctx,
                f"Commande `{commande_specifique}` non trouvée. Utilisez `!help` pour voir toutes les commandes.",
            )
        return

    sections = build_help_sections()
    view = HelpCategoryView(ctx.author.id, commandes, sections)
    help_message = await send_logged_message(ctx, embed=view.current_embed(), view=view)
    view.message = help_message


@bot.command(name="poll")
async def poll(ctx, *, question):
    """Crée un nouveau sondage"""
    embed = build_command_embed(
        "Sondage",
        question,
        tone="info",
        user=ctx.author,
    )
    embed.add_field(name="Vote", value="Réaction 1 = oui\nRéaction 2 = non", inline=False)

    poll_message = await send_logged_message(ctx, embed=embed)
    await poll_message.add_reaction("✅")
    await poll_message.add_reaction("❌")


@bot.command(name="ping")
async def ping(ctx):
    """Vérifie la latence du bot"""
    latence = round(bot.latency * 1000)

    embed = build_command_embed(
        "Pong",
        f"Latence actuelle : `{latence}ms`",
        tone="success" if latence < 200 else "warning" if latence < 400 else "error",
        user=ctx.author,
    )

    await send_logged_message(ctx, embed=embed)


@bot.command(name="snipe")
async def snipe(ctx):
    """Affiche le dernier message supprimé dans ce salon"""
    if ctx.guild is None:
        await send_logged_message(ctx, "Cette commande doit être utilisée dans un serveur.", tone="error", title="Commande indisponible")
        return

    sniped_message = snipe_cache.get(ctx.channel.id)
    if sniped_message is None:
        await send_logged_message(ctx, "Aucun message supprimé récent à afficher dans ce salon.", tone="warning", title="Snipe indisponible")
        return

    embed = build_command_embed(
        "Dernier message supprimé",
        sniped_message["content"],
        tone="warning",
        user=ctx.author,
    )
    embed.timestamp = sniped_message["deleted_at"]
    embed.add_field(
        name="Auteur",
        value=f"{sniped_message['author_name']} ({sniped_message['author_id']})",
        inline=False,
    )
    embed.add_field(
        name="Envoyé",
        value=discord.utils.format_dt(sniped_message["created_at"], style="F"),
        inline=False,
    )
    embed.add_field(
        name="Supprimé",
        value=discord.utils.format_dt(sniped_message["deleted_at"], style="R"),
        inline=False,
    )

    attachments = sniped_message["attachments"]
    if attachments:
        embed.add_field(name="Pièces jointes", value="\n".join(attachments), inline=False)
        embed.set_image(url=attachments[0])

    embed.set_footer(text=f"Salon : #{ctx.channel.name} • Demande par {ctx.author.display_name}")
    await send_logged_message(ctx, embed=embed)


@bot.command(name="clear", aliases=["purge"])
@commands.has_permissions(manage_messages=True)
@commands.bot_has_permissions(manage_messages=True, read_message_history=True)
async def clear(ctx, amount: int):
    """Supprime un nombre de messages dans le salon"""
    if amount < 1 or amount > 100:
        await send_logged_message(ctx, "Le nombre doit être compris entre 1 et 100.", delete_after=10)
        return

    deleted_messages = await ctx.channel.purge(limit=amount + 1)
    deleted_count = max(len(deleted_messages) - 1, 0)

    await send_logged_message(ctx, f"{deleted_count} message(s) supprimé(s).", delete_after=5)
    await send_moderation_log_embed(
        ctx.guild,
        "Purge effectuée",
        f"Salon : {ctx.channel.mention}\nMessages supprimés : **{deleted_count}**\nModérateur : {ctx.author.mention}",
        color=discord.Color.orange(),
    )


@bot.command(name="kick")
@commands.has_permissions(kick_members=True)
@commands.bot_has_permissions(kick_members=True)
async def kick(ctx, member: discord.Member, *, reason: str | None = None):
    """Expulse un membre du serveur"""
    can_manage, error_message = can_manage_target(ctx, member)
    if not can_manage:
        await send_logged_message(ctx, error_message)
        return

    final_reason = format_reason(reason, ctx.author)
    await member.kick(reason=final_reason)
    await send_logged_message(ctx, f"{member.mention} a été expulsé. Raison : {clean_content(reason or 'Aucune raison fournie')}")
    await send_moderation_log_embed(
        ctx.guild,
        "Membre expulsé",
        f"Membre : {member.mention}\nModérateur : {ctx.author.mention}\nRaison : {clean_content(reason or 'Aucune raison fournie')}",
        color=discord.Color.red(),
    )


@bot.command(name="ban")
@commands.has_permissions(ban_members=True)
@commands.bot_has_permissions(ban_members=True)
async def ban(ctx, member: discord.Member, *, reason: str | None = None):
    """Bannit un membre du serveur"""
    can_manage, error_message = can_manage_target(ctx, member)
    if not can_manage:
        await send_logged_message(ctx, error_message)
        return

    final_reason = format_reason(reason, ctx.author)
    await member.ban(reason=final_reason)
    await send_logged_message(ctx, f"{member} a été banni. Raison : {clean_content(reason or 'Aucune raison fournie')}")
    await send_moderation_log_embed(
        ctx.guild,
        "Membre banni",
        f"Membre : **{member}**\nModérateur : {ctx.author.mention}\nRaison : {clean_content(reason or 'Aucune raison fournie')}",
        color=discord.Color.red(),
    )


@bot.command(name="unban")
@commands.has_permissions(ban_members=True)
@commands.bot_has_permissions(ban_members=True)
async def unban(ctx, user_id: int, *, reason: str | None = None):
    """Débannit un utilisateur avec son identifiant"""
    if ctx.guild is None:
        await send_logged_message(ctx, "Cette commande doit être utilisée dans un serveur.")
        return

    user = await bot.fetch_user(user_id)
    final_reason = format_reason(reason, ctx.author)
    await ctx.guild.unban(user, reason=final_reason)
    await send_logged_message(ctx, f"{user} a été débanni.")
    await send_moderation_log_embed(
        ctx.guild,
        "Utilisateur débanni",
        f"Utilisateur : **{user}**\nModérateur : {ctx.author.mention}\nRaison : {clean_content(reason or 'Aucune raison fournie')}",
        color=discord.Color.green(),
    )


@bot.command(name="timeout", aliases=["mute"])
@commands.has_permissions(moderate_members=True)
@commands.bot_has_permissions(moderate_members=True)
async def timeout_member(ctx, member: discord.Member, duration: str, *, reason: str | None = None):
    """Met un membre en timeout temporaire"""
    can_manage, error_message = can_manage_target(ctx, member)
    if not can_manage:
        await send_logged_message(ctx, error_message)
        return

    parsed_duration = parse_duration(duration)
    if parsed_duration is None:
        await send_logged_message(ctx, "Durée invalide. Utilise un format comme `30s`, `10m`, `2h` ou `1d`.")
        return

    if parsed_duration > timedelta(days=28):
        await send_logged_message(ctx, "La durée maximale d'un timeout est de 28 jours.")
        return

    final_reason = format_reason(reason, ctx.author)
    await member.timeout(parsed_duration, reason=final_reason)
    await send_logged_message(ctx, f"{member.mention} est en timeout pour `{duration}`.")
    await send_moderation_log_embed(
        ctx.guild,
        "Timeout appliqué",
        f"Membre : {member.mention}\nDurée : `{duration}`\nModérateur : {ctx.author.mention}\nRaison : {clean_content(reason or 'Aucune raison fournie')}",
        color=discord.Color.orange(),
    )


@bot.command(name="untimeout", aliases=["unmute"])
@commands.has_permissions(moderate_members=True)
@commands.bot_has_permissions(moderate_members=True)
async def untimeout_member(ctx, member: discord.Member, *, reason: str | None = None):
    """Retire le timeout d’un membre"""
    can_manage, error_message = can_manage_target(ctx, member)
    if not can_manage:
        await send_logged_message(ctx, error_message)
        return

    final_reason = format_reason(reason, ctx.author)
    await member.edit(timed_out_until=None, reason=final_reason)
    await send_logged_message(ctx, f"Le timeout de {member.mention} a été retiré.")
    await send_moderation_log_embed(
        ctx.guild,
        "Timeout retiré",
        f"Membre : {member.mention}\nModérateur : {ctx.author.mention}\nRaison : {clean_content(reason or 'Aucune raison fournie')}",
        color=discord.Color.green(),
    )


@bot.command(name="warn")
@commands.has_permissions(moderate_members=True)
async def warn(ctx, member: discord.Member, *, reason: str):
    """Ajoute un avertissement à un membre"""
    can_manage, error_message = can_manage_target(ctx, member)
    if not can_manage:
        await send_logged_message(ctx, error_message)
        return

    warning_count = add_warning(ctx.guild.id, member, ctx.author, reason)
    await send_logged_message(ctx, f"{member.mention} a reçu un avertissement. Total : `{warning_count}`.")
    await send_moderation_log_embed(
        ctx.guild,
        "Avertissement ajouté",
        f"Membre : {member.mention}\nModérateur : {ctx.author.mention}\nTotal : **{warning_count}**\nRaison : {clean_content(reason)}",
    )


@bot.command(name="warnings", aliases=["warns"])
@commands.has_permissions(moderate_members=True)
async def warnings(ctx, member: discord.Member):
    """Affiche les avertissements d’un membre"""
    member_warnings = get_guild_warnings(ctx.guild.id).get(str(member.id), [])
    if not member_warnings:
        await send_logged_message(ctx, f"{member.mention} n'a aucun avertissement.", title="Avertissements", tone="info")
        return

    embed = build_command_embed(
        f"Avertissements • {member.display_name}",
        tone="warning",
        user=ctx.author,
    )

    lines = []
    for index, warning in enumerate(member_warnings, start=1):
        timestamp = datetime.fromisoformat(warning["timestamp"])
        lines.append(
            f"**{index}.** {warning['reason']}\nModérateur : `{warning['moderator']}`\nDate : {discord.utils.format_dt(timestamp, style='R')}"
        )

    embed.description = "\n\n".join(lines[:10])
    embed.set_footer(text=f"Total : {len(member_warnings)} avertissement(s) • Demande par {ctx.author.display_name}")
    await send_logged_message(ctx, embed=embed)


@bot.command(name="unwarn")
@commands.has_permissions(moderate_members=True)
async def unwarn(ctx, member: discord.Member, index: int):
    """Retire un avertissement par numéro"""
    guild_warnings = get_guild_warnings(ctx.guild.id)
    member_warnings = guild_warnings.get(str(member.id), [])

    if not member_warnings:
        await send_logged_message(ctx, f"{member.mention} n'a aucun avertissement.")
        return

    if index < 1 or index > len(member_warnings):
        await send_logged_message(ctx, "Numéro d'avertissement invalide.")
        return

    removed_warning = member_warnings.pop(index - 1)
    if not member_warnings:
        guild_warnings.pop(str(member.id), None)
    save_warnings()

    await send_logged_message(ctx, f"L'avertissement numéro {index} de {member.mention} a été retiré.")
    await send_moderation_log_embed(
        ctx.guild,
        "Avertissement retiré",
        f"Membre : {member.mention}\nModérateur : {ctx.author.mention}\nRaison retirée : {removed_warning['reason']}",
        color=discord.Color.green(),
    )


@bot.command(name="lock")
@commands.has_permissions(manage_channels=True)
@commands.bot_has_permissions(manage_channels=True)
async def lock(ctx, *, target_or_reason: str | None = None):
    """Verrouille le salon actuel ou un salon cible"""
    target_channel, reason = parse_target_channel_and_reason(ctx, target_or_reason)
    overwrite = apply_lock_overwrite(target_channel, locked=True)
    await target_channel.set_permissions(
        ctx.guild.default_role,
        overwrite=overwrite,
        reason=format_reason(reason, ctx.author),
    )
    await send_logged_message(ctx, f"{target_channel.mention} est maintenant verrouillé.")
    await send_moderation_log_embed(
        ctx.guild,
        "Salon verrouillé",
        f"Salon : {target_channel.mention}\nModérateur : {ctx.author.mention}\nRaison : {clean_content(reason or 'Aucune raison fournie')}",
    )


@bot.command(name="unlock")
@commands.has_permissions(manage_channels=True)
@commands.bot_has_permissions(manage_channels=True)
async def unlock(ctx, *, target_or_reason: str | None = None):
    """Déverrouille le salon actuel ou un salon cible"""
    target_channel, reason = parse_target_channel_and_reason(ctx, target_or_reason)
    overwrite = apply_lock_overwrite(target_channel, locked=False)
    await target_channel.set_permissions(
        ctx.guild.default_role,
        overwrite=overwrite,
        reason=format_reason(reason or "Déverrouillage du salon", ctx.author),
    )
    await send_logged_message(ctx, f"{target_channel.mention} est maintenant déverrouillé.")
    await send_moderation_log_embed(
        ctx.guild,
        "Salon déverrouillé",
        f"Salon : {target_channel.mention}\nModérateur : {ctx.author.mention}\nRaison : {clean_content(reason or 'Aucune raison fournie')}",
        color=discord.Color.green(),
    )


@bot.command(name="slowmode")
@commands.has_permissions(manage_channels=True)
@commands.bot_has_permissions(manage_channels=True)
async def slowmode(ctx, seconds: int):
    """Change le slowmode du salon"""
    if seconds < 0 or seconds > 21600:
        await send_logged_message(ctx, "Le slowmode doit être compris entre 0 et 21600 secondes.")
        return

    await ctx.channel.edit(slowmode_delay=seconds, reason=format_reason(f"Slowmode {seconds}s", ctx.author))
    status = "désactivé" if seconds == 0 else f"réglé sur `{seconds}` seconde(s)"
    await send_logged_message(ctx, f"Le slowmode a été {status} pour {ctx.channel.mention}.")
    await send_moderation_log_embed(
        ctx.guild,
        "Slowmode modifié",
        f"Salon : {ctx.channel.mention}\nNouvelle valeur : **{seconds}** seconde(s)\nModérateur : {ctx.author.mention}",
    )


@bot.command(name="nick")
@commands.has_permissions(manage_nicknames=True)
@commands.bot_has_permissions(manage_nicknames=True)
async def nick(ctx, member: discord.Member, *, nickname: str):
    """Change le pseudo d’un membre"""
    can_manage, error_message = can_manage_target(ctx, member)
    if not can_manage:
        await send_logged_message(ctx, error_message)
        return

    old_display_name = member.display_name
    await member.edit(nick=nickname, reason=format_reason(f"Changement de pseudo vers {nickname}", ctx.author))
    await send_logged_message(ctx, f"Le pseudo de {member.mention} est maintenant `{nickname}`.")
    await send_moderation_log_embed(
        ctx.guild,
        "Pseudo modifié",
        f"Membre : {member.mention}\nAncien pseudo : `{old_display_name}`\nNouveau pseudo : `{nickname}`\nModérateur : {ctx.author.mention}",
    )


@bot.command(name="rolepanel", aliases=["selfrole"])
@commands.has_permissions(manage_roles=True)
@commands.bot_has_permissions(manage_roles=True, send_messages=True, embed_links=True)
async def rolepanel(ctx, *, raw_input: str):
    """Crée un panneau de rôles cliquables"""
    if ctx.guild is None:
        await send_logged_message(ctx, "Cette commande doit être utilisée dans un serveur.")
        return

    bot_member = ctx.guild.me or ctx.guild.get_member(bot.user.id)
    if bot_member is None:
        await send_logged_message(ctx, "Le bot n'est pas encore prêt sur ce serveur. Réessaie dans quelques secondes.")
        return

    role_mentions = [role for role in ctx.message.role_mentions if role != ctx.guild.default_role]
    typed_role_names = extract_autorole_names(raw_input, role_mentions)
    if len(role_mentions) + len(typed_role_names) > 25:
        await send_logged_message(ctx, "Tu peux mettre jusqu'a 25 rôles sur un panneau.")
        return

    roles, created_roles = await resolve_autorole_roles(ctx, raw_input)
    if not roles:
        await send_logged_message(
            ctx,
            "Donne au moins un rôle. Exemple : `!rolepanel @Notif @Events` ou `!rolepanel @Notif, @Events | Choisis tes rôles`.",
        )
        return

    for role in roles:
        if role.managed:
            await send_logged_message(ctx, f"Le rôle `{role.name}` est géré par une intégration et ne peut pas être utilisé ici.")
            return
        if role >= bot_member.top_role:
            await send_logged_message(ctx, f"Je ne peux pas gérer le rôle `{role.name}` car il est au-dessus de mon rôle.")
            return
        if ctx.author != ctx.guild.owner and role >= ctx.author.top_role:
            await send_logged_message(ctx, f"Tu ne peux pas configurer le rôle `{role.name}` car il est au-dessus de ton rôle.")
            return

    custom_title = "Choisis tes rôles"
    if "|" in raw_input:
        custom_title = raw_input.split("|", 1)[1].strip() or custom_title

    description = "Clique sur un bouton pour ajouter ou retirer le rôle correspondant."
    embed = build_command_embed(
        custom_title[:256],
        description,
        tone="info",
        user=ctx.author,
    )
    embed.add_field(
        name="Rôles disponibles",
        value="\n".join(role.mention for role in roles),
        inline=False,
    )
    embed.set_footer(text=f"Configuré par {ctx.author}")

    panel_id = str(int(utc_now().timestamp() * 1000))
    roles_payload = [{"id": role.id, "name": role.name} for role in roles]
    view = AutoRoleView(panel_id, roles)
    panel_message = await ctx.send(embed=embed, view=view)

    autorole_panels.append(
        {
            "panel_id": panel_id,
            "guild_id": ctx.guild.id,
            "channel_id": ctx.channel.id,
            "message_id": panel_message.id,
            "title": embed.title,
            "roles": roles_payload,
        }
    )
    save_autorole_panels()
    bot.add_view(AutoRoleView(panel_id, roles_payload), message_id=panel_message.id)

    server_logger.info(
        "[AUTOROLE_PANEL_CREATE] serveur=%s canal=%s createur=%s roles=%s message_id=%s",
        ctx.guild.name,
        ctx.channel.name,
        str(ctx.author),
        [role.name for role in roles],
        panel_message.id,
    )
    if created_roles:
        created_roles_text = ", ".join(f"`{role.name}`" for role in created_roles)
        await send_logged_message(
            ctx,
            f"Panneau d'autorôle créé dans {ctx.channel.mention}. Rôles créés automatiquement : {created_roles_text}.",
        )
        return

    await send_logged_message(ctx, f"Panneau d'autorôle créé dans {ctx.channel.mention}.")


@bot.command(name="autorole")
@commands.has_permissions(manage_roles=True)
@commands.bot_has_permissions(manage_roles=True)
async def autorole(ctx, role_name: str, member_query: str):
    """Crée un rôle puis l’attribue à un utilisateur"""
    if ctx.guild is None:
        await send_logged_message(ctx, "Cette commande doit être utilisée dans un serveur.")
        return

    clean_role_name = role_name.strip()[:100]
    if not clean_role_name:
        await send_logged_message(ctx, "Le nom du rôle est vide.")
        return

    member = resolve_member_by_query(ctx.guild, member_query)
    if member is None:
        await send_logged_message(
            ctx,
            "Utilisateur introuvable. Utilise un pseudo exact, un ID, ou une mention dans le deuxième argument.",
        )
        return

    bot_member = ctx.guild.me or ctx.guild.get_member(bot.user.id)
    if bot_member is None:
        await send_logged_message(ctx, "Le bot n'est pas encore prêt sur ce serveur. Réessaie dans quelques secondes.")
        return

    if member == bot_member:
        await send_logged_message(ctx, "Tu ne peux pas attribuer un rôle au bot avec cette commande.")
        return

    if member != ctx.author and ctx.author != ctx.guild.owner and member.top_role >= ctx.author.top_role:
        await send_logged_message(ctx, "Tu ne peux pas gérer ce membre à cause de la hiérarchie des rôles.")
        return

    if member.top_role >= bot_member.top_role:
        await send_logged_message(ctx, "Le bot ne peut pas modifier ce membre à cause de la hiérarchie des rôles.")
        return

    role = discord.utils.find(
        lambda guild_role: guild_role.name.lower() == clean_role_name.lower(),
        ctx.guild.roles,
    )
    role_created = False
    if role is None:
        role = await ctx.guild.create_role(
            name=clean_role_name,
            mentionable=False,
            reason=format_reason(f"Création auto du rôle {clean_role_name}", ctx.author),
        )
        role_created = True

    can_assign, error_message = can_assign_role_to_member(ctx, member, role)
    if not can_assign:
        await send_logged_message(ctx, error_message)
        return

    if role in member.roles:
        await send_logged_message(ctx, f"{member.mention} possède déjà le rôle `{role.name}`.")
        return

    await member.add_roles(role, reason=format_reason(f"Attribution du rôle {role.name}", ctx.author))

    action_text = "créé puis attribué" if role_created else "attribué"
    await send_logged_message(
        ctx,
        f"Le rôle `{role.name}` a été {action_text} à {member.mention}.",
        thumbnail_url=member.display_avatar.url,
    )
    await send_moderation_log_embed(
        ctx.guild,
        "Rôle attribué",
        f"Rôle : {role.mention}\nMembre : {member.mention}\nModérateur : {ctx.author.mention}\nCréation automatique : {'oui' if role_created else 'non'}",
        color=discord.Color.green(),
        thumbnail_url=member.display_avatar.url,
    )
    server_logger.info(
        "[AUTOROLE_ASSIGN] serveur=%s createur=%s membre=%s role=%s created=%s",
        ctx.guild.name,
        str(ctx.author),
        str(member),
        role.name,
        role_created,
    )


@bot.command(name="logs")
@commands.has_permissions(manage_channels=True)
@commands.bot_has_permissions(manage_channels=True, send_messages=True, embed_links=True, view_channel=True)
async def logs(ctx):
    """Configure les salons de logs du serveur"""
    if ctx.guild is None:
        await send_logged_message(ctx, "Cette commande doit être utilisée dans un serveur.")
        return

    message_channel, voice_channel = await create_log_channels(ctx.guild)

    embed = build_command_embed(
        "Logs configurés",
        "Les salons de logs sont prêts.",
        tone="success",
        user=ctx.author,
    )
    embed.add_field(name="Messages", value=message_channel.mention, inline=False)
    embed.add_field(name="Vocaux", value=voice_channel.mention, inline=False)
    embed.set_footer(text="Les nouveaux événements seront envoyés automatiquement.")
    await send_logged_message(ctx, embed=embed)


@logs.error
async def logs_error(ctx, error):
    if isinstance(error, commands.MissingPermissions):
        await send_logged_message(ctx, "Il faut la permission `Gérer les salons` pour utiliser `!logs`.", tone="error", title="Permission manquante")
        return
    if isinstance(error, commands.BotMissingPermissions):
        await send_logged_message(
            ctx,
            "Le bot a besoin des permissions `Gérer les salons`, `Voir les salons`, `Envoyer des messages` et `Intégrer des liens`.",
            tone="error",
            title="Permissions du bot",
        )
        return
    raise error


@bot.event
async def on_command_error(ctx, error):
    if hasattr(ctx.command, "on_error"):
        return

    original_error = getattr(error, "original", error)

    if isinstance(original_error, commands.CommandNotFound):
        return

    if isinstance(original_error, commands.MissingRequiredArgument):
        await send_logged_message(ctx, f"Argument manquant : `{original_error.param.name}`. Utilise `!help {ctx.command}`.", tone="warning", title="Argument manquant")
        return

    if isinstance(original_error, commands.MemberNotFound):
        await send_logged_message(ctx, "Membre introuvable.", tone="error", title="Membre introuvable")
        return

    if isinstance(original_error, commands.UserNotFound):
        await send_logged_message(ctx, "Utilisateur introuvable.", tone="error", title="Utilisateur introuvable")
        return

    if isinstance(original_error, commands.BadArgument):
        await send_logged_message(ctx, "Argument invalide. Vérifie la syntaxe avec `!help`.", tone="error", title="Argument invalide")
        return

    if isinstance(original_error, commands.MissingPermissions):
        await send_logged_message(ctx, "Tu n'as pas les permissions nécessaires pour cette commande.", tone="error", title="Permission refusée")
        return

    if isinstance(original_error, commands.BotMissingPermissions):
        await send_logged_message(ctx, "Le bot n'a pas les permissions nécessaires pour cette commande.", tone="error", title="Permissions du bot")
        return

    if isinstance(original_error, discord.Forbidden):
        await send_logged_message(ctx, "Action refusée par Discord. Vérifie les permissions du bot et la hiérarchie des rôles.", tone="error", title="Action refusée")
        return

    if isinstance(original_error, discord.NotFound):
        await send_logged_message(ctx, "La cible demandée est introuvable.", tone="error", title="Cible introuvable")
        return

    server_logger.exception("Erreur de commande", exc_info=original_error)
    await send_logged_message(ctx, "Une erreur inattendue s'est produite pendant l'exécution de la commande.", tone="error", title="Erreur inattendue")


if __name__ == "__main__":
    try:
        bot.run(token, log_handler=discord_handler, log_level=logging.DEBUG)
    except Exception:
        server_logger.exception("Arrêt brutal du bot")
        raise

