import asyncio
import os
import sqlite3
from datetime import datetime

from aiogram import Bot, Dispatcher, F
from aiogram.filters import CommandStart, Command
from aiogram.types import (
    Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton
)
from aiogram.utils.keyboard import InlineKeyboardBuilder
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError

# Secrets and settings are read from environment variables.
BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
ADMIN_ID = 7936267470
REQUIRED_CHANNEL = os.getenv("REQUIRED_CHANNEL", "").strip()  # e.g. @my_channel
START_TEXT = "Assalomu alaykum! Kuy Navo botiga xush kelibsiz."

DB_PATH = "kuynavo.sqlite3"
dp = Dispatcher()
pending_action = {}  # admin_id -> "broadcast" or "start_text"

TEXTS = {
    "uz": {
        "welcome": "Assalomu alaykum! Kuy Navo botiga xush kelibsiz.",
        "choose": "Tilni tanlang:",
        "menu": "Kerakli bo‘limni tanlang:",
        "subscribe": "Botdan foydalanish uchun avval kanalimizga obuna bo‘ling, so‘ng Tekshirish tugmasini bosing.",
        "check": "Tekshirish",
        "not_joined": "Siz hali kanalga obuna bo‘lmagansiz.",
        "joined": "Obuna tasdiqlandi! Botdan foydalanishingiz mumkin.",
        "admin": "👨‍💻 Admin panel",
        "language": "🌐 Tilni o‘zgartirish",
        "help": "Buyruqlar: /start — boshlash, /language — tilni tanlash.",
    },
    "en": {
        "welcome": "Hello! Welcome to Kuy Navo bot.",
        "choose": "Choose your language:",
        "menu": "Choose an option:",
        "subscribe": "Please join our channel first, then tap Check.",
        "check": "Check",
        "not_joined": "You have not joined the channel yet.",
        "joined": "Subscription confirmed! You can use the bot.",
        "admin": "👨‍💻 Admin panel",
        "language": "🌐 Change language",
        "help": "Commands: /start — start, /language — choose language.",
    },
    "ru": {
        "welcome": "Здравствуйте! Добро пожаловать в Kuy Navo bot.",
        "choose": "Выберите язык:",
        "menu": "Выберите раздел:",
        "subscribe": "Сначала подпишитесь на наш канал, затем нажмите Проверить.",
        "check": "Проверить",
        "not_joined": "Вы ещё не подписались на канал.",
        "joined": "Подписка подтверждена! Можно пользоваться ботом.",
        "admin": "👨‍💻 Панель администратора",
        "language": "🌐 Изменить язык",
        "help": "Команды: /start — запуск, /language — выбрать язык.",
    },
}

def db():
    conn = sqlite3.connect(DB_PATH)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS users (
            user_id INTEGER PRIMARY KEY,
            language TEXT NOT NULL DEFAULT 'uz',
            joined_at TEXT NOT NULL
        )
    """)
    conn.commit()
    return conn

def save_user(user_id: int):
    with db() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO users(user_id, language, joined_at) VALUES (?, 'uz', ?)",
            (user_id, datetime.utcnow().isoformat())
        )

def set_language(user_id: int, language: str):
    with db() as conn:
        conn.execute("UPDATE users SET language=? WHERE user_id=?", (language, user_id))

def get_language(user_id: int) -> str:
    with db() as conn:
        row = conn.execute("SELECT language FROM users WHERE user_id=?", (user_id,)).fetchone()
    return row[0] if row else "uz"

def get_user_ids():
    with db() as conn:
        return [row[0] for row in conn.execute("SELECT user_id FROM users").fetchall()]

def lang_keyboard():
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="🇺🇿 O‘zbekcha", callback_data="lang:uz"),
            InlineKeyboardButton(text="🇬🇧 English", callback_data="lang:en"),
            InlineKeyboardButton(text="🇷🇺 Русский", callback_data="lang:ru"),
        ]
    ])

def user_keyboard(language: str, is_admin: bool = False):
    rows = [[InlineKeyboardButton(
        text=TEXTS[language]["language"], callback_data="change_language"
    )]]
    if is_admin:
        rows.append([InlineKeyboardButton(
            text=TEXTS[language]["admin"], callback_data="admin_panel"
        )])
    return InlineKeyboardMarkup(inline_keyboard=rows)

def admin_keyboard():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📊 Statistika", callback_data="admin:stats")],
        [InlineKeyboardButton(text="📢 Majburiy obuna sozlamasi", callback_data="admin:subinfo")],
        [InlineKeyboardButton(text="✉️ Start xabarini o‘zgartirish", callback_data="admin:setstart")],
        [InlineKeyboardButton(text="📬 Obunachilarga xabar yuborish", callback_data="admin:broadcast")],
        [InlineKeyboardButton(text="👑 Bot egaligini topshirish", callback_data="admin:transfer")],
        [InlineKeyboardButton(text="⬅️ Yopish", callback_data="admin:close")],
    ])

async def is_subscribed(bot: Bot, user_id: int) -> bool:
    if not REQUIRED_CHANNEL:
        return True
    try:
        member = await bot.get_chat_member(REQUIRED_CHANNEL, user_id)
        return member.status in ("member", "administrator", "creator")
    except (TelegramBadRequest, TelegramForbiddenError):
        # The bot must be an administrator in the channel to check membership.
        return False

async def show_subscription(message: Message, bot: Bot, language: str):
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(
            text=TEXTS[language]["check"], callback_data="check_subscription"
        )]
    ])
    await message.answer(TEXTS[language]["subscribe"], reply_markup=kb)

@dp.message(CommandStart())
async def start(message: Message, bot: Bot):
    save_user(message.from_user.id)
    language = get_language(message.from_user.id)
    if not await is_subscribed(bot, message.from_user.id):
        await show_subscription(message, bot, language)
        return
    greeting = START_TEXT if message.from_user.id == ADMIN_ID else TEXTS[language]["welcome"]
    await message.answer(
        greeting,
        reply_markup=user_keyboard(language, message.from_user.id == ADMIN_ID)
    )

@dp.message(Command("language"))
async def language_command(message: Message):
    save_user(message.from_user.id)
    await message.answer("🌐 " + TEXTS[get_language(message.from_user.id)]["choose"],
                         reply_markup=lang_keyboard())

@dp.callback_query(F.data.startswith("lang:"))
async def choose_language(callback: CallbackQuery):
    language = callback.data.split(":")[1]
    if language not in TEXTS:
        await callback.answer("Invalid language", show_alert=True)
        return
    save_user(callback.from_user.id)
    set_language(callback.from_user.id, language)
    await callback.message.edit_text(
        TEXTS[language]["welcome"],
        reply_markup=user_keyboard(language, callback.from_user.id == ADMIN_ID)
    )
    await callback.answer()

@dp.callback_query(F.data == "change_language")
async def change_language(callback: CallbackQuery):
    await callback.message.answer(
        TEXTS[get_language(callback.from_user.id)]["choose"],
        reply_markup=lang_keyboard()
    )
    await callback.answer()

@dp.callback_query(F.data == "check_subscription")
async def check_subscription(callback: CallbackQuery, bot: Bot):
    language = get_language(callback.from_user.id)
    if await is_subscribed(bot, callback.from_user.id):
        await callback.message.edit_text(
            TEXTS[language]["joined"],
            reply_markup=user_keyboard(language, callback.from_user.id == ADMIN_ID)
        )
    else:
        await callback.answer(TEXTS[language]["not_joined"], show_alert=True)
    await callback.answer()

@dp.message(Command("admin"))
async def admin_command(message: Message):
    if message.from_user.id != ADMIN_ID:
        return
    await message.answer("Admin panel:", reply_markup=admin_keyboard())

@dp.callback_query(F.data == "admin_panel")
async def admin_panel(callback: CallbackQuery):
    if callback.from_user.id != ADMIN_ID:
        await callback.answer("Ruxsat yo‘q", show_alert=True)
        return
    await callback.message.answer("Admin panel:", reply_markup=admin_keyboard())
    await callback.answer()

@dp.callback_query(F.data.startswith("admin:"))
async def admin_actions(callback: CallbackQuery, bot: Bot):
    if callback.from_user.id != ADMIN_ID:
        await callback.answer("Ruxsat yo‘q", show_alert=True)
        return

    action = callback.data.split(":", 1)[1]

    if action == "stats":
        with db() as conn:
            total = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
            uz = conn.execute("SELECT COUNT(*) FROM users WHERE language='uz'").fetchone()[0]
            en = conn.execute("SELECT COUNT(*) FROM users WHERE language='en'").fetchone()[0]
            ru = conn.execute("SELECT COUNT(*) FROM users WHERE language='ru'").fetchone()[0]
        await callback.message.answer(
            f"📊 Bot statistikasi\n\nJami foydalanuvchilar: {total}\n"
            f"🇺🇿 O‘zbekcha: {uz}\n🇬🇧 English: {en}\n🇷🇺 Русский: {ru}"
        )

    elif action == "subinfo":
        channel = REQUIRED_CHANNEL or "Sozlanmagan"
        await callback.message.answer(
            "📢 Majburiy obuna kanali: " + channel +
            "\n\nKanalni o‘zgartirish uchun hostingdagi REQUIRED_CHANNEL maxfiy sozlamasini yangilang. "
            "Bot kanalga administrator qilib qo‘shilishi kerak."
        )

    elif action == "setstart":
        pending_action[callback.from_user.id] = "start_text"
        await callback.message.answer("Yangi /start xabarini yuboring:")

    elif action == "broadcast":
        pending_action[callback.from_user.id] = "broadcast"
        await callback.message.answer("Yuboriladigan xabar matnini yuboring:")

    elif action == "transfer":
        await callback.message.answer(
            "👑 Bot egaligini Telegram BotFather orqali qo‘lda topshirish kerak.\n\n"
            "1. @BotFather chatini oching.\n"
            "2. /mybots buyrug‘ini yuboring.\n"
            "3. Botni tanlang → Bot Settings → Transfer Ownership.\n"
            "4. Yangi egani tanlab, Telegram tasdiqlash bosqichlarini bajaring.\n\n"
            "Eslatma: Bot API orqali egalikni avtomatik o‘tkazib bo‘lmaydi."
        )

    elif action == "close":
        await callback.message.edit_reply_markup(reply_markup=None)

    await callback.answer()

@dp.message()
async def admin_text_handler(message: Message):
    if message.from_user.id != ADMIN_ID:
        return
    action = pending_action.get(ADMIN_ID)
    if not action:
        return

    if action == "start_text":
        global START_TEXT
        START_TEXT = message.text or message.caption or ""
        pending_action.pop(ADMIN_ID, None)
        await message.answer("✅ Start xabari yangilandi. O‘zgarish qayta ishga tushirilganda saqlanib qolmaydi; koddagi START_TEXT yoki doimiy saqlashni sozlash kerak.")
    elif action == "broadcast":
        pending_action.pop(ADMIN_ID, None)
        user_ids = get_user_ids()
        sent = 0
        failed = 0
        await message.answer(f"📬 Xabar yuborish boshlandi. Foydalanuvchilar: {len(user_ids)}")
        for user_id in user_ids:
            try:
                await message.copy_to(chat_id=user_id)
                sent += 1
                await asyncio.sleep(0.05)
            except Exception:
                failed += 1
        await message.answer(f"✅ Yuborildi: {sent}\n❌ Yuborilmadi: {failed}")

async def main():
    if not BOT_TOKEN:
        raise RuntimeError("BOT_TOKEN environment secret sifatida kiritilmagan.")
    db().close()
    bot = Bot(token=BOT_TOKEN)
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
