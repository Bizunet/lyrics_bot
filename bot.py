import os
import logging
from dotenv import load_dotenv
from telegram import BotCommand, MenuButtonCommands, Update
from telegram.ext import (
    Application,
    CommandHandler,
    MessageHandler,
    filters,
    ContextTypes,
)
from google import genai
from google.genai import types

# Load environment variables from .env
load_dotenv()
TELEGRAM_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
GEMINI_KEY = os.getenv("GEMINI_API_KEY")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")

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
    "mp3": "audio/mpeg",
    "m4a": "audio/mp4",
    "wav": "audio/wav",
    "flac": "audio/flac",
    "aac": "audio/aac",
    "webm": "audio/webm",
}

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    welcome_text = (
        "👋 Send me any voice message, song, or audio file!\n\n"
        "I will detect the language (including Amharic / አማርኛ, English, Arabic, and more) "
        "and send back the full lyrics or transcription."
    )
    await update.message.reply_text(welcome_text)

async def help_menu(update: Update, context: ContextTypes.DEFAULT_TYPE):
    help_text = (
        "🎵 Send a voice note, song, or audio file and I’ll transcribe it.\n"
        "Supported formats include MP3, M4A, WAV, OGG, FLAC, AAC, and WEBM. "
        "Files must be under 20 MB.\n\n"
        "Use “🔄 Start again” to see the welcome message, or /start at any time."
    )
    await update.message.reply_text(help_text)

async def about_menu(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "GetLyrics was developed by Bizuneh Sode to help choirs and teams work with "
        "sermon and song transcriptions. It aims to make spoken and sung content more "
        "accessible to Deaf and hard-of-hearing people, with support for languages "
        "including Amharic."
    )

async def handle_audio(update: Update, context: ContextTypes.DEFAULT_TYPE):
    message = update.message
    uploaded_audio = None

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
    mime_type = MIME_MAP.get(ext, "audio/mpeg")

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
            model=GEMINI_MODEL,
            contents=[uploaded_audio, prompt],
            config=types.GenerateContentConfig(
                temperature=0.2,
            ),
        )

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
        if uploaded_audio is not None:
            try:
                ai_client.files.delete(name=uploaded_audio.name)
            except Exception as cleanup_error:
                logging.warning(f"Could not delete uploaded Gemini file: {cleanup_error}")
        if os.path.exists(local_path):
            os.remove(local_path)

async def configure_bot_menu(application: Application):
    await application.bot.set_my_commands(
        [
            BotCommand("start", "Start or restart the bot"),
            BotCommand("help", "How to use the bot"),
            BotCommand("about", "About this bot"),
        ]
    )
    await application.bot.set_chat_menu_button(menu_button=MenuButtonCommands())

def main():
    if not TELEGRAM_TOKEN:
        raise RuntimeError("TELEGRAM_BOT_TOKEN is missing from .env")
    if not GEMINI_KEY:
        raise RuntimeError("GEMINI_API_KEY is missing from .env")

    app = (
        Application.builder()
        .token(TELEGRAM_TOKEN)
        .post_init(configure_bot_menu)
        .build()
    )

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("help", help_menu))
    app.add_handler(CommandHandler("about", about_menu))
    app.add_handler(MessageHandler(filters.VOICE | filters.AUDIO | filters.Document.AUDIO, handle_audio))

    print("Bot is running... Press Ctrl+C to stop.")
    app.run_polling()

if __name__ == "__main__":
    main()