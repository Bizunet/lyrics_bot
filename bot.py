def main():
    app = Application.builder().token(TELEGRAM_TOKEN).build()

    app.add_handler(CommandHandler("start", start))
    app.add_handler(MessageHandler(filters.VOICE | filters.AUDIO | filters.Document.AUDIO, handle_audio))

    webhook_url = os.getenv("RENDER_EXTERNAL_URL")
    if webhook_url:
        port = int(os.environ.get("PORT", 10000))
        print(f"Starting webhook on port {port}...")
        app.run_webhook(
            listen="0.0.0.0",
            port=port,
            url_path=TELEGRAM_TOKEN,
            webhook_url=f"{webhook_url}/{TELEGRAM_TOKEN}",
        )
    else:
        print("Bot is running locally via polling... Press Ctrl+C to stop.")
        app.run_polling()