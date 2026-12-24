import os
import asyncio
import logging
import shutil
import tempfile
from urllib.parse import urlparse

import imageio_ffmpeg
import yt_dlp
from dotenv import load_dotenv
from telegram import BotCommand, Update
from telegram.ext import Application, CommandHandler, MessageHandler, filters, ContextTypes
from google import genai
from google.genai import types

# Load environment variables from .env
load_dotenv()
TELEGRAM_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
GEMINI_KEY = os.getenv("GEMINI_API_KEY")

# Initialize Gemini Client
ai_client = genai.Client(api_key=GEMINI_KEY)

# Enable logging
logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO
)

MIME_MAP = {
    "ogg": "audio/ogg",
    "oga": "audio/ogg",
    "mp3": "audio/mp3",
    "m4a": "audio/mp4",
    "wav": "audio/wav",
    "flac": "audio/flac",
    "aac": "audio/aac",
    "webm": "audio/webm",
}

YOUTUBE_HOSTS = {
    "youtube.com",
    "www.youtube.com",
    "m.youtube.com",
    "music.youtube.com",
    "youtu.be",
    "www.youtu.be",
    "youtube-nocookie.com",
    "www.youtube-nocookie.com",
}

def normalize_youtube_url(url: str) -> str:
    url = url.strip()
    if url.startswith("<") and url.endswith(">"):
        url = url[1:-1].strip()
    return url

def is_youtube_url(url: str) -> bool:
    try:
        url = normalize_youtube_url(url)
        parsed = urlparse(url)
        hostname = parsed.hostname
    except ValueError:
        return False

    return parsed.scheme in {"http", "https"} and hostname in YOUTUBE_HOSTS

def youtube_to_audio(url: str, output_dir: str | None = None) -> str:
    """Download a YouTube URL and convert it to an MP3 file."""
    url = normalize_youtube_url(url)
    if not is_youtube_url(url):
        raise ValueError("Please provide a valid YouTube URL.")

    created_output_dir = output_dir is None
    output_dir = output_dir or tempfile.mkdtemp(prefix="youtube_audio_")
    os.makedirs(output_dir, exist_ok=True)
    cookie_file = None

    ydl_options = {
        "format": "bestaudio/best",
        "outtmpl": os.path.join(output_dir, "%(id)s.%(ext)s"),
        "noplaylist": True,
        "ffmpeg_location": imageio_ffmpeg.get_ffmpeg_exe(),
        "remote_components": ["ejs:github"],
        "postprocessors": [{
            "key": "FFmpegExtractAudio",
            "preferredcodec": "mp3",
            "preferredquality": "192",
        }],
    }

    cookie_path = os.getenv("YOUTUBE_COOKIES_FILE")
    cookie_data = os.getenv("YOUTUBE_COOKIES")
    if cookie_path:
        if not os.path.isfile(cookie_path):
            raise FileNotFoundError("YOUTUBE_COOKIES_FILE does not point to a valid file.")
        ydl_options["cookiefile"] = cookie_path
    elif cookie_data:
        cookie_file = tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            prefix="youtube_cookies_",
            suffix=".txt",
            delete=False,
        )
        cookie_file.write(cookie_data.replace("\\n", "\n"))
        cookie_file.close()
        ydl_options["cookiefile"] = cookie_file.name

    try:
        with yt_dlp.YoutubeDL(ydl_options) as ydl:
            info = ydl.extract_info(url, download=True)
            output_path = os.path.splitext(ydl.prepare_filename(info))[0] + ".mp3"

        if not os.path.isfile(output_path):
            raise RuntimeError("The YouTube audio conversion did not produce a file.")
    except Exception:
        if created_output_dir:
            shutil.rmtree(output_dir, ignore_errors=True)
        raise
    finally:
        if cookie_file and os.path.exists(cookie_file.name):
            os.remove(cookie_file.name)

    return output_path

async def set_command_menu(application: Application):
    await application.bot.set_my_commands([
        BotCommand("start", "Start the bot"),
        BotCommand("youtube", "Convert a YouTube link to MP3"),
        BotCommand("about", "About GetLyrics"),
    ])

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    welcome_text = (
        "👋 Send me any voice message, song, or audio file!\n\n"
        "I will detect the language (including Amharic / አማርኛ, English, Arabic, and more) "
        "and send back the full lyrics or transcription.\n\n"
        "Use /youtube <YouTube URL> to download and convert a video to MP3."
    )
    await update.message.reply_text(welcome_text)

async def about(update: Update, context: ContextTypes.DEFAULT_TYPE):
    about_text = (
        "ℹ️ About GetLyrics Bot\n\n"
        "Developed by Bizuneh Sode to help choirs and worship teams transcribe lyrics quickly "
        "and to improve accessibility for Deaf and hard-of-hearing people."
    )
    await update.message.reply_text(about_text)

async def handle_youtube(update: Update, context: ContextTypes.DEFAULT_TYPE):
    message = update.message
    if not context.args:
        await message.reply_text("Usage: /youtube <YouTube URL>")
        return

    url = context.args[0]
    status_msg = await message.reply_text("🎬 Downloading and converting YouTube audio...")
    local_path = None

    try:
        local_path = await asyncio.to_thread(youtube_to_audio, url)
        await message.reply_audio(audio=local_path, caption="🎵 YouTube audio (MP3)")
        await status_msg.delete()
    except Exception as e:
        logging.error(f"Error converting YouTube audio: {e}")
        error = str(e)
        if "not a bot" in error.lower() or "sign in" in error.lower():
            await status_msg.edit_text(
                "❌ YouTube blocked this server's IP. "
                "Configure YOUTUBE_COOKIES or YOUTUBE_COOKIES_FILE on the deployment."
            )
        else:
            await status_msg.edit_text(f"❌ Error: {error[:300]}")
    finally:
        if local_path and os.path.exists(local_path):
            temp_dir = os.path.dirname(local_path)
            os.remove(local_path)
            try:
                os.rmdir(temp_dir)
            except OSError:
                pass

async def handle_audio(update: Update, context: ContextTypes.DEFAULT_TYPE):
    message = update.message

    if message.voice:
        file_obj = await message.voice.get_file()
        ext = "ogg"
    elif message.audio:
        file_obj = await message.audio.get_file()
        ext = message.audio.file_name.split(".")[-1].lower() if message.audio.file_name else "mp3"
    elif message.document and message.document.mime_type and message.document.mime_type.startswith("audio/"):
        file_obj = await message.document.get_file()
        ext = message.document.file_name.split(".")[-1].lower() if message.document.file_name else "mp3"
    else:
        await message.reply_text("Please send a valid voice note or audio file.")
        return

    if file_obj.file_size and file_obj.file_size > 20 * 1024 * 1024:
        await message.reply_text("⚠️ File is too large! Please send an audio file under 20 MB.")
        return

    status_msg = await message.reply_text("🎧 Listening and transcribing... please wait.")
    local_path = f"temp_{message.message_id}.{ext}"
    mime_type = MIME_MAP.get(ext, "audio/mp3")

    try:
        # 1. Download audio from Telegram
        await file_obj.download_to_drive(local_path)

        # 2. Upload audio to Gemini File API with explicit MIME type
        uploaded_audio = ai_client.files.upload(
            file=local_path,
            config=types.UploadFileConfig(mime_type=mime_type)
        )

        # 3. Anti-looping prompt for long worship/chorus songs in Amharic & other languages
        prompt = (
            "Listen carefully to this entire audio track from start to finish. "
            "Detect the spoken or sung language(s) automatically (such as Amharic, English, etc.). "
            "Transcribe the exact words or song lyrics in their native script (use accurate Ge'ez script for Amharic). "
            "IMPORTANT FORMATTING RULES:\n"
            "1. Organize song lyrics cleanly into stanzas (e.g., Verse, Chorus, Bridge).\n"
            "2. If a chorus or worship line is chanted repeatedly many times in a row, write the line 2 to 4 times followed by '(x...)' instead of repeating the same line dozens of times.\n"
            "3. Never get stuck repeating a phrase—move forward chronologically through the whole song until the end.\n"
            "4. Do not translate unless asked—only provide the clean transcription/lyrics."
        )

        response = ai_client.models.generate_content(
            model="gemini-3.6-flash",
            contents=[uploaded_audio, prompt],
            config=types.GenerateContentConfig(
                temperature=0.2,
            ),
        )

        # Clean up uploaded file from Gemini servers
        ai_client.files.delete(name=uploaded_audio.name)

        transcription = response.text or "Could not extract any speech or lyrics from this audio."

        # 4. Reply (splitting if longer than Telegram's 4096-character limit)
        await status_msg.delete()
        if len(transcription) <= 4000:
            await message.reply_text(transcription)
        else:
            for i in range(0, len(transcription), 4000):
                await message.reply_text(transcription[i : i + 4000])

    except Exception as e:
        logging.error(f"Error processing audio: {e}")
        await status_msg.edit_text(f"❌ Error: {str(e)[:300]}")

    finally:
        if os.path.exists(local_path):
            os.remove(local_path)

def main():
    app = Application.builder().token(TELEGRAM_TOKEN).post_init(set_command_menu).build()

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("about", about))
    app.add_handler(CommandHandler("youtube", handle_youtube))
    app.add_handler(MessageHandler(filters.VOICE | filters.AUDIO | filters.Document.AUDIO, handle_audio))

    webhook_url = os.getenv("RENDER_EXTERNAL_URL")
    if webhook_url:
        port = int(os.environ.get("PORT", 10000))
        print(f"Starting webhook on port {port}...", flush=True)
        app.run_webhook(
            listen="0.0.0.0",
            port=port,
            url_path=TELEGRAM_TOKEN,
            webhook_url=f"{webhook_url}/{TELEGRAM_TOKEN}",
        )
    else:
        print("Bot is running locally via polling... Press Ctrl+C to stop.", flush=True)
        app.run_polling()

if __name__ == "__main__":
    main()