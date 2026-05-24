import os
import asyncio
import sqlite3
import logging
import html
import datetime
from dotenv import load_dotenv
from aiogram import Bot, Dispatcher, types, F, Router, BaseMiddleware
from aiogram.filters import Command, BaseFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.enums import ParseMode
from aiogram.types import Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton, FSInputFile

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s"
)

# Load environment variables
load_dotenv()

BOT_TOKEN = os.getenv("BOT_TOKEN")
if not BOT_TOKEN:
    logging.warning("BOT_TOKEN is not defined in environment or .env file!")

ADMIN_IDS_RAW = os.getenv("ADMIN_IDS", "")
ADMIN_IDS = [int(x.strip()) for x in ADMIN_IDS_RAW.split(",") if x.strip().isdigit()]

MINI_APP_URL = os.getenv("MINI_APP_URL", "https://your-username.github.io/your-repo/index.html")

# Channel subscription configuration
CHANNEL_ID = os.getenv("CHANNEL_ID", "@cristoferpub")
CHANNEL_GIF_FILE_ID = None
channel_gif_path = "channel.gif"

# Initialize database
def init_db():
    logging.info("Initializing SQLite database...")
    with sqlite3.connect("users.db") as conn:
        cursor = conn.cursor()
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY,
                username TEXT,
                first_name TEXT,
                joined_at TEXT NOT NULL
            )
        """)
        conn.commit()

def add_user(user_id: int, username: str, first_name: str):
    joined_at = datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%d %H:%M:%S')
    with sqlite3.connect("users.db") as conn:
        cursor = conn.cursor()
        cursor.execute(
            "INSERT OR IGNORE INTO users (user_id, username, first_name, joined_at) VALUES (?, ?, ?, ?)",
            (user_id, username, first_name, joined_at)
        )
        conn.commit()

def get_stats():
    with sqlite3.connect("users.db") as conn:
        cursor = conn.cursor()
        # Total users
        cursor.execute("SELECT COUNT(*) FROM users")
        total = cursor.fetchone()[0]
        
        # Last 24 hours
        cursor.execute("SELECT COUNT(*) FROM users WHERE joined_at >= datetime('now', '-1 day')")
        last_24h = cursor.fetchone()[0]
        
        # Last 7 days
        cursor.execute("SELECT COUNT(*) FROM users WHERE joined_at >= datetime('now', '-7 days')")
        last_week = cursor.fetchone()[0]
        
        # Last 30 days
        cursor.execute("SELECT COUNT(*) FROM users WHERE joined_at >= datetime('now', '-30 days')")
        last_month = cursor.fetchone()[0]
        
        return total, last_24h, last_week, last_month

def get_recent_users(limit=5):
    with sqlite3.connect("users.db") as conn:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT user_id, username, first_name, joined_at FROM users ORDER BY joined_at DESC LIMIT ?", 
            (limit,)
        )
        return cursor.fetchall()

def get_all_users():
    with sqlite3.connect("users.db") as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT user_id FROM users")
        return [row[0] for row in cursor.fetchall()]

def mark_user_inactive(user_id: int):
    with sqlite3.connect("users.db") as conn:
        cursor = conn.cursor()
        cursor.execute("DELETE FROM users WHERE user_id = ?", (user_id,))
        conn.commit()

def get_users_count():
    with sqlite3.connect("users.db") as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT COUNT(*) FROM users")
        return cursor.fetchone()[0]

def get_real_active_count():
    return get_users_count()

def get_all_user_ids():
    return get_all_users()

# Initialize bot and dispatcher
bot = Bot(token=BOT_TOKEN) if BOT_TOKEN else None
dp = Dispatcher(storage=MemoryStorage())
admin_router = Router()
E_CHECK = "✅"

def back_main_kb():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="Главное меню 🏠", callback_data="back_to_main")]
    ])

# ══════════════════════════════════════════════════════════════════
# Обязательная подписка на канал
# ══════════════════════════════════════════════════════════════════

async def check_user_subscription(bot: Bot, user_id: int) -> bool:
    if user_id in ADMIN_IDS:
        return True
    try:
        member = await bot.get_chat_member(CHANNEL_ID, user_id)
        return member.status not in ("left", "kicked")
    except Exception as e:
        logging.warning(f"check_sub ERROR uid={user_id}: {e}")
        return False

def subscribe_kb():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(
            text="Подписаться на канал",
            url=f"https://t.me/cristoferpub",
        )],
        [InlineKeyboardButton(
            text="Проверить подписку",
            callback_data="check_subscribe",
        )],
    ])

class SubscriptionCheckMiddleware(BaseMiddleware):
    ALLOWED_CALLBACKS = {"check_subscribe"}
    ALLOWED_COMMANDS = {"/start"}

    async def __call__(self, handler, event, data):
        user = data.get("event_from_user")
        if not user or user.id in ADMIN_IDS:
            return await handler(event, data)

        if hasattr(event, 'data') and event.data in self.ALLOWED_CALLBACKS:
            return await handler(event, data)
        if hasattr(event, 'text') and event.text and event.text.split()[0] in self.ALLOWED_COMMANDS:
            return await handler(event, data)

        bot = data.get("bot")
        if bot is None:
            return await handler(event, data)

        is_subscribed = await check_user_subscription(bot, user.id)
        if is_subscribed:
            return await handler(event, data)

        sub_text = (
            f"<tg-emoji emoji-id='5424972470023104089'>🔥</tg-emoji> "
            f"<b>Для использования бота подпишитесь на канал</b>\n\n"
            f"<blockquote>Подпишитесь на наш канал и нажмите «Проверить подписку»</blockquote>"
        )
        try:
            if isinstance(event, Message):
                await event.answer(sub_text, parse_mode=ParseMode.HTML, reply_markup=subscribe_kb())
            elif isinstance(event, CallbackQuery):
                await event.message.answer(sub_text, parse_mode=ParseMode.HTML, reply_markup=subscribe_kb())
                try:
                    await event.answer()
                except Exception:
                    pass
        except Exception as e:
            logging.warning(f"SubscriptionCheckMiddleware send error: {e}")
        return

# Custom Admin Filter
class IsAdminFilter(BaseFilter):
    async def __call__(self, message: types.Message) -> bool:
        return message.from_user.id in ADMIN_IDS

# States for Broadcast FSM
class BroadcastFSM(StatesGroup):
    text      = State()   # Ждём текст сообщения
    media     = State()   # Ждём медиа (фото/видео/гиф) или пропуск
    btn_menu  = State()   # Меню управления кнопками
    btn_text  = State()   # Ждём текст новой кнопки
    btn_url   = State()   # Ждём URL новой кнопки
    btn_color = State()   # Ждём выбор цвета кнопки
    btn_row   = State()   # Ждём выбор строки (новая или текущая)

# Command handlers
@dp.message(Command("start"))
async def cmd_start(message: types.Message):
    user_id = message.from_user.id
    username = message.from_user.username or ""
    first_name = message.from_user.first_name or ""
    
    # Check channel subscription
    is_subscribed = await check_user_subscription(message.bot, user_id)
    if not is_subscribed:
        sub_text = (
            f"<tg-emoji emoji-id='5424972470023104089'>🔥</tg-emoji> "
            f"<b>Для использования бота подпишитесь на канал</b>\n\n"
            f"<blockquote>Подпишитесь на наш канал и нажмите «Проверить подписку»</blockquote>"
        )
        global CHANNEL_GIF_FILE_ID
        if CHANNEL_GIF_FILE_ID:
            await message.answer_animation(
                animation=CHANNEL_GIF_FILE_ID, 
                caption=sub_text, 
                parse_mode=ParseMode.HTML, 
                reply_markup=subscribe_kb()
            )
        elif os.path.exists(channel_gif_path):
            sent = await message.answer_animation(
                animation=FSInputFile(channel_gif_path), 
                caption=sub_text, 
                parse_mode=ParseMode.HTML, 
                reply_markup=subscribe_kb()
            )
            CHANNEL_GIF_FILE_ID = sent.animation.file_id
        else:
            await message.answer(sub_text, parse_mode=ParseMode.HTML, reply_markup=subscribe_kb())
        return
    
    # Save user to DB
    add_user(user_id, username, first_name)
    
    # Escape user input to prevent HTML parse errors
    safe_first_name = html.escape(first_name)
    
    # Inline keyboard with WebApp button
    keyboard = types.InlineKeyboardMarkup(
        inline_keyboard=[
            [
                types.InlineKeyboardButton(
                    text="Открыть ИИ-Чат 🚀",
                    web_app=types.WebAppInfo(url=MINI_APP_URL)
                )
            ]
        ]
    )
    
    greeting = (
        f"Привет, {safe_first_name}! 👋\n\n"
        f"Добро пожаловать в ИИ-чат на базе Groq API (Llama-3.3-70b-versatile).\n\n"
        f"Нажми на кнопку ниже, чтобы запустить Mini App и начать общение!"
    )
    
    await message.answer(greeting, reply_markup=keyboard, parse_mode="HTML")

@dp.callback_query(F.data == "check_subscribe")
async def check_subscribe_cb(call: CallbackQuery, state: FSMContext):
    await call.answer()
    is_subscribed = await check_user_subscription(call.bot, call.from_user.id)
    if not is_subscribed:
        await call.answer("Вы ещё не подписались на канал!", show_alert=True)
        return
    try:
        await call.message.delete()
    except Exception:
        pass
    
    # Save user to DB
    add_user(call.from_user.id, call.from_user.username or "", call.from_user.first_name or "")
    
    safe_first_name = html.escape(call.from_user.first_name or "")
    keyboard = types.InlineKeyboardMarkup(
        inline_keyboard=[
            [
                types.InlineKeyboardButton(
                    text="Открыть ИИ-Чат 🚀",
                    web_app=types.WebAppInfo(url=MINI_APP_URL)
                )
            ]
        ]
    )
    
    greeting = (
        f"Привет, {safe_first_name}! 👋\n\n"
        f"Добро пожаловать в ИИ-чат на базе Groq API (Llama-3.3-70b-versatile).\n\n"
        f"Нажми на кнопку ниже, чтобы запустить Mini App и начать общение!"
    )
    
    await call.message.answer(greeting, reply_markup=keyboard, parse_mode="HTML")

@dp.message(Command("admin"), IsAdminFilter())
async def cmd_admin(message: types.Message):
    total, last_24h, last_week, last_month = get_stats()
    recent = get_recent_users(5)
    
    recent_text = ""
    for i, (uid, uname, fname, joined) in enumerate(recent, 1):
        safe_fname = html.escape(fname)
        safe_uname = f"@{html.escape(uname)}" if uname else "нет"
        recent_text += f"{i}. ID: <code>{uid}</code> | Имя: {safe_fname} | Юзер: {safe_uname} | Дата: {joined} UTC\n"
        
    stats_message = (
        f"📊 <b>Статистика бота</b>\n\n"
        f"👥 Всего пользователей: {total}\n"
        f"⏱ За 24 часа: {last_24h}\n"
        f"📅 За неделю: {last_week}\n"
        f"🗓 За месяц: {last_month}\n\n"
        f"👤 <b>Последние 5 вступивших:</b>\n"
        f"{recent_text or 'Пользователей пока нет.'}"
    )
    
    await message.answer(stats_message, parse_mode="HTML")

# ══════════════════════════════════════════════════════════════════
# Вспомогательные функции для рассылки
# ══════════════════════════════════════════════════════════════════

def _build_bc_kb(bc_buttons: list) -> InlineKeyboardMarkup | None:
    """Строит клавиатуру из списка рядов кнопок."""
    if not bc_buttons:
        return None
    rows = []
    for row in bc_buttons:
        btn_row = []
        for btn in row:
            # InlineKeyboardButton does not accept style/color natively in Bot API.
            # We filter it out to prevent TypeError: __init__() got unexpected keyword argument 'style'.
            btn_row.append(InlineKeyboardButton(text=btn["text"], url=btn["url"]))
        rows.append(btn_row)
    return InlineKeyboardMarkup(inline_keyboard=rows)

def _bc_buttons_menu_kb(has_buttons: bool) -> InlineKeyboardMarkup:
    rows = [
        [InlineKeyboardButton(text="➕ Добавить кнопку", callback_data="bc:add_btn")],
    ]
    if has_buttons:
        rows.append([InlineKeyboardButton(text="🗑 Очистить все кнопки", callback_data="bc:clear_btns")])
    rows.append([InlineKeyboardButton(text="✅ Готово — перейти к превью", callback_data="bc:done_btns")])
    rows.append([InlineKeyboardButton(text="❌ Отмена рассылки", callback_data="broadcast:cancel")])
    return InlineKeyboardMarkup(inline_keyboard=rows)

def _bc_color_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="🔵 Синий",   callback_data="bc_color:primary"),
            InlineKeyboardButton(text="🟢 Зелёный", callback_data="bc_color:success"),
            InlineKeyboardButton(text="🔴 Красный", callback_data="bc_color:danger"),
        ],
        [InlineKeyboardButton(text="◁ Отмена", callback_data="bc:add_btn_cancel")],
    ])

def _bc_row_kb(has_existing: bool) -> InlineKeyboardMarkup:
    rows = [[InlineKeyboardButton(text="🆕 Новая строка", callback_data="bc_row:new")]]
    if has_existing:
        rows.append([InlineKeyboardButton(text="➡️ В текущую строку", callback_data="bc_row:current")])
    rows.append([InlineKeyboardButton(text="◁ Отмена", callback_data="bc:add_btn_cancel")])
    return InlineKeyboardMarkup(inline_keyboard=rows)

async def _bc_show_btn_menu(msg: Message, state: FSMContext):
    """Показывает меню управления кнопками."""
    await state.set_state(BroadcastFSM.btn_menu)
    data = await state.get_data()
    bc_buttons = data.get("bc_buttons", [])

    COLOR_ICON = {"primary": "🔵", "success": "🟢", "danger": "🔴", "destructive": "🔴"}

    text = "📢 <b>Шаг 3 — Кнопки</b>\n\n"
    if bc_buttons:
        text += "<b>Текущие кнопки:</b>\n"
        for i, row in enumerate(bc_buttons, 1):
            parts = []
            for b in row:
                icon = COLOR_ICON.get(b.get("style", "primary"), "🔵")
                parts.append(f"{icon} [{b['text']}]")
            text += f"  Строка {i}: {' | '.join(parts)}\n"
        text += "\n"
    else:
        text += "<i>Кнопок пока нет — можно пропустить этот шаг.</i>\n\n"

    await msg.answer(text, parse_mode=ParseMode.HTML,
                     reply_markup=_bc_buttons_menu_kb(bool(bc_buttons)))

async def _bc_send_preview(msg: Message, state: FSMContext):
    """Отправляет превью рассылки."""
    data = await state.get_data()
    bc_buttons = data.get("bc_buttons", [])
    kb       = _build_bc_kb(bc_buttons) if bc_buttons else None
    text     = data.get("bc_text", "")
    entities = data.get("bc_entities")

    await msg.answer("👁 <b>Предпросмотр рассылки:</b>", parse_mode=ParseMode.HTML)

    try:
        if data.get("bc_photo"):
            await msg.answer_photo(data["bc_photo"], caption=text,
                                   caption_entities=entities, reply_markup=kb, parse_mode=None)
        elif data.get("bc_video"):
            await msg.answer_video(data["bc_video"], caption=text,
                                   caption_entities=entities, reply_markup=kb, parse_mode=None)
        elif data.get("bc_animation"):
            await msg.answer_animation(data["bc_animation"], caption=text,
                                       caption_entities=entities, reply_markup=kb, parse_mode=None)
        else:
            await msg.answer(text, entities=entities, reply_markup=kb, parse_mode=None)
    except Exception as e:
        await msg.answer(f"⚠️ Ошибка превью: {e}")

    # Use standard custom_emoji_id instead of non-standard icon_custom_emoji_id to prevent TypeErrors in aiogram
    await msg.answer(
        "Отправить рассылку всем пользователям?",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="✅ Отправить", callback_data="broadcast:confirm",
                                  custom_emoji_id="5870633910337015697")],
            [InlineKeyboardButton(text="❌ Отмена",   callback_data="broadcast:cancel",
                                  custom_emoji_id="5870657884844462243")],
        ]))

# ══════════════════════════════════════════════════════════════════
# Рассылка — хендлеры
# ══════════════════════════════════════════════════════════════════

@admin_router.message(Command("broadcast"), IsAdminFilter())
async def cmd_broadcast(message: Message, state: FSMContext):
    await state.clear()
    await state.set_state(BroadcastFSM.text)
    await message.answer(
        "📢 <b>Рассылка — Шаг 1</b>\n\nВведите текст сообщения:",
        parse_mode=ParseMode.HTML,
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="❌ Отмена", callback_data="broadcast:cancel")
        ]]))

@admin_router.message(BroadcastFSM.text)
async def bc_text(message: Message, state: FSMContext):
    await state.update_data(
        bc_text=message.text,
        bc_entities=message.entities,
        bc_photo=None, bc_video=None, bc_animation=None,
        bc_buttons=[],
        bc_temp_btn_text=None,
        bc_temp_btn_url=None,
        bc_temp_btn_color=None,
    )
    await state.set_state(BroadcastFSM.media)
    await message.answer(
        "📢 <b>Шаг 2 — Медиа</b>\n\nОтправьте фото, видео или GIF, или пропустите:",
        parse_mode=ParseMode.HTML,
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="Пропустить ▶️", callback_data="broadcast:skip_media")],
            [InlineKeyboardButton(text="❌ Отмена",      callback_data="broadcast:cancel")],
        ]))

@admin_router.message(BroadcastFSM.media, F.photo | F.video | F.animation)
async def bc_media(message: Message, state: FSMContext):
    if message.photo:
        await state.update_data(bc_photo=message.photo[-1].file_id)
    elif message.video:
        await state.update_data(bc_video=message.video.file_id)
    elif message.animation:
        await state.update_data(bc_animation=message.animation.file_id)
    await _bc_show_btn_menu(message, state)

@admin_router.callback_query(F.data == "broadcast:skip_media", BroadcastFSM.media)
async def bc_skip_media(call: CallbackQuery, state: FSMContext):
    await call.answer()
    await _bc_show_btn_menu(call.message, state)

# ── Управление кнопками ────────────────────────────────────────────

@admin_router.callback_query(F.data == "bc:add_btn", BroadcastFSM.btn_menu)
async def bc_add_btn_start(call: CallbackQuery, state: FSMContext):
    await call.answer()
    await state.set_state(BroadcastFSM.btn_text)
    await call.message.answer(
        "✏️ <b>Введите текст кнопки:</b>",
        parse_mode=ParseMode.HTML,
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="◁ Отмена", callback_data="bc:add_btn_cancel")
        ]]))

@admin_router.message(BroadcastFSM.btn_text)
async def bc_btn_text_input(message: Message, state: FSMContext):
    await state.update_data(bc_temp_btn_text=message.text.strip())
    await state.set_state(BroadcastFSM.btn_url)
    await message.answer(
        "🔗 <b>Введите URL кнопки</b> (должен начинаться с https://):",
        parse_mode=ParseMode.HTML,
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="◁ Отмена", callback_data="bc:add_btn_cancel")
        ]]))

@admin_router.message(BroadcastFSM.btn_url)
async def bc_btn_url_input(message: Message, state: FSMContext):
    url = message.text.strip()
    if not (url.startswith("https://") or url.startswith("http://")):
        await message.answer(
            "⚠️ URL должен начинаться с <code>https://</code> или <code>http://</code>",
            parse_mode=ParseMode.HTML)
        return
    await state.update_data(bc_temp_btn_url=url)
    await state.set_state(BroadcastFSM.btn_color)
    data = await state.get_data()
    await message.answer(
        f"<b>Выберите цвет кнопки</b>\n\n"
        f"Текст: <b>{data.get('bc_temp_btn_text')}</b>",
        parse_mode=ParseMode.HTML,
        reply_markup=_bc_color_kb())

@admin_router.callback_query(F.data.startswith("bc_color:"), BroadcastFSM.btn_color)
async def bc_btn_color_select(call: CallbackQuery, state: FSMContext):
    await call.answer()
    color = call.data.split(":")[1]  # primary / success / danger
    await state.update_data(bc_temp_btn_color=color)

    data = await state.get_data()
    bc_buttons = data.get("bc_buttons", [])
    has_existing = bool(bc_buttons)

    await state.set_state(BroadcastFSM.btn_row)

    COLOR_NAME = {"primary": "🔵 Синий", "success": "🟢 Зелёный", "danger": "🔴 Красный", "destructive": "🔴 Красный"}
    await call.message.answer(
        f"<b>Куда добавить кнопку?</b>\n\n"
        f"Цвет: {COLOR_NAME.get(color, color)}\n"
        f"Текст: <b>{data.get('bc_temp_btn_text')}</b>",
        parse_mode=ParseMode.HTML,
        reply_markup=_bc_row_kb(has_existing))

@admin_router.callback_query(F.data.startswith("bc_row:"), BroadcastFSM.btn_row)
async def bc_btn_row_select(call: CallbackQuery, state: FSMContext):
    await call.answer()
    row_type = call.data.split(":")[1]  # new / current

    data = await state.get_data()
    bc_buttons = data.get("bc_buttons", [])
    btn = {
        "text":  data.get("bc_temp_btn_text", "Кнопка"),
        "url":   data.get("bc_temp_btn_url",  "https://t.me"),
        "style": data.get("bc_temp_btn_color", "primary"),
    }

    if row_type == "new" or not bc_buttons:
        bc_buttons.append([btn])
    else:  # current — добавляем в последний ряд
        bc_buttons[-1].append(btn)

    await state.update_data(
        bc_buttons=bc_buttons,
        bc_temp_btn_text=None,
        bc_temp_btn_url=None,
        bc_temp_btn_color=None,
    )

    COLOR_ICON = {"primary": "🔵", "success": "🟢", "danger": "🔴", "destructive": "🔴"}
    icon = COLOR_ICON.get(btn["style"], "🔵")
    row_label = "новой строке" if row_type == "new" or len(bc_buttons) == 1 else "текущей строке"
    await call.message.answer(
        f"{E_CHECK} Кнопка {icon} <b>{btn['text']}</b> добавлена в {row_label}.",
        parse_mode=ParseMode.HTML)
    await _bc_show_btn_menu(call.message, state)

@admin_router.callback_query(F.data == "bc:clear_btns", BroadcastFSM.btn_menu)
async def bc_clear_btns(call: CallbackQuery, state: FSMContext):
    await call.answer()
    await state.update_data(bc_buttons=[])
    await call.message.answer("🗑 Все кнопки удалены.")
    await _bc_show_btn_menu(call.message, state)

@admin_router.callback_query(F.data == "bc:add_btn_cancel")
async def bc_add_btn_cancel(call: CallbackQuery, state: FSMContext):
    """Отмена добавления кнопки — возврат в меню кнопок."""
    await call.answer()
    await state.update_data(
        bc_temp_btn_text=None,
        bc_temp_btn_url=None,
        bc_temp_btn_color=None,
    )
    await _bc_show_btn_menu(call.message, state)

@admin_router.callback_query(F.data == "bc:done_btns", BroadcastFSM.btn_menu)
async def bc_done_btns(call: CallbackQuery, state: FSMContext):
    await call.answer()
    await _bc_send_preview(call.message, state)

# ── Подтверждение и отправка ──────────────────────────────────────

@admin_router.callback_query(F.data == "broadcast:confirm")
async def bc_confirm(call: CallbackQuery, state: FSMContext):
    await call.answer()
    data = await state.get_data()
    await state.clear()

    bc_buttons = data.get("bc_buttons", [])
    kb       = _build_bc_kb(bc_buttons) if bc_buttons else None
    text     = data.get("bc_text", "")
    entities = data.get("bc_entities")
    ok = fail = blocked = 0

    status = await call.message.answer("📤 Рассылка начата...")
    for uid in get_all_user_ids():
        try:
            if data.get("bc_photo"):
                await call.bot.send_photo(uid, data["bc_photo"], caption=text,
                                          caption_entities=entities, reply_markup=kb, parse_mode=None)
            elif data.get("bc_video"):
                await call.bot.send_video(uid, data["bc_video"], caption=text,
                                          caption_entities=entities, reply_markup=kb, parse_mode=None)
            elif data.get("bc_animation"):
                await call.bot.send_animation(uid, data["bc_animation"], caption=text,
                                              caption_entities=entities, reply_markup=kb, parse_mode=None)
            else:
                await call.bot.send_message(uid, text, entities=entities,
                                            reply_markup=kb, parse_mode=None)
            ok += 1
        except Exception as e:
            err = str(e).lower()
            if "bot was blocked" in err or "user is deactivated" in err or "chat not found" in err:
                mark_user_inactive(uid)
                blocked += 1
            else:
                fail += 1
        await asyncio.sleep(0.05)

    total  = get_users_count()
    active = get_real_active_count()
    await status.edit_text(
        f"{E_CHECK} <b>Рассылка завершена</b>\n\n"
        f"Всего в БД: <b>{total}</b>\n"
        f"Получили: <b>{ok}</b>\n"
        f"Заблокировали бота: <b>{blocked}</b>\n"
        f"Другие ошибки: <b>{fail}</b>\n\n"
        f"Реально живых: <b>{active}</b>",
        parse_mode=ParseMode.HTML)

@admin_router.callback_query(F.data == "broadcast:cancel")
async def bc_cancel(call: CallbackQuery, state: FSMContext):
    await call.answer()
    await state.clear()
    await call.message.answer("Рассылка отменена.", reply_markup=back_main_kb())

@admin_router.callback_query(F.data == "back_to_main")
async def cb_back_to_main(call: CallbackQuery):
    await call.answer()
    await call.message.edit_text("Бот готов к работе. Напишите /start для перехода в Mini App.")

async def main():
    init_db()
    dp.include_router(admin_router)
    
    # Register subscription check middleware
    sub_checker = SubscriptionCheckMiddleware()
    dp.message.middleware(sub_checker)
    dp.callback_query.middleware(sub_checker)
    
    if not bot:
        logging.error("Bot instance is not initialized because BOT_TOKEN is missing!")
        return
    logging.info("Starting Telegram Bot polling...")
    await dp.start_polling(bot)

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except (KeyboardInterrupt, SystemExit):
        logging.info("Bot stopped!")
