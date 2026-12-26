import discord
from discord import app_commands
import re
import json
from urllib.parse import urlparse
import os
import asyncio
import aiohttp
from flask import Flask
from threading import Thread

# ==========================================
# 1. SERVEUR WEB (Pour Render)
# ==========================================
app = Flask('')

@app.route('/')
def home():
    return "Bot TsahalTok en ligne !"

def run_server():
    app.run(host='0.0.0.0', port=8080)

def keep_alive():
    t = Thread(target=run_server)
    t.start()

# ==========================================
# 2. CONFIGURATION DU BOT
# ==========================================
intents = discord.Intents.default()
intents.message_content = True
client = discord.Client(intents=intents)
tree = app_commands.CommandTree(client)

# Remplace par ton propre ID Discord (clic droit sur ton profil -> Copier l'ID,
# nécessite le mode développeur activé dans Discord).
OWNER_ID = 744871541715632138

TIKTOK_REGEX = re.compile(r'https?://(?:(?:www\.|vm\.|vt\.)?tiktok\.com|tt\.site)/[^\s]+')

BROWSER_HEADERS = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
                  '(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36',
    'Accept-Language': 'en-US,en;q=0.9',
}

http_session: aiohttp.ClientSession | None = None


# ------------------------------------------
# Réglages par serveur (commande /settings)
# ------------------------------------------
# Stockés dans un fichier JSON. Attention : sur Koyeb sans volume, le disque
# est effacé à chaque redéploiement, les réglages reviennent alors aux valeurs
# par défaut (bot activé, vidéos + photos).
SETTINGS_FILE = os.environ.get('SETTINGS_FILE', 'settings.json')
DEFAULT_SETTINGS = {"enabled": True, "videos": True, "photos": True}


def _load_settings() -> dict:
    try:
        with open(SETTINGS_FILE, 'r', encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return {}


guild_settings: dict = _load_settings()


def save_settings():
    try:
        with open(SETTINGS_FILE, 'w', encoding='utf-8') as f:
            json.dump(guild_settings, f)
    except Exception as e:
        print(f"[Réglages] impossible de sauvegarder : {e}", flush=True)


def get_settings(guild_id) -> dict:
    # En message privé (pas de serveur) : réglages par défaut, non modifiables.
    if guild_id is None:
        return dict(DEFAULT_SETTINGS)
    cfg = guild_settings.setdefault(str(guild_id), dict(DEFAULT_SETTINGS))
    for key, value in DEFAULT_SETTINGS.items():
        cfg.setdefault(key, value)
    return cfg


def swap_domain(url: str, old_domain: str, new_domain: str) -> str:
    return re.sub(re.escape(old_domain), new_domain, url, count=1)


async def resolve_tiktok_url(url: str) -> str:
    # Résout n'importe quel lien court TikTok (vm.tiktok.com, vt.tiktok.com,
    # tt.site, etc.) vers son URL finale en tiktok.com. On réutilise ensuite
    # cette URL résolue pour construire le lien fixé, ce qui règle à la fois
    # la détection photo/vidéo et le support de nouveaux domaines courts.
    try:
        async with http_session.get(
            url, headers=BROWSER_HEADERS, allow_redirects=True,
            timeout=aiohttp.ClientTimeout(total=10)
        ) as resp:
            resolved_url = str(resp.url)
            print(f"[TikTok] {url} -> résolu en {resolved_url}", flush=True)
            return resolved_url
    except Exception as e:
        print(f"[TikTok] erreur de résolution pour {url} : {e}", flush=True)
        return url


async def reply_with_retry(message, **kwargs):
    for attempt in range(3):
        try:
            await message.reply(**kwargs)
            return True
        except discord.errors.HTTPException as e:
            if e.status == 429:
                wait = 5 * (attempt + 1)
                print(f"Rate limit Discord (tentative {attempt+1}), attente {wait}s...", flush=True)
                await asyncio.sleep(wait)
            else:
                print(f"Erreur Discord lors du reply : {e}", flush=True)
                return False
    return False


async def suppress_original_embed(message):
    await asyncio.sleep(1.5)
    try:
        await message.edit(suppress=True)
    except Exception:
        pass


# ==========================================
# 3. COMMANDE /dire (réservée au propriétaire, utilisable en DM et en serveur)
# ==========================================
@app_commands.allowed_installs(guilds=True, users=True)
@app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
@app_commands.default_permissions(administrator=True)
@tree.command(name="dire", description="Envoie un message avec le bot (réservé au propriétaire)")
@app_commands.describe(
    texte="Le message à envoyer (optionnel si un fichier est joint)",
    cible="ID du salon/utilisateur visé. Si vide sur un serveur : salon courant",
    message_id="ID du message auquel répondre (optionnel)",
    fichier="Fichier à joindre (optionnel)"
)
async def dire(
    interaction: discord.Interaction,
    texte: str = None,
    cible: str = None,
    message_id: str = None,
    fichier: discord.Attachment = None
):
    if interaction.user.id != OWNER_ID:
        await interaction.response.send_message(
            "❌ Tu n'as pas la permission d'utiliser cette commande.", ephemeral=True
        )
        return

    if not texte and not fichier:
        await interaction.response.send_message(
            "❌ Il faut au moins un texte ou un fichier.", ephemeral=True
        )
        return

    # Si aucune cible n'est précisée : on prend le salon courant quand la
    # commande est exécutée sur un serveur (impossible à déduire en DM).
    if not cible:
        if interaction.guild is not None:
            cible = str(interaction.channel.id)
        else:
            await interaction.response.send_message(
                "❌ En message privé, précise une cible (ID de salon ou d'utilisateur).",
                ephemeral=True
            )
            return

    await interaction.response.defer(ephemeral=True)

    if not cible.isdigit():
        await interaction.followup.send("❌ L'ID de la cible est invalide.", ephemeral=True)
        return

    try:
        try:
            destinataire = await client.fetch_channel(int(cible))
        except (discord.NotFound, discord.Forbidden):
            destinataire = await client.fetch_user(int(cible))

        kwargs = {}
        if texte:
            kwargs['content'] = texte
        if fichier:
            kwargs['file'] = await fichier.to_file()

        if message_id and message_id.isdigit():
            msg_cible = await destinataire.fetch_message(int(message_id))
            await msg_cible.reply(**kwargs)
        else:
            await destinataire.send(**kwargs)

        await interaction.followup.send("✅ Message envoyé avec succès !", ephemeral=True)
    except Exception as e:
        print(f"[dire] erreur : {e}", flush=True)
        await interaction.followup.send(
            "❌ Erreur : ID invalide, DMs fermés, ou permissions manquantes.", ephemeral=True
        )


# ==========================================
# 4. COMMANDE /settings (interface visible uniquement par celui qui l'ouvre)
# ==========================================
def build_settings_embed(cfg: dict) -> discord.Embed:
    types = []
    if cfg["videos"]:
        types.append("🎥 Vidéos")
    if cfg["photos"]:
        types.append("🖼️ Photos")
    embed = discord.Embed(
        title="⚙️ Réglages TsahalTok",
        description="Ces réglages s'appliquent à tout le serveur.",
        color=0x2ECC71 if cfg["enabled"] else 0xE74C3C,
    )
    embed.add_field(
        name="État du bot",
        value="🟢 Activé" if cfg["enabled"] else "🔴 Désactivé",
        inline=False,
    )
    embed.add_field(
        name="Liens TikTok corrigés",
        value=" + ".join(types) if types else "Aucun",
        inline=False,
    )
    return embed


class SettingsView(discord.ui.View):
    def __init__(self, guild_id: int, user_id: int):
        super().__init__(timeout=300)
        self.guild_id = guild_id
        self.user_id = user_id
        self.sync_components()

    def sync_components(self):
        cfg = get_settings(self.guild_id)
        self.toggle_bot.label = "Désactiver le bot" if cfg["enabled"] else "Activer le bot"
        self.toggle_bot.style = (
            discord.ButtonStyle.danger if cfg["enabled"] else discord.ButtonStyle.success
        )
        self.types_select.options = [
            discord.SelectOption(label="Vidéos", value="videos", emoji="🎥", default=cfg["videos"]),
            discord.SelectOption(label="Photos", value="photos", emoji="🖼️", default=cfg["photos"]),
        ]

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.user_id:
            await interaction.response.send_message(
                "❌ Cette interface n'est pas à toi.", ephemeral=True
            )
            return False
        return True

    @discord.ui.button(label="Désactiver le bot", style=discord.ButtonStyle.danger)
    async def toggle_bot(self, interaction: discord.Interaction, button: discord.ui.Button):
        cfg = get_settings(self.guild_id)
        cfg["enabled"] = not cfg["enabled"]
        save_settings()
        self.sync_components()
        await interaction.response.edit_message(embed=build_settings_embed(cfg), view=self)

    @discord.ui.select(
        placeholder="Types de liens à corriger",
        min_values=1,
        max_values=2,
        options=[
            discord.SelectOption(label="Vidéos", value="videos", emoji="🎥"),
            discord.SelectOption(label="Photos", value="photos", emoji="🖼️"),
        ],
    )
    async def types_select(self, interaction: discord.Interaction, select: discord.ui.Select):
        cfg = get_settings(self.guild_id)
        cfg["videos"] = "videos" in select.values
        cfg["photos"] = "photos" in select.values
        save_settings()
        self.sync_components()
        await interaction.response.edit_message(embed=build_settings_embed(cfg), view=self)


@app_commands.allowed_installs(guilds=True, users=False)
@app_commands.allowed_contexts(guilds=True, dms=False, private_channels=False)
@app_commands.default_permissions(manage_guild=True)
@tree.command(name="settings", description="Régler le bot (activer/désactiver, vidéos, photos)")
async def settings(interaction: discord.Interaction):
    is_owner = interaction.user.id == OWNER_ID
    if not is_owner and not interaction.user.guild_permissions.manage_guild:
        await interaction.response.send_message(
            "❌ Il faut la permission « Gérer le serveur » pour changer les réglages.",
            ephemeral=True,
        )
        return

    cfg = get_settings(interaction.guild.id)
    view = SettingsView(interaction.guild.id, interaction.user.id)
    await interaction.response.send_message(
        embed=build_settings_embed(cfg), view=view, ephemeral=True
    )


# ==========================================
# 5. ÉVÉNEMENTS DU BOT
# ==========================================
@client.event
async def on_ready():
    global http_session
    http_session = aiohttp.ClientSession()
    await client.change_presence(
        activity=discord.Activity(
            type=discord.ActivityType.playing,
            name="Shabbat shalom 🇮🇱🇮🇱🇮🇱"
        )
    )
    try:
        synced = await tree.sync()
        print(f"✅ {len(synced)} commande(s) slash synchronisée(s)", flush=True)
    except Exception as e:
        print(f"❌ Erreur de synchronisation des commandes : {e}", flush=True)
    print(f'✅ Bot TsahalTok connecté : {client.user}', flush=True)

@client.event
async def on_message(message):
    if message.author.bot:
        return

    tiktok_match = TIKTOK_REGEX.search(message.content)
    if not tiktok_match:
        return

    cfg = get_settings(message.guild.id if message.guild else None)
    if not cfg["enabled"]:
        return

    original_url = tiktok_match.group(0)
    resolved_url = await resolve_tiktok_url(original_url)

    if 'tiktok.com' not in resolved_url:
        # Résolution impossible (lien court qui n'a pas abouti) : rien à corriger.
        print(f"[TikTok] lien ignoré, URL non résolue : {resolved_url}", flush=True)
        return

    # TikTok ajoute des paramètres de suivi (?_r=1&_t=...) à l'URL résolue.
    # On les retire : ils alourdissent le lien et peuvent gêner l'aperçu.
    resolved_url = urlparse(resolved_url)._replace(query='', fragment='').geturl()

    is_photo = '/photo/' in resolved_url
    if is_photo and not cfg["photos"]:
        return
    if not is_photo and not cfg["videos"]:
        return

    if is_photo:
        fixed_url = swap_domain(resolved_url, 'tiktok.com', 'tnktok.com')
        label = "🖼️ Voici les photos :"
    else:
        fixed_url = swap_domain(resolved_url, 'tiktok.com', 'kktiktok.com')
        label = "🎥 Voici la vidéo :"

    await reply_with_retry(message, content=f"{label}\n{fixed_url}")
    await suppress_original_embed(message)

# ==========================================
# 6. DÉMARRAGE
# ==========================================
keep_alive()

token = os.environ.get('DISCORD_TOKEN')
if token:
    client.run(token)
