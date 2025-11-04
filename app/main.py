import os
import sys
from pathlib import Path

sys.path.append(str(Path(__file__).parent.parent))

from telegram.ext import Updater
from app.handlers import setup_handlers
from app.docx_utils import load_foundations_from_docx

from .config import settings


def main():
    # загрузим данные о фундаментах (если есть файл)
    foundations_path = os.getenv("FOUNDATIONS_DOCX_PATH", "./data/ИИ таблицы, фундаменты.docx")
    if os.path.exists(foundations_path):
        try:
            load_foundations_from_docx(foundations_path)
            print("Foundations loaded.")
        except Exception as e:
            print("Не удалось загрузить таблицы фундаментов:", e)
    # стартуем бота
    updater = Updater(settings.TELEGRAM_TOKEN, use_context=True)
    dp = updater.dispatcher
    setup_handlers(dp)
    updater.start_polling()
    print("Bot started")
    updater.idle()

if __name__ == "__main__":
    main()
