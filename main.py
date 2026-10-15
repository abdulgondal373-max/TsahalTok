import discord
from discord import app_commands
import re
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
@tree.command(name="dire", description="Envoie un message avec le bot (réservé au propriétaire)")
@app_commands.describe(
    cible="ID du salon ou de l'utilisateur à qui envoyer le message",
    texte="Le message à envoyer (optionnel si un fichier est joint)",
    message_id="ID du message auquel répondre (optionnel)",
    fichier="Fichier à joindre (optionnel)"
)
async def dire(
    interaction: discord.Interaction,
    cible: str,
    texte: str = None,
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
# 4. ÉVÉNEMENTS DU BOT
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

    original_url = tiktok_match.group(0)
    resolved_url = await resolve_tiktok_url(original_url)
    if '/photo/' in resolved_url:
        fixed_url = swap_domain(resolved_url, 'tiktok.com', 'tnktok.com')
    else:
        fixed_url = swap_domain(resolved_url, 'tiktok.com', 'kktiktok.com')

    await reply_with_retry(message, content=f"🎥 Voici la vidéo :\n{fixed_url}")
    await suppress_original_embed(message)

# ==========================================
# 5. DÉMARRAGE
# ==========================================
keep_alive()

token = os.environ.get('DISCORD_TOKEN')
if token:
    client.run(token)
