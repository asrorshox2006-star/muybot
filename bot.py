import asyncio
import html
import logging
import os
import re
import sqlite3
import tempfile
from pathlib import Path
from urllib.parse import urlparse

import yt_dlp
from aiogram import Bot, Dispatcher, F
from aiogram.exceptions import TelegramRetryAfter
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (CallbackQuery, FSInputFile, InlineKeyboardButton,
                           InlineKeyboardMarkup, Message)
from shazamio import Shazam

TOKEN = os.getenv("BOT_TOKEN", "8478128695:AAFClHzgRk3krX6rxI2pgxziiylmsRGXAE8")
ADMIN_ID = int(os.getenv("ADMIN_ID", "7936267470"))
MAX_SEND = 49 * 1024 * 1024      # Bot API yuborish limiti
MAX_GET = 20 * 1024 * 1024       # Bot API qabul qilish limiti
SITES = ("instagram.com", "tiktok.com", "youtube.com", "youtu.be",
         "pinterest.com", "pin.it")

# Instagram/YouTube login talab qilsa: COOKIES o'zgaruvchisiga cookies.txt matni
COOKIES = None
if os.getenv("COOKIES"):
    COOKIES = "/tmp/cookies.txt"
    Path(COOKIES).write_text(os.environ["COOKIES"])

db = sqlite3.connect(os.getenv("DB_PATH", "bot.db"))
db.execute("CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY)")
db.execute("CREATE TABLE IF NOT EXISTS channels(name TEXT PRIMARY KEY)")
db.execute("CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT)")
try:
    db.execute("ALTER TABLE users ADD COLUMN joined TEXT")
except sqlite3.OperationalError:
    pass  # ustun allaqachon bor

dp = Dispatcher()
slots = asyncio.Semaphore(3)     # bir vaqtda 3 ta yuklash


def add_user(uid):
    with db:
        db.execute("INSERT OR IGNORE INTO users(id, joined) VALUES(?, date('now'))", (uid,))


def channels():
    return [r[0] for r in db.execute("SELECT name FROM channels")]


async def subscribed(bot: Bot, uid: int, answer_to: Message) -> bool:
    add_user(uid)
    if uid == ADMIN_ID:
        return True
    missing = []
    for ch in channels():
        try:
            member = await bot.get_chat_member(ch, uid)
            if member.status in ("left", "kicked"):
                missing.append(ch)
        except Exception:
            logging.exception("Kanalni tekshirib bo'lmadi: %s", ch)
    if missing:
        rows = [[InlineKeyboardButton(text=c, url=f"https://t.me/{c[1:]}")]
                for c in missing]
        await answer_to.answer(
            "Botdan foydalanish uchun kanallarga obuna bo'ling, so'ng qayta yuboring:",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
        return False
    return True


def ytdl(target: str, folder: str, audio: bool) -> Path:
    opts = {
        "outtmpl": f"{folder}/%(id)s.%(ext)s",
        "noplaylist": True,
        "quiet": True,
        "max_filesize": MAX_SEND,
        "cookiefile": COOKIES,
    }
    if audio:
        opts["format"] = "bestaudio/best"
        opts["postprocessors"] = [{"key": "FFmpegExtractAudio",
                                   "preferredcodec": "mp3",
                                   "preferredquality": "192"}]
    else:
        opts["format"] = "bv*[height<=720]+ba/b[height<=720]/b"
        opts["format_sort"] = ["vcodec:h264", "acodec:aac"]
        opts["merge_output_format"] = "mp4"
    with yt_dlp.YoutubeDL(opts) as y:
        y.download([target])
    files = [p for p in Path(folder).iterdir() if p.suffix != ".part"]
    if not files:
        raise RuntimeError("Fayl yuklanmadi yoki juda katta")
    return max(files, key=lambda p: p.stat().st_size)


def yt_search(query: str) -> list:
    opts = {"quiet": True, "extract_flat": True, "cookiefile": COOKIES}
    with yt_dlp.YoutubeDL(opts) as y:
        return y.extract_info(f"ytsearch5:{query}", download=False)["entries"]


async def identify(src: str, folder: str):
    clip = f"{folder}/clip.mp3"
    try:
        proc = await asyncio.create_subprocess_exec(
            "ffmpeg", "-y", "-loglevel", "error", "-i", src, "-t", "20", "-vn", clip)
        await proc.wait()
        track = (await Shazam().recognize(clip)).get("track")
    except Exception:
        logging.exception("Tanish xatosi")
        return None
    if not track:
        return None
    return f"{track.get('subtitle', '')} - {track.get('title', '')}"


async def send_song(message: Message, name: str):
    await message.answer(f"🎧 <b>{html.escape(name)}</b>", parse_mode="HTML")
    await show_results(message, name)


async def send_media(message: Message, target: str, audio: bool):
    wait = await message.answer("⏳ Yuklanmoqda...")
    try:
        async with slots:
            with tempfile.TemporaryDirectory() as tmp:
                path = await asyncio.to_thread(ytdl, target, tmp, audio)
                if path.stat().st_size > MAX_SEND:
                    await message.answer("❌ Fayl 50 MB dan katta.")
                elif audio:
                    await message.answer_audio(FSInputFile(path))
                elif path.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp"):
                    await message.answer_photo(FSInputFile(path))
                else:
                    await message.answer_video(FSInputFile(path))
                    name = await identify(str(path), tmp)
                    if name:
                        await send_song(message, name)
    except Exception:
        logging.exception("Yuklash xatosi")
        await message.answer("❌ Yuklab bo'lmadi. Havola yopiq, juda katta yoki vaqtincha bloklangan.")
    finally:
        await wait.delete()


async def show_results(message: Message, query: str):
    try:
        found = await asyncio.to_thread(yt_search, query[:100])
    except Exception:
        logging.exception("Qidiruv xatosi")
        found = []
    if not found:
        await message.answer("❌ Hech narsa topilmadi.")
        return
    rows = [[InlineKeyboardButton(text=f"🎵 {e['title'][:55]}",
                                  callback_data=f"s:{e['id']}")] for e in found]
    await message.answer("Tanlang:",
                         reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))


DEFAULT_START = (
    "🔥 Assalomu alaykum!\n\n"
    "• Instagram, TikTok, YouTube, Pinterest havolasini yuboring\n"
    "• Qo'shiq nomi, ijrochi yoki matnidan parcha yozing\n"
    "• Ovozli xabar, audio, video, dumaloq video yoki fayl yuboring — qo'shiqni topaman")


@dp.message(CommandStart())
async def start(message: Message, bot: Bot, state: FSMContext):
    await state.clear()
    add_user(message.from_user.id)
    row = db.execute("SELECT value FROM settings WHERE key='start'").fetchone()
    if row:
        chat_id, msg_id = map(int, row[0].split(":"))
        try:
            await bot.copy_message(message.chat.id, chat_id, msg_id)
            return
        except Exception:
            logging.exception("Start xabarini yuborib bo'lmadi")
    await message.answer(DEFAULT_START)


# ---------- Admin panel ----------
is_admin = F.from_user.id == ADMIN_ID


class Admin(StatesGroup):
    start_msg = State()
    broadcast = State()
    confirm = State()
    channel = State()


def keyboard(*rows):
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=t, callback_data=d)] for t, d in rows])


MENU = keyboard(("📊 Statistika", "a:stats"),
                ("🔒 Majburiy obuna", "a:subs"),
                ("✏️ Start xabari", "a:start"),
                ("📢 Obunachilarga xabar", "a:send"))
CANCEL = keyboard(("❌ Bekor qilish", "a:cancel"))


@dp.message(Command("admin"), is_admin)
async def admin(message: Message, state: FSMContext):
    await state.clear()
    await message.answer("⚙️ Admin panel", reply_markup=MENU)


async def show_channels(message: Message):
    rows = [(f"🗑 {c}", f"a:del:{c}") for c in channels()]
    rows.append(("➕ Kanal qo'shish", "a:add"))
    await message.answer("Majburiy kanallar (o'chirish uchun bosing):",
                         reply_markup=keyboard(*rows))


@dp.callback_query(F.data.startswith("a:"), is_admin)
async def admin_buttons(call: CallbackQuery, state: FSMContext):
    await call.answer()
    action, msg = call.data[2:], call.message
    if action == "stats":
        total, today, week = db.execute(
            "SELECT COUNT(*), "
            "COUNT(CASE WHEN joined = date('now') THEN 1 END), "
            "COUNT(CASE WHEN joined > date('now', '-7 day') THEN 1 END) "
            "FROM users").fetchone()
        await msg.answer(f"👥 Jami: {total}\n🆕 Bugun: {today}\n📅 7 kunda: {week}")
    elif action == "subs":
        await show_channels(msg)
    elif action.startswith("del:"):
        with db:
            db.execute("DELETE FROM channels WHERE name=?", (action[4:],))
        await show_channels(msg)
    elif action == "add":
        await state.set_state(Admin.channel)
        await msg.answer("Botni kanalga admin qiling, so'ng @kanal_nomi yuboring.",
                         reply_markup=CANCEL)
    elif action == "start":
        await state.set_state(Admin.start_msg)
        await msg.answer("Yangi start xabarini yuboring (matn, rasm yoki video).",
                         reply_markup=keyboard(("↩️ Standart xabar", "a:reset"),
                                               ("❌ Bekor qilish", "a:cancel")))
    elif action == "reset":
        with db:
            db.execute("DELETE FROM settings WHERE key='start'")
        await state.clear()
        await msg.answer("✅ Standart xabar tiklandi.", reply_markup=MENU)
    elif action == "send":
        await state.set_state(Admin.broadcast)
        await msg.answer("Hammaga yuboriladigan xabarni yuboring.", reply_markup=CANCEL)
    elif action == "go" and await state.get_state() == Admin.confirm.state:
        data = await state.get_data()
        await state.clear()
        await msg.answer("⏳ Yuborilmoqda...")
        await broadcast(call.bot, msg, data["chat"], data["mid"])
    elif action == "cancel":
        await state.clear()
        await msg.answer("Bekor qilindi.", reply_markup=MENU)


async def broadcast(bot: Bot, report: Message, chat_id: int, msg_id: int):
    ok = fail = 0
    for (uid,) in db.execute("SELECT id FROM users").fetchall():
        for _ in range(2):
            try:
                await bot.copy_message(uid, chat_id, msg_id)
                ok += 1
                break
            except TelegramRetryAfter as e:
                await asyncio.sleep(e.retry_after)
            except Exception:
                fail += 1
                break
        await asyncio.sleep(0.05)
    await report.answer(f"✅ Yuborildi: {ok}\n❌ Yetib bormadi: {fail}")


@dp.message(Admin.start_msg, is_admin)
async def save_start(message: Message, state: FSMContext):
    with db:
        db.execute("INSERT OR REPLACE INTO settings VALUES('start', ?)",
                   (f"{message.chat.id}:{message.message_id}",))
    await state.clear()
    await message.answer("✅ Saqlandi. Bu xabarni chatdan o'chirmang.", reply_markup=MENU)


@dp.message(Admin.broadcast, is_admin)
async def ask_confirm(message: Message, state: FSMContext):
    await state.update_data(chat=message.chat.id, mid=message.message_id)
    await state.set_state(Admin.confirm)
    await message.reply("Shu xabar hammaga yuborilsinmi?",
                        reply_markup=keyboard(("✅ Ha, yuborish", "a:go"),
                                              ("❌ Bekor qilish", "a:cancel")))


@dp.message(Admin.channel, is_admin)
async def add_channel(message: Message, bot: Bot, state: FSMContext):
    name = (message.text or "").strip()
    try:
        if not re.fullmatch(r"@\w{4,32}", name):
            raise ValueError
        me = await bot.get_chat_member(name, bot.id)
        if me.status != "administrator":
            raise ValueError
    except Exception:
        await message.answer("❌ Nomni tekshiring va botni kanalga admin qiling.",
                             reply_markup=CANCEL)
        return
    with db:
        db.execute("INSERT OR IGNORE INTO channels VALUES(?)", (name,))
    await state.clear()
    await message.answer(f"✅ {name} qo'shildi.", reply_markup=MENU)


# ---------- Qo'shiqni tanish ----------
@dp.message(F.voice | F.audio | F.video | F.video_note
            | F.document.mime_type.regexp(r"^(audio|video)/"))
async def recognize(message: Message, bot: Bot):
    if not await subscribed(bot, message.from_user.id, message):
        return
    media = (message.voice or message.audio or message.video
             or message.video_note or message.document)
    if (media.file_size or 0) > MAX_GET:
        await message.answer("❌ Fayl 20 MB dan kichik bo'lsin.")
        return
    wait = await message.answer("🔎 Qidirilmoqda...")
    name = None
    try:
        with tempfile.TemporaryDirectory() as tmp:
            src = f"{tmp}/input"
            await bot.download(media, destination=src)
            name = await identify(src, tmp)
    except Exception:
        logging.exception("Faylni olishda xato")
    await wait.delete()
    if name:
        await send_song(message, name)
    else:
        await message.answer("❌ Qo'shiq aniqlanmadi.")


# ---------- Havola va qidiruv ----------
@dp.message(F.text & ~F.text.startswith("/"))
async def text(message: Message, bot: Bot):
    if not await subscribed(bot, message.from_user.id, message):
        return
    link = re.search(r"https?://\S+", message.text)
    if not link:
        await show_results(message, message.text)
        return
    url = link.group()
    host = (urlparse(url).hostname or "").lower()
    if not any(host == s or host.endswith("." + s) for s in SITES):
        await message.answer("❌ Bu sayt qo'llab-quvvatlanmaydi.")
        return
    await send_media(message, url, audio=False)


@dp.callback_query(F.data.startswith("s:"))
async def pick(call: CallbackQuery, bot: Bot):
    await call.answer()
    if await subscribed(bot, call.from_user.id, call.message):
        await send_media(call.message,
                         f"https://www.youtube.com/watch?v={call.data[2:]}", audio=True)


async def main():
    logging.basicConfig(level=logging.INFO)
    await dp.start_polling(Bot(TOKEN))


if __name__ == "__main__":
    asyncio.run(main())
