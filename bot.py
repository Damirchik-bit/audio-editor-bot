import logging
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import Application, CommandHandler, MessageHandler, filters, ContextTypes, ConversationHandler, CallbackQueryHandler
from mutagen.mp3 import MP3
from mutagen.id3 import ID3, TIT2, TPE1, APIC
import os
import sqlite3
from datetime import datetime
import asyncio

import config

# Настройка логирования
logging.basicConfig(format='%(asctime)s - %(name)s - %(levelname)s - %(message)s', level=logging.INFO)
logger = logging.getLogger(__name__)

# Состояния для диалога
NAME, ARTIST, PHOTO = range(3)

# Проверка подписки (по умолчанию выключена)
CHECK_SUB = False

# База данных
def init_db():
    conn = sqlite3.connect('users.db')
    c = conn.cursor()
    c.execute('''CREATE TABLE IF NOT EXISTS users
                 (user_id INTEGER PRIMARY KEY, 
                  username TEXT,
                  first_name TEXT,
                  joined_date TEXT)''')
    conn.commit()
    conn.close()

def add_user(user_id, username, first_name):
    conn = sqlite3.connect('users.db')
    c = conn.cursor()
    try:
        c.execute("INSERT INTO users VALUES (?, ?, ?, ?)",
                  (user_id, username, first_name, datetime.now().strftime("%Y-%m-%d %H:%M:%S")))
        conn.commit()
    except:
        pass
    conn.close()

def get_users_count():
    conn = sqlite3.connect('users.db')
    c = conn.cursor()
    c.execute("SELECT COUNT(*) FROM users")
    total = c.fetchone()[0]
    c.execute("SELECT COUNT(*) FROM users WHERE date(joined_date) = date('now')")
    today = c.fetchone()[0]
    conn.close()
    return total, today

def get_all_users():
    conn = sqlite3.connect('users.db')
    c = conn.cursor()
    c.execute("SELECT user_id FROM users")
    users = [row[0] for row in c.fetchall()]
    conn.close()
    return users

# Проверка подписки
async def check_subscription(user_id, context):
    if not CHECK_SUB:
        return True
    try:
        member = await context.bot.get_chat_member(chat_id=config.CHANNEL_USERNAME, user_id=user_id)
        return member.status in ['member', 'administrator', 'creator']
    except:
        return False

# Команда /start
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    add_user(user.id, user.username, user.first_name)
    
    if not await check_subscription(user.id, context):
        keyboard = [[InlineKeyboardButton("📢 Подписаться", url=config.CHANNEL_LINK)]]
        reply_markup = InlineKeyboardMarkup(keyboard)
        await update.message.reply_text(
            "❗️Для использования бота нужно подписаться на канал:",
            reply_markup=reply_markup
        )
        return
    
    await update.message.reply_text(
        "👋 *Привет!* Отправь мне *аудио* для редактирования.",
        parse_mode='Markdown'
    )

# Получение аудио
async def handle_audio(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    
    if not await check_subscription(user.id, context):
        keyboard = [[InlineKeyboardButton("📢 Подписаться", url=config.CHANNEL_LINK)]]
        reply_markup = InlineKeyboardMarkup(keyboard)
        await update.message.reply_text("❗️Нужна подписка на канал!", reply_markup=reply_markup)
        return
    
    # Скачиваем аудио
    file = await update.message.audio.get_file()
    file_path = f"temp_{user.id}.mp3"
    await file.download_to_drive(file_path)
    
    context.user_data['audio_path'] = file_path
    
    await update.message.reply_text(
        " ℹ️*Введите название музыки:*",
        parse_mode='Markdown'
    )
    return NAME

# Получение названия
async def get_name(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data['title'] = update.message.text
    
    await update.message.reply_text(
        " ℹ️*Введите имя исполнителя:*",
        parse_mode='Markdown'
    )
    return ARTIST

# Получение исполнителя
async def get_artist(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data['artist'] = update.message.text
    
    await update.message.reply_text(
        " ℹ️*Отправьте фотографию для обложки:*",
        parse_mode='Markdown'
    )
    return PHOTO

# Получение фото и финальная обработка
async def get_photo(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    
    # Скачиваем фото
    photo_file = await update.message.photo[-1].get_file()
    photo_path = f"photo_{user.id}.jpg"
    await photo_file.download_to_drive(photo_path)
    
    # Читаем фото
    with open(photo_path, 'rb') as f:
        photo_data = f.read()
    
    # Редактируем аудио
    audio_path = context.user_data['audio_path']
    
    try:
        audio = MP3(audio_path, ID3=ID3)
        
        # Добавляем теги если их нет
        try:
            audio.add_tags()
        except:
            pass
        
        # Меняем название и исполнителя
        audio['TIT2'] = TIT2(encoding=3, text=context.user_data['title'])
        audio['TPE1'] = TPE1(encoding=3, text=context.user_data['artist'])
        
        # Удаляем старые обложки
        audio.delall("APIC")
        
        # Добавляем новую обложку
        audio['APIC'] = APIC(
            encoding=3,
            mime='image/jpeg',
            type=3,
            desc='Cover',
            data=photo_data
        )
        
        audio.save()
        
        # Отправляем готовый файл
        with open(audio_path, 'rb') as f:
            await update.message.reply_audio(
                audio=f,
                title=context.user_data['title'],
                performer=context.user_data['artist'],
                caption=f"*{context.user_data['title']}* - _{context.user_data['artist']}_",
                parse_mode='Markdown'
            )
        
    except Exception as e:
        await update.message.reply_text(f"❌ Ошибка: {str(e)}")
    
    # Удаляем временные файлы
    try:
        os.remove(audio_path)
        os.remove(photo_path)
    except:
        pass
    
    # Очищаем данные
    context.user_data.clear()
    
    return ConversationHandler.END

# Отмена
async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("❌ Отменено")
    return ConversationHandler.END

# Панель администратора
async def admin_panel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    global CHECK_SUB
    
    if update.effective_user.id != config.ADMIN_ID:
        await update.message.reply_text("⛔️ Ты не админ")
        return
    
    keyboard = [
        [InlineKeyboardButton("📊 Статистика", callback_data='stats')],
        [InlineKeyboardButton(f"🔓 Проверка подписки: {'✅ ВКЛ' if CHECK_SUB else '❌ ВЫКЛ'}", callback_data='toggle_sub')],
        [InlineKeyboardButton("📢 Рассылка", callback_data='mailing')],
    ]
    reply_markup = InlineKeyboardMarkup(keyboard)
    
    await update.message.reply_text("⚙️ *Панель администратора*", parse_mode='Markdown', reply_markup=reply_markup)

# Обработка кнопок админа
async def admin_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    global CHECK_SUB
    
    query = update.callback_query
    await query.answer()
    
    if query.from_user.id != config.ADMIN_ID:
        await query.edit_message_text("⛔️ Не для тебя")
        return
    
    if query.data == 'stats':
        total, today = get_users_count()
        await query.edit_message_text(
            f"📊 *Статистика*\n\n"
            f"👥 Всего пользователей: *{total}*\n"
            f"🆕 Новых сегодня: *{today}*",
            parse_mode='Markdown'
        )
    
    elif query.data == 'toggle_sub':
        CHECK_SUB = not CHECK_SUB
        status = "ВКЛЮЧЕНА" if CHECK_SUB else "ВЫКЛЮЧЕНА"
        await query.edit_message_text(f"✅ Проверка подписки {status}")
    
    elif query.data == 'mailing':
        context.user_data['mailing'] = True
        await query.edit_message_text(
            "📝 Отправь текст для рассылки\n"
            "Или отправь /cancel для отмены"
        )

# Рассылка
async def handle_mailing(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != config.ADMIN_ID:
        return
    
    if not context.user_data.get('mailing'):
        return
    
    text = update.message.text
    await update.message.reply_text("🔄 Начинаю рассылку...")
    
    users = get_all_users()
    success = 0
    failed = 0
    
    for user_id in users:
        try:
            await context.bot.send_message(chat_id=user_id, text=text)
            success += 1
            await asyncio.sleep(0.05)  # Защита от спама
        except:
            failed += 1
    
    await update.message.reply_text(
        f"✅ Рассылка завершена\n"
        f"📨 Отправлено: {success}\n"
        f"❌ Ошибок: {failed}"
    )
    
    context.user_data['mailing'] = False

# Главная функция
def main():
    init_db()
    
    app = Application.builder().token(config.TOKEN).build()
    
    # Диалог редактирования
    conv_handler = ConversationHandler(
        entry_points=[MessageHandler(filters.AUDIO, handle_audio)],
        states={
            NAME: [MessageHandler(filters.TEXT & ~filters.COMMAND, get_name)],
            ARTIST: [MessageHandler(filters.TEXT & ~filters.COMMAND, get_artist)],
            PHOTO: [MessageHandler(filters.PHOTO, get_photo)],
        },
        fallbacks=[CommandHandler('cancel', cancel)]
    )
    
    # Добавляем обработчики
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("admin", admin_panel))
    app.add_handler(conv_handler)
    app.add_handler(CallbackQueryHandler(admin_callback, pattern='^(stats|toggle_sub|mailing)$'))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_mailing))
    
    # Запуск
    print("🤖 Бот запущен...")
    app.run_polling()

if __name__ == '__main__':
    main()