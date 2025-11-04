import os
from telegram import ReplyKeyboardMarkup, InputMediaDocument
from telegram.ext import CommandHandler, MessageHandler, Filters, CallbackContext
from .messages import *
from .db import SessionLocal
from .models import User, UserTZ, Foundation
from .files import save_uploaded_file, make_output_filename
from .docx_utils import extract_fields_from_docx, fill_template, append_recommendation_to_docx, load_foundations_from_docx
from .recommend_client import get_recommendation

TEMPLATE_PATH = os.getenv("TEMPLATE_PATH", "app/data/Шаблон ТЗ на ИГИ (2).docx")
FOUNDATIONS_DOCX_PATH = os.getenv("FOUNDATIONS_DOCX_PATH", "app/data/ИИ таблицы, фундаменты.docx")

def start(update, context: CallbackContext):
    chat_id = update.effective_user.id
    session = SessionLocal()
    user = session.query(User).filter(User.chat_id == chat_id).first()
    if not user:
        # предложить зарегистрироваться
        session.close()
        update.message.reply_text(START)
        update.message.reply_text(ASK_REGISTER)
        return
    # у пользователя есть аккаунт
    kb = ReplyKeyboardMarkup([["Добавить ТЗ"], ["Список готовых ТЗ"]], resize_keyboard=True)
    update.message.reply_text("Авторизация успешна. Выберите действие:", reply_markup=kb)
    session.close()

def register_user(update, context: CallbackContext):
    chat_id = update.effective_user.id
    full_name = update.message.text.strip()
    session = SessionLocal()
    user = session.query(User).filter(User.chat_id == chat_id).first()
    if not user:
        user = User(chat_id=chat_id, full_name=full_name)
        session.add(user)
    else:
        user.full_name = full_name
    session.commit()
    session.close()
    kb = ReplyKeyboardMarkup([["Добавить ТЗ"], ["Список готовых ТЗ"]], resize_keyboard=True)
    update.message.reply_text(REG_OK, reply_markup=kb)

def text_command_handler(update, context: CallbackContext):
    text = update.message.text.strip()
    if text == "Добавить ТЗ":
        update.message.reply_text("Пришлите .docx файл с ТЗ.")
        return
    if text == "Список готовых ТЗ":
        chat_id = update.effective_user.id
        session = SessionLocal()
        user = session.query(User).filter(User.chat_id == chat_id).first()
        if not user:
            update.message.reply_text("Сначала зарегистрируйтесь.")
            session.close()
            return
        tzs = session.query(UserTZ).filter(UserTZ.user_id == user.id).order_by(UserTZ.created_at.desc()).all()
        if not tzs:
            update.message.reply_text(NO_TZ_FOUND)
            session.close()
            return
        # Высылаем список и отправляем документ при выборе имени — упрощённо: отправим все как документы
        for tz in tzs:
            try:
                update.message.reply_document(open(tz.file_path, "rb"), filename=os.path.basename(tz.file_path))
            except Exception as e:
                update.message.reply_text(f"Не удалось отправить файл {tz.title}: {e}")
        session.close()
        return
    # Если сообщение — ФИО при регистрации
    session = SessionLocal()
    user = session.query(User).filter(User.chat_id == update.effective_user.id).first()
    session.close()
    if not user:
        register_user(update, context)
        return

def doc_handler(update, context: CallbackContext):
    # Проверяем документ .docx
    doc = update.message.document
    if not doc:
        update.message.reply_text(INVALID_FILE)
        return
    fname = doc.file_name or "file.docx"
    if not fname.lower().endswith(".docx"):
        update.message.reply_text(INVALID_FILE)
        return
    # Скачиваем файл
    file_obj = doc.get_file()
    bio = file_obj.download_as_bytearray()
    chat_id = update.effective_user.id
    # сохраним файл
    try:
        saved_path = save_uploaded_file(chat_id, fname, bio)
    except Exception as e:
        update.message.reply_text(ERROR_GENERIC.format(err=str(e)))
        return
    update.message.reply_text(PROCESSING_DOC)
    # извлечь поля
    try:
        fields, missing = extract_fields_from_docx(saved_path)
    except Exception as e:
        update.message.reply_text(ERROR_GENERIC.format(err=str(e)))
        return
    if missing:
        # перевод ключей в читаемые названия
        readable = {
            "object":"Объект строительства",
            "location":"Местоположение",
            "climatology":"Климатология",
            "special_conditions":"Особые условия строительства",
            "water_level":"Уровень воды",
            "soil_moisture":"Влажность почвы",
            "bearing_capacity":"Несущая способность",
            "frost_depth":"Глубина промерзания",
            "gw_level":"Уровень грунтовых вод"
        }
        fields_list_text = "\n".join([f"- {readable.get(k,k)}" for k in missing])
        update.message.reply_text(MISSING_FIELDS.format(fields=fields_list_text))
        return
    # подготовим контекст для шаблона
    context_doc = {
        "object": fields.get("object",""),
        "location": fields.get("location",""),
        "climatology": fields.get("climatology",""),
        "special_conditions": fields.get("special_conditions",""),
        "water_level": fields.get("water_level",""),
        "soil_moisture": fields.get("soil_moisture",""),
        "bearing_capacity": fields.get("bearing_capacity",""),
        "frost_depth": fields.get("frost_depth",""),
        "gw_level": fields.get("gw_level",""),
        "user_id": chat_id
    }
    # заполним шаблон
    try:
        out_path = make_output_filename(chat_id, title="filled_tz")
        filled = fill_template(TEMPLATE_PATH, context_doc, out_path=out_path)
    except Exception as e:
        update.message.reply_text(ERROR_GENERIC.format(err="Ошибка при заполнении шаблона: "+str(e)))
        return
    # вызов REST для рекомендации
    payload = {
        "water_level": fields.get("water_level"),
        "soil_moisture": fields.get("soil_moisture"),
        "bearing_capacity": fields.get("bearing_capacity"),
        "frost_depth": fields.get("frost_depth"),
        "gw_level": fields.get("gw_level")
    }
    ok, resp = get_recommendation(payload)
    if not ok or not resp:
        update.message.reply_text(RECOMMENDATION_ERROR.format(reason=resp))
        # но сохраним сформированный документ даже без рекомендации
        save_to_db(update.effective_user.id, filled, title=f"ТЗ_{os.path.basename(filled)}")
        return
    foundation_name = resp
    # добавим рекомендацию в документ
    try:
        append_recommendation_to_docx(filled, foundation_name)
    except Exception as e:
        update.message.reply_text(ERROR_GENERIC.format(err="Ошибка при добавлении рекомендации: "+str(e)))
        save_to_db(update.effective_user.id, filled, title=f"ТЗ_{os.path.basename(filled)}")
        return
    # найдем описание фундамента в БД
    session = SessionLocal()
    foundation = session.query(Foundation).filter(Foundation.name.ilike(f"%{foundation_name}%")).first()
    if foundation:
        desc = foundation.description or "Описание отсутствует."
    else:
        desc = "Информация о данном типе фундамента не найдена в локальной базе."
    # сохранение в БД
    save_to_db(update.effective_user.id, filled, title=f"ТЗ_{foundation_name}")
    # отправим результат пользователю
    update.message.reply_text(RECOMMENDATION_OK.format(foundation=foundation_name), parse_mode="Markdown")
    update.message.reply_text(desc)
    try:
        update.message.reply_document(open(filled, "rb"))
    except Exception as e:
        update.message.reply_text("Не удалось отправить файл: "+str(e))
    session.close()

def save_to_db(chat_id, file_path, title=None):
    session = SessionLocal()
    user = session.query(User).filter(User.chat_id == chat_id).first()
    if not user:
        # создаём минимальный профиль
        user = User(chat_id=chat_id, full_name=None)
        session.add(user)
        session.commit()
    if not title:
        title = f"ТЗ_{os.path.basename(file_path)}"
    tz = UserTZ(user_id=user.id, title=title, file_path=file_path)
    session.add(tz)
    session.commit()
    session.close()

def setup_handlers(dispatcher):
    dispatcher.add_handler(CommandHandler("start", start))
    # общий текстовый handler
    dispatcher.add_handler(MessageHandler(Filters.document, doc_handler))
    dispatcher.add_handler(MessageHandler(Filters.text & (~Filters.command), text_command_handler))
