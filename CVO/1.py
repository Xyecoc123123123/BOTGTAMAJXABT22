import logging
import sqlite3
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import Application, CommandHandler, CallbackQueryHandler, MessageHandler, filters, ContextTypes
import os

# Настройка логирования
logging.basicConfig(
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    level=logging.INFO
)
logger = logging.getLogger(__name__)

# Конфигурация
BOT_TOKEN = "8311423507:AAFyQ8MOuHlUK9GuQwuJUzdYFCtGedTbZxo"
ADMIN_PASSWORD = "admin123"

# Инициализация базы данных
def init_db():
    conn = sqlite3.connect('bot_database.db')
    cursor = conn.cursor()
    
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS admins (
            user_id INTEGER PRIMARY KEY,
            username TEXT
        )
    ''')
    
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS channels (
            channel_id TEXT PRIMARY KEY,
            channel_name TEXT,
            channel_link TEXT
        )
    ''')
    
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT,
            description TEXT,
            link TEXT,
            image_path TEXT,
            category TEXT DEFAULT 'general'
        )
    ''')
    
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS item_channels (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            item_id INTEGER,
            channel_id TEXT,
            FOREIGN KEY (item_id) REFERENCES items (id),
            FOREIGN KEY (channel_id) REFERENCES channels (channel_id)
        )
    ''')
    
    conn.commit()
    conn.close()

# Проверка подписки для конкретного предмета
async def check_subscription_for_item(user_id: int, item_id: int, context: ContextTypes.DEFAULT_TYPE) -> bool:
    conn = sqlite3.connect('bot_database.db')
    cursor = conn.cursor()
    
    try:
        cursor.execute('''
            SELECT c.channel_id, c.channel_link 
            FROM channels c 
            JOIN item_channels ic ON c.channel_id = ic.channel_id 
            WHERE ic.item_id = ?
        ''', (item_id,))
        channels = cursor.fetchall()
    except sqlite3.OperationalError:
        channels = []
    finally:
        conn.close()
    
    if not channels:
        return True
    
    not_subscribed = []
    
    for channel_id, channel_link in channels:
        try:
            chat_member = await context.bot.get_chat_member(channel_id, user_id)
            if chat_member.status in ['left', 'kicked']:
                not_subscribed.append((channel_id, channel_link))
        except Exception as e:
            logger.error(f"Ошибка проверки подписки для канала {channel_id}: {e}")
            not_subscribed.append((channel_id, channel_link))
            continue
    
    if not_subscribed:
        context.user_data['not_subscribed_channels'] = not_subscribed
        return False
    
    return True

# Команда старт
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await show_categories(update, context)

# Команда админ-панели
async def admin_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    
    conn = sqlite3.connect('bot_database.db')
    cursor = conn.cursor()
    
    try:
        cursor.execute('SELECT user_id FROM admins WHERE user_id = ?', (user_id,))
        is_admin = cursor.fetchone()
    except sqlite3.OperationalError:
        is_admin = None
    finally:
        conn.close()
    
    if is_admin:
        await admin_panel(update, context)
    else:
        if context.user_data is None:
            context.user_data = {}
        context.user_data['awaiting_admin_password'] = True
        await update.message.reply_text("🔐 Введите пароль для доступа к админ-панели:")

# Показать требование подписки для предмета
async def show_subscription_required(update: Update, context: ContextTypes.DEFAULT_TYPE, item_id: int):
    not_subscribed = context.user_data.get('not_subscribed_channels', [])
    
    if not not_subscribed:
        if update.callback_query:
            await update.callback_query.edit_message_text("❌ Ошибка проверки подписки")
        else:
            await update.message.reply_text("❌ Ошибка проверки подписки")
        return
    
    conn = sqlite3.connect('bot_database.db')
    cursor = conn.cursor()
    cursor.execute('SELECT name FROM items WHERE id = ?', (item_id,))
    item = cursor.fetchone()
    item_name = item[0] if item else "Предмет"
    conn.close()
    
    message_text = f"📢 Для доступа к предмету '{item_name}' необходимо подписаться на следующие каналы:\n\n"
    buttons = []
    
    for channel_id, channel_link in not_subscribed:
        conn = sqlite3.connect('bot_database.db')
        cursor = conn.cursor()
        cursor.execute('SELECT channel_name FROM channels WHERE channel_id = ?', (channel_id,))
        result = cursor.fetchone()
        conn.close()
        
        channel_name = result[0] if result else channel_id
        message_text += f"• {channel_name}\n"
        buttons.append([InlineKeyboardButton(f"📢 {channel_name}", url=channel_link)])
    
    buttons.append([InlineKeyboardButton("✅ Я подписался", callback_data=f"check_item_subscription_{item_id}")])
    buttons.append([InlineKeyboardButton("🔙 Назад к категориям", callback_data="back_to_categories")])
    
    reply_markup = InlineKeyboardMarkup(buttons)
    
    if update.callback_query:
        await update.callback_query.edit_message_text(message_text, reply_markup=reply_markup)
    else:
        await update.message.reply_text(message_text, reply_markup=reply_markup)

# Проверка подписки для конкретного предмета (callback)
async def check_item_subscription_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    
    user_id = query.from_user.id
    item_id = int(query.data.split('_')[3])
    
    if await check_subscription_for_item(user_id, item_id, context):
        await show_item(update, context, item_id)
    else:
        await query.answer("Вы ещё не подписались на все каналы!", show_alert=True)
        await show_subscription_required(update, context, item_id)

# Показать категории предметов
async def show_categories(update: Update, context: ContextTypes.DEFAULT_TYPE):
    conn = sqlite3.connect('bot_database.db')
    cursor = conn.cursor()
    
    try:
        cursor.execute('SELECT DISTINCT category FROM items')
        categories = cursor.fetchall()
    except sqlite3.OperationalError:
        categories = []
    finally:
        conn.close()
    
    if not categories:
        message_text = "❌ В настоящее время нет доступных предметов."
        keyboard = []
    else:
        keyboard = []
        for category_tuple in categories:
            category = category_tuple[0]
            keyboard.append([InlineKeyboardButton(f"📁 {category}", callback_data=f"category_{category}")])
        
        message_text = "📦 Доступные модификации:\n\nВыберите категорию:"
    
    user_id = update.effective_user.id if update.effective_user else update.callback_query.from_user.id
    conn = sqlite3.connect('bot_database.db')
    cursor = conn.cursor()
    cursor.execute('SELECT user_id FROM admins WHERE user_id = ?', (user_id,))
    is_admin = cursor.fetchone()
    conn.close()
    
    if is_admin:
        keyboard.append([InlineKeyboardButton("👨‍💻 Админ панель", callback_data="admin_panel")])
    
    reply_markup = InlineKeyboardMarkup(keyboard) if keyboard else None
    
    if update.callback_query:
        await update.callback_query.edit_message_text(message_text, reply_markup=reply_markup)
    else:
        await update.message.reply_text(message_text, reply_markup=reply_markup)

# Показать предметы в категории
async def show_category_items(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    
    category = query.data.split('_')[1]
    
    conn = sqlite3.connect('bot_database.db')
    cursor = conn.cursor()
    
    try:
        cursor.execute('SELECT id, name, description FROM items WHERE category = ?', (category,))
        items = cursor.fetchall()
    except sqlite3.OperationalError:
        items = []
    finally:
        conn.close()
    
    if not items:
        keyboard = [[InlineKeyboardButton("🔙 Назад к категориям", callback_data="back_to_categories")]]
        reply_markup = InlineKeyboardMarkup(keyboard)
        await query.edit_message_text(f"❌ В категории '{category}' нет предметов.", reply_markup=reply_markup)
        return
    
    keyboard = []
    for item_id, name, description in items:
        keyboard.append([InlineKeyboardButton(name, callback_data=f"item_{item_id}")])
    
    keyboard.append([InlineKeyboardButton("🔙 Назад к категориям", callback_data="back_to_categories")])
    
    reply_markup = InlineKeyboardMarkup(keyboard)
    await query.edit_message_text(f"📁 Категория: {category}\nВыберите предмет:", reply_markup=reply_markup)

# Показать конкретный предмет (с проверкой подписки)
async def show_item(update: Update, context: ContextTypes.DEFAULT_TYPE, item_id: int = None):
    if not item_id:
        query = update.callback_query
        await query.answer()
        item_id = int(query.data.split('_')[1])
    
    user_id = update.effective_user.id if update.effective_user else update.callback_query.from_user.id
    
    if not await check_subscription_for_item(user_id, item_id, context):
        await show_subscription_required(update, context, item_id)
        return
    
    conn = sqlite3.connect('bot_database.db')
    cursor = conn.cursor()
    
    try:
        cursor.execute('SELECT name, description, link, image_path, category FROM items WHERE id = ?', (item_id,))
        item = cursor.fetchone()
    except sqlite3.OperationalError:
        item = None
    finally:
        conn.close()
    
    if not item:
        await update.callback_query.edit_message_text("❌ Предмет не найден.")
        return
    
    name, description, link, image_path, category = item
    
    message_text = f"🎁 {name}\n\n{description}\n\n🔗 Ссылка: {link}"
    
    keyboard = [
        [InlineKeyboardButton("🔙 Назад к категориям", callback_data="back_to_categories")],
        [InlineKeyboardButton("📁 Назад в категорию", callback_data=f"category_{category}")]
    ]
    reply_markup = InlineKeyboardMarkup(keyboard)
    
    if image_path and os.path.exists(image_path):
        with open(image_path, 'rb') as photo:
            if update.callback_query:
                await context.bot.send_photo(
                    chat_id=update.callback_query.message.chat_id,
                    photo=photo,
                    caption=message_text,
                    reply_markup=reply_markup
                )
                await update.callback_query.message.delete()
            else:
                await update.message.reply_photo(
                    photo=photo,
                    caption=message_text,
                    reply_markup=reply_markup
                )
    else:
        if update.callback_query:
            await update.callback_query.edit_message_text(message_text, reply_markup=reply_markup)
        else:
            await update.message.reply_text(message_text, reply_markup=reply_markup)

# Назад к категориям
async def back_to_categories(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    await show_categories(update, context)

# Обработка пароля админа
async def handle_admin_password(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if context.user_data and context.user_data.get('awaiting_admin_password'):
        password = update.message.text
        
        if password == ADMIN_PASSWORD:
            user_id = update.message.from_user.id
            username = update.message.from_user.username
            
            conn = sqlite3.connect('bot_database.db')
            cursor = conn.cursor()
            cursor.execute('INSERT OR REPLACE INTO admins (user_id, username) VALUES (?, ?)', 
                         (user_id, username))
            conn.commit()
            conn.close()
            
            context.user_data['awaiting_admin_password'] = False
            await update.message.reply_text("✅ Вы успешно вошли в админ-панель!")
            await admin_panel(update, context)
        else:
            await update.message.reply_text("❌ Неверный пароль. Попробуйте снова:")

# Админ-панель
async def admin_panel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    keyboard = [
        [InlineKeyboardButton("➕ Добавить канал", callback_data="add_channel"),
         InlineKeyboardButton("📋 Управление каналами", callback_data="manage_channels")],
        [InlineKeyboardButton("🎁 Добавить предмет", callback_data="add_item"),
         InlineKeyboardButton("📦 Управление предметами", callback_data="manage_items")],
        [InlineKeyboardButton("🔗 Привязать каналы к предмету", callback_data="assign_channels")],
        [InlineKeyboardButton("🖼️ Добавить картинку к предмету", callback_data="add_image_to_item")],
        [InlineKeyboardButton("👥 Список админов", callback_data="list_admins")],
        [InlineKeyboardButton("🔙 В главное меню", callback_data="back_to_categories")]
    ]
    reply_markup = InlineKeyboardMarkup(keyboard)
    
    if hasattr(update, 'message') and update.message:
        await update.message.reply_text("👨‍💻 Админ-панель:", reply_markup=reply_markup)
    else:
        await update.callback_query.edit_message_text("👨‍💻 Админ-панель:", reply_markup=reply_markup)

# Упрощенное добавление канала
async def add_channel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    
    if context.user_data is None:
        context.user_data = {}
    context.user_data['awaiting_channel'] = True
    context.user_data['awaiting_item'] = False
    
    keyboard = [[InlineKeyboardButton("🔙 Назад в админ-панель", callback_data="admin_panel")]]
    reply_markup = InlineKeyboardMarkup(keyboard)
    
    await query.edit_message_text(
        "📢 Просто отправьте @username канала\n\nПример:\n@ya_sakuta\n\nБот автоматически создаст название и ссылку",
        reply_markup=reply_markup
    )

# Обработка упрощенного добавления канала
async def handle_channel_add(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if context.user_data and context.user_data.get('awaiting_channel'):
        try:
            text = update.message.text.strip()
            
            if not text.startswith('@'):
                await update.message.reply_text("❌ ID канала должен начинаться с @\nПопробуйте снова:")
                return
            
            channel_id = text
            channel_name = f"Канал {text}"
            channel_link = f"https://t.me/{text[1:]}"
            
            conn = sqlite3.connect('bot_database.db')
            cursor = conn.cursor()
            cursor.execute('INSERT OR REPLACE INTO channels (channel_id, channel_name, channel_link) VALUES (?, ?, ?)',
                         (channel_id, channel_name, channel_link))
            conn.commit()
            conn.close()
            
            context.user_data['awaiting_channel'] = False
            await update.message.reply_text(
                f"✅ Канал успешно добавлен!\n\n📢 ID: {channel_id}\n📝 Название: {channel_name}\n🔗 Ссылка: {channel_link}"
            )
            await admin_panel(update, context)
                
        except Exception as e:
            logger.error(f"Ошибка при добавлении канала: {e}")
            await update.message.reply_text(f"❌ Ошибка при добавлении канала: {e}")

# Управление каналами
async def manage_channels(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    
    conn = sqlite3.connect('bot_database.db')
    cursor = conn.cursor()
    
    try:
        cursor.execute('SELECT channel_id, channel_name FROM channels')
        channels = cursor.fetchall()
    except sqlite3.OperationalError:
        channels = []
    finally:
        conn.close()
    
    if not channels:
        keyboard = [[InlineKeyboardButton("🔙 Назад в админ-панель", callback_data="admin_panel")]]
        reply_markup = InlineKeyboardMarkup(keyboard)
        await query.edit_message_text("📋 Нет каналов для управления.", reply_markup=reply_markup)
        return
    
    keyboard = []
    for channel_id, channel_name in channels:
        keyboard.append([InlineKeyboardButton(f"❌ {channel_name}", callback_data=f"delete_channel_{channel_id}")])
    
    keyboard.append([InlineKeyboardButton("🔙 Назад в админ-панель", callback_data="admin_panel")])
    
    reply_markup = InlineKeyboardMarkup(keyboard)
    await query.edit_message_text("🗑️ Выберите канал для удаления:", reply_markup=reply_markup)

# Удаление канала
async def delete_channel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    
    callback_data = query.data
    channel_id = callback_data.replace('delete_channel_', '')
    
    conn = sqlite3.connect('bot_database.db')
    cursor = conn.cursor()
    
    try:
        cursor.execute('SELECT channel_name FROM channels WHERE channel_id = ?', (channel_id,))
        channel = cursor.fetchone()
        
        if not channel:
            await query.edit_message_text("❌ Канал не найден.")
            return
        
        channel_name = channel[0]
        
        cursor.execute('DELETE FROM item_channels WHERE channel_id = ?', (channel_id,))
        cursor.execute('DELETE FROM channels WHERE channel_id = ?', (channel_id,))
        conn.commit()
        
        await query.edit_message_text(f"✅ Канал '{channel_name}' успешно удален!")
        await manage_channels(update, context)
        
    except Exception as e:
        logger.error(f"Ошибка при удалении канала: {e}")
        await query.edit_message_text(f"❌ Ошибка при удаления канала: {e}")
    finally:
        conn.close()

# Привязка каналов к предмету
async def assign_channels(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    
    conn = sqlite3.connect('bot_database.db')
    cursor = conn.cursor()
    
    try:
        cursor.execute('SELECT id, name, category FROM items')
        items = cursor.fetchall()
    except sqlite3.OperationalError:
        items = []
    finally:
        conn.close()
    
    if not items:
        keyboard = [[InlineKeyboardButton("🔙 Назад в админ-панель", callback_data="admin_panel")]]
        reply_markup = InlineKeyboardMarkup(keyboard)
        await query.edit_message_text("❌ Нет предметов для привязки каналов.", reply_markup=reply_markup)
        return
    
    keyboard = []
    for item_id, name, category in items:
        keyboard.append([InlineKeyboardButton(f"🔗 {name} ({category})", callback_data=f"assign_item_{item_id}")])
    
    keyboard.append([InlineKeyboardButton("🔙 Назад в админ-панель", callback_data="admin_panel")])
    
    reply_markup = InlineKeyboardMarkup(keyboard)
    await query.edit_message_text("🔗 Выберите предмет для привязки каналов:", reply_markup=reply_markup)

# Обработка выбора предмета для привязки каналов
async def handle_assign_item_selection(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    
    item_id = int(query.data.split('_')[2])
    if context.user_data is None:
        context.user_data = {}
    context.user_data['assigning_item_id'] = item_id
    
    conn = sqlite3.connect('bot_database.db')
    cursor = conn.cursor()
    cursor.execute('SELECT name FROM items WHERE id = ?', (item_id,))
    item = cursor.fetchone()
    item_name = item[0] if item else "Предмет"
    
    cursor.execute('SELECT channel_id, channel_name FROM channels')
    channels_data = cursor.fetchall()
    conn.close()
    
    if not channels_data:
        keyboard = [[InlineKeyboardButton("🔙 Назад", callback_data="assign_channels")]]
        reply_markup = InlineKeyboardMarkup(keyboard)
        await query.edit_message_text("❌ Нет каналов для привязки.", reply_markup=reply_markup)
        return
    
    conn = sqlite3.connect('bot_database.db')
    cursor = conn.cursor()
    cursor.execute('SELECT channel_id FROM item_channels WHERE item_id = ?', (item_id,))
    assigned_channels = [row[0] for row in cursor.fetchall()]
    conn.close()
    
    keyboard = []
    for channel_id, channel_name in channels_data:
        callback_data = f"toggle_channel_{item_id}_{channel_id}"
        if channel_id in assigned_channels:
            keyboard.append([InlineKeyboardButton(f"✅ {channel_name}", callback_data=callback_data)])
        else:
            keyboard.append([InlineKeyboardButton(f"❌ {channel_name}", callback_data=callback_data)])
    
    keyboard.append([InlineKeyboardButton("💾 Сохранить", callback_data=f"save_channels_{item_id}")])
    keyboard.append([InlineKeyboardButton("🔙 Назад", callback_data="assign_channels")])
    
    reply_markup = InlineKeyboardMarkup(keyboard)
    
    message_text = (
        f"🔗 Привязка каналов к предмету: {item_name}\n\n"
        "✅ - канал привязан\n❌ - канал не привязан\n\n"
        "Нажмите на канал чтобы изменить привязку:"
    )
    
    try:
        await query.edit_message_text(message_text, reply_markup=reply_markup)
    except Exception as e:
        if "Message is not modified" not in str(e):
            raise e

# Переключение привязки канала
async def toggle_channel_assignment(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    
    try:
        parts = query.data.split('_')
        if len(parts) < 4:
            await query.answer("Ошибка в данных", show_alert=True)
            return
            
        item_id = int(parts[2])  # item_id - это число
        # Объединяем оставшиеся части как channel_id (может содержать _)
        channel_id = '_'.join(parts[3:])
        
        conn = sqlite3.connect('bot_database.db')
        cursor = conn.cursor()
        
        cursor.execute('SELECT id FROM item_channels WHERE item_id = ? AND channel_id = ?', (item_id, channel_id))
        existing = cursor.fetchone()
        
        if existing:
            cursor.execute('DELETE FROM item_channels WHERE item_id = ? AND channel_id = ?', (item_id, channel_id))
            action = "удалена"
        else:
            cursor.execute('INSERT INTO item_channels (item_id, channel_id) VALUES (?, ?)', (item_id, channel_id))
            action = "добавлена"
        
        conn.commit()
        conn.close()
        
        await query.answer(f"Привязка {action}", show_alert=False)
        
        await handle_assign_item_selection(update, context)
        
    except Exception as e:
        logger.error(f"Ошибка при переключении привязки канала: {e}")
        await query.answer("Ошибка при изменении привязки", show_alert=True)

# Сохранение привязок каналов
async def save_channels_assignment(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    
    item_id = int(query.data.split('_')[2])
    
    conn = sqlite3.connect('bot_database.db')
    cursor = conn.cursor()
    cursor.execute('SELECT name FROM items WHERE id = ?', (item_id,))
    item = cursor.fetchone()
    item_name = item[0] if item else "Предмет"
    conn.close()
    
    await query.edit_message_text(f"✅ Привязки каналов для предмета '{item_name}' сохранены!")
    await assign_channels(update, context)

# Список админов
async def list_admins(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    
    conn = sqlite3.connect('bot_database.db')
    cursor = conn.cursor()
    
    try:
        cursor.execute('SELECT user_id, username FROM admins')
        admins = cursor.fetchall()
    except sqlite3.OperationalError:
        admins = []
    finally:
        conn.close()
    
    if not admins:
        keyboard = [[InlineKeyboardButton("🔙 Назад в админ-панель", callback_data="admin_panel")]]
        reply_markup = InlineKeyboardMarkup(keyboard)
        await query.edit_message_text("👥 Список админов пуст.", reply_markup=reply_markup)
        return
    
    message_text = "👥 Список администраторов:\n\n"
    for user_id, username in admins:
        message_text += f"• ID: {user_id}"
        if username:
            message_text += f" (@{username})"
        message_text += "\n"
    
    keyboard = [[InlineKeyboardButton("🔙 Назад в админ-панель", callback_data="admin_panel")]]
    reply_markup = InlineKeyboardMarkup(keyboard)
    
    await query.edit_message_text(message_text, reply_markup=reply_markup)

# Добавление предмета
async def add_item(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    
    if context.user_data is None:
        context.user_data = {}
    context.user_data['awaiting_item'] = True
    context.user_data['awaiting_channel'] = False
    context.user_data['item_data'] = {}
    
    keyboard = [[InlineKeyboardButton("🔙 Назад в админ-панель", callback_data="admin_panel")]]
    reply_markup = InlineKeyboardMarkup(keyboard)
    
    await query.edit_message_text("🎁 Введите название предмета:", reply_markup=reply_markup)

# Обработка добавления предмета
async def handle_item_add(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if context.user_data and context.user_data.get('awaiting_item'):
        item_data = context.user_data.get('item_data', {})
        
        try:
            if 'name' not in item_data:
                item_data['name'] = update.message.text
                context.user_data['item_data'] = item_data
                await update.message.reply_text("📝 Введите описание предмета:")
                return
            
            elif 'description' not in item_data:
                item_data['description'] = update.message.text
                context.user_data['item_data'] = item_data
                await update.message.reply_text("🔗 Введите ссылку для предмета:")
                return
            
            elif 'link' not in item_data:
                item_data['link'] = update.message.text
                context.user_data['item_data'] = item_data
                await update.message.reply_text("📁 Введите категорию предмета:")
                return
            
            elif 'category' not in item_data:
                item_data['category'] = update.message.text
                context.user_data['item_data'] = item_data
                await update.message.reply_text("🖼️ Отправьте изображение для предмета (или отправьте 'нет' чтобы пропустить):")
                return
            
            elif 'image_path' not in item_data:
                if update.message.photo:
                    photo_file = await update.message.photo[-1].get_file()
                    image_path = f"images/item_{item_data['name']}_{update.message.message_id}.jpg"
                    
                    os.makedirs('images', exist_ok=True)
                    await photo_file.download_to_drive(image_path)
                    item_data['image_path'] = image_path
                elif update.message.text and update.message.text.lower() == 'нет':
                    item_data['image_path'] = None
                else:
                    await update.message.reply_text("❌ Пожалуйста, отправьте изображение или 'нет'")
                    return
                
                conn = sqlite3.connect('bot_database.db')
                cursor = conn.cursor()
                cursor.execute('''
                    INSERT INTO items (name, description, link, image_path, category)
                    VALUES (?, ?, ?, ?, ?)
                ''', (item_data['name'], item_data['description'], item_data['link'], 
                      item_data.get('image_path'), item_data['category']))
                conn.commit()
                conn.close()
                
                context.user_data['awaiting_item'] = False
                context.user_data['item_data'] = {}
                
                await update.message.reply_text("✅ Предмет успешно добавлен!")
                await admin_panel(update, context)
                
        except Exception as e:
            logger.error(f"Ошибка при добавлении предмета: {e}")
            await update.message.reply_text(f"❌ Ошибка при добавлении предмета: {e}")

# Добавление картинки к существующему предмету
async def add_image_to_item(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    
    conn = sqlite3.connect('bot_database.db')
    cursor = conn.cursor()
    
    try:
        cursor.execute('SELECT id, name, category FROM items')
        items = cursor.fetchall()
    except sqlite3.OperationalError:
        items = []
    finally:
        conn.close()
    
    if not items:
        keyboard = [[InlineKeyboardButton("🔙 Назад в админ-панель", callback_data="admin_panel")]]
        reply_markup = InlineKeyboardMarkup(keyboard)
        await query.edit_message_text("❌ Нет предметов для добавления картинки.", reply_markup=reply_markup)
        return
    
    keyboard = []
    for item_id, name, category in items:
        keyboard.append([InlineKeyboardButton(f"🖼️ {name} ({category})", callback_data=f"add_image_{item_id}")])
    
    keyboard.append([InlineKeyboardButton("🔙 Назад в админ-панель", callback_data="admin_panel")])
    
    reply_markup = InlineKeyboardMarkup(keyboard)
    await query.edit_message_text("🖼️ Выберите предмет для добавления картинки:", reply_markup=reply_markup)

# Обработка выбора предмета для добавления картинки
async def handle_image_item_selection(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    
    item_id = query.data.split('_')[2]
    if context.user_data is None:
        context.user_data = {}
    context.user_data['awaiting_item_image'] = True
    context.user_data['item_id_for_image'] = item_id
    
    keyboard = [[InlineKeyboardButton("🔙 Назад", callback_data="add_image_to_item")]]
    reply_markup = InlineKeyboardMarkup(keyboard)
    
    await query.edit_message_text("🖼️ Отправьте изображение для этого предмета:", reply_markup=reply_markup)

# Обработка добавления картинки к предмету
async def handle_item_image_add(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if context.user_data and context.user_data.get('awaiting_item_image') and update.message.photo:
        try:
            item_id = context.user_data.get('item_id_for_image')
            
            if not item_id:
                await update.message.reply_text("❌ Ошибка: предмет не выбран")
                return
            
            conn = sqlite3.connect('bot_database.db')
            cursor = conn.cursor()
            cursor.execute('SELECT name FROM items WHERE id = ?', (item_id,))
            item = cursor.fetchone()
            
            if not item:
                await update.message.reply_text("❌ Предмет не найден")
                return
            
            item_name = item[0]
            
            photo_file = await update.message.photo[-1].get_file()
            image_path = f"images/item_{item_name}_{update.message.message_id}.jpg"
            
            os.makedirs('images', exist_ok=True)
            await photo_file.download_to_drive(image_path)
            
            cursor.execute('UPDATE items SET image_path = ? WHERE id = ?', (image_path, item_id))
            conn.commit()
            conn.close()
            
            context.user_data['awaiting_item_image'] = False
            context.user_data['item_id_for_image'] = None
            
            await update.message.reply_text(f"✅ Картинка успешно добавлена к предмету '{item_name}'!")
            await admin_panel(update, context)
            
        except Exception as e:
            logger.error(f"Ошибка при добавлении картинки к предмету: {e}")
            await update.message.reply_text(f"❌ Ошибка при добавлении картинки: {e}")

# Управление предметами
async def manage_items(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    
    conn = sqlite3.connect('bot_database.db')
    cursor = conn.cursor()
    
    try:
        cursor.execute('SELECT id, name, category FROM items')
        items = cursor.fetchall()
    except sqlite3.OperationalError:
        items = []
    finally:
        conn.close()
    
    if not items:
        keyboard = [[InlineKeyboardButton("🔙 Назад в админ-панель", callback_data="admin_panel")]]
        reply_markup = InlineKeyboardMarkup(keyboard)
        await query.edit_message_text("❌ Нет предметов для управления.", reply_markup=reply_markup)
        return
    
    keyboard = []
    for item_id, name, category in items:
        keyboard.append([InlineKeyboardButton(f"❌ {name} ({category})", callback_data=f"delete_item_{item_id}")])
    
    keyboard.append([InlineKeyboardButton("🔙 Назад в админ-панель", callback_data="admin_panel")])
    
    reply_markup = InlineKeyboardMarkup(keyboard)
    await query.edit_message_text("🗑️ Выберите предмет для удаления:", reply_markup=reply_markup)

# Удаление предмета
async def delete_item(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    
    item_id = query.data.split('_')[2]
    
    conn = sqlite3.connect('bot_database.db')
    cursor = conn.cursor()
    
    try:
        cursor.execute('SELECT name FROM items WHERE id = ?', (item_id,))
        item = cursor.fetchone()
        
        if not item:
            await query.edit_message_text("❌ Предмет не найден.")
            return
        
        item_name = item[0]
        
        cursor.execute('DELETE FROM item_channels WHERE item_id = ?', (item_id,))
        cursor.execute('DELETE FROM items WHERE id = ?', (item_id,))
        conn.commit()
        
        await query.edit_message_text(f"✅ Предмет '{item_name}' успешно удален!")
        await manage_items(update, context)
        
    except Exception as e:
        logger.error(f"Ошибка при удалении предмета: {e}")
        await query.edit_message_text(f"❌ Ошибка при удалении предмета: {e}")
    finally:
        conn.close()

# Универсальный обработчик текстовых сообщений
async def handle_text_messages(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if context.user_data is None:
        context.user_data = {}
    
    if context.user_data.get('awaiting_admin_password'):
        await handle_admin_password(update, context)
        return
    
    if context.user_data.get('awaiting_channel'):
        await handle_channel_add(update, context)
        return
    
    if context.user_data.get('awaiting_item'):
        await handle_item_add(update, context)
        return
    
    await show_categories(update, context)

# Основная функция
def main():
    init_db()
    
    application = Application.builder().token(BOT_TOKEN).build()
    
    # Обработчики команд
    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("admin", admin_command))
    
    # Обработчики callback-запросов
    application.add_handler(CallbackQueryHandler(show_category_items, pattern="^category_"))
    application.add_handler(CallbackQueryHandler(show_item, pattern="^item_"))
    application.add_handler(CallbackQueryHandler(back_to_categories, pattern="^back_to_categories$"))
    application.add_handler(CallbackQueryHandler(check_item_subscription_callback, pattern="^check_item_subscription_"))
    application.add_handler(CallbackQueryHandler(admin_panel, pattern="^admin_panel$"))
    application.add_handler(CallbackQueryHandler(add_channel, pattern="^add_channel$"))
    application.add_handler(CallbackQueryHandler(manage_channels, pattern="^manage_channels$"))
    application.add_handler(CallbackQueryHandler(delete_channel, pattern="^delete_channel_"))
    application.add_handler(CallbackQueryHandler(assign_channels, pattern="^assign_channels$"))
    application.add_handler(CallbackQueryHandler(handle_assign_item_selection, pattern="^assign_item_"))
    application.add_handler(CallbackQueryHandler(toggle_channel_assignment, pattern="^toggle_channel_"))
    application.add_handler(CallbackQueryHandler(save_channels_assignment, pattern="^save_channels_"))
    application.add_handler(CallbackQueryHandler(list_admins, pattern="^list_admins$"))
    application.add_handler(CallbackQueryHandler(add_item, pattern="^add_item$"))
    application.add_handler(CallbackQueryHandler(add_image_to_item, pattern="^add_image_to_item$"))
    application.add_handler(CallbackQueryHandler(handle_image_item_selection, pattern="^add_image_"))
    application.add_handler(CallbackQueryHandler(manage_items, pattern="^manage_items$"))
    application.add_handler(CallbackQueryHandler(delete_item, pattern="^delete_item_"))
    
    # Обработчики сообщений
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text_messages))
    application.add_handler(MessageHandler(filters.PHOTO, handle_item_image_add))
    
    # Запуск бота
    print("Бот запущен...")
    application.run_polling()

if __name__ == '__main__':
    main()