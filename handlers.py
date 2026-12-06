import io
import json
import logging

from aiogram import Router, F, Bot
from aiogram.enums import ChatAction
from aiogram.filters import Command, CommandStart, Filter
from aiogram.types import Message, BufferedInputFile

from config import config
from ai import ask_aiiven, ask_with_media, reset_history
from storage import read, write, mutate

class IsOwner(Filter):
    async def __call__(self, message: Message) -> bool:
        return message.from_user is not None and message.from_user.id == config.owner_id

router = Router()
router.message.filter(IsOwner())

@router.message(CommandStart())
async def cmd_start(message: Message):
    
    greeting = await ask_aiiven("Поприветствуй госпожу. Ты только что впервые вышел на связь. Представься коротко, в своём стиле.")
    if greeting: await message.answer(greeting)

@router.message(Command("help"))
async def cmd_help(message: Message):
    text = (
        "🃏 <b>Что я умею, госпожа:</b>\n\n"
        "Просто пиши мне — я отвечу.\n"
        "Можно отправить <b>голосовое</b> или <b>фото</b> — я пойму.\n\n"
        "<b>Команды:</b>\n"
        "/start — приветствие\n"
        "/mode — навязчивость (quiet / normal / clingy)\n"
        "/remember — запомнить дату: <code>/remember 15.05 ДР</code>\n"
        "/memory — все даты\n"
        "/forget — забыть дату: <code>/forget 15.05</code>\n"
        "/reset — очистить историю диалога\n"
        "/backup — выгрузить память\n"
        "/myid — ваш ID"
    )
    await message.answer(text, parse_mode="HTML")

@router.message(Command("myid"))
async def cmd_myid(message: Message):
    await message.answer(f"Ваш ID, госпожа: <code>{message.from_user.id}</code>", parse_mode="HTML")

@router.message(Command("reset"))
async def cmd_reset(message: Message):
    await reset_history()
    await message.answer("Я всё забыл, госпожа. Кто вы вообще? ...Шучу. Начнём заново.")

@router.message(Command("remember"))
async def cmd_remember(message: Message):
    args = message.text.split(maxsplit=2)
    if len(args) < 3:
        await message.answer("Укажите дату и событие, госпожа: <code>/remember 15.05 День рождения</code>", parse_mode="HTML")
        return
    date, event = args[1], args[2]
    def _mut(data: dict) -> None:
        memory = data.get("memory", {})
        memory[date] = event
        data["memory"] = memory
    await mutate(_mut)
    await message.answer(f"Записано, госпожа: <b>{date}</b> — {event}. Не извольте беспокоиться.", parse_mode="HTML")

@router.message(Command("memory"))
async def cmd_memory(message: Message):
    data = await read()
    memory = data.get("memory", {})
    if not memory:
        await message.answer("Моя книга памяти пуста, госпожа. Подозрительно.")
        return
    lines = ["<b>Важные даты:</b>", ""]
    for d, e in sorted(memory.items()):
        lines.append(f"• <b>{d}</b> — {e}")
    await message.answer("\n".join(lines), parse_mode="HTML")

@router.message(Command("forget"))
async def cmd_forget(message: Message):
    args = message.text.split(maxsplit=1)
    if len(args) < 2:
        await message.answer("Какую дату забыть? <code>/forget 15.05</code>", parse_mode="HTML")
        return
    date = args[1].strip()
    data_before = await read()
    if date not in data_before.get("memory", {}):
        await message.answer("Такой даты у меня и не было.")
        return
    def _mut(data: dict) -> None:
        memory = data.get("memory", {})
        memory.pop(date, None)
        data["memory"] = memory
    await mutate(_mut)
    await message.answer(f"Дата <b>{date}</b> изгнана из моей памяти.", parse_mode="HTML")

@router.message(Command("mode"))
async def cmd_mode(message: Message):
    args = message.text.split(maxsplit=1)
    if len(args) < 2 or args[1] not in ("quiet", "normal", "clingy"):
        await message.answer("Режимы: <code>quiet</code>, <code>normal</code>, <code>clingy</code>. Пример: <code>/mode normal</code>", parse_mode="HTML")
        return
    mode = args[1]
    def _mut(data: dict) -> None:
        data["mode"] = mode
    await mutate(_mut)
    comments = {
        "quiet": "Я замолкну. Почти.",
        "normal": "Буду в меру навязчив.",
        "clingy": "О, вы сами напросились.",
    }
    await message.answer(comments[mode])

@router.message(Command("backup"))
async def cmd_backup(message: Message):
    data = await read()
    raw = json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8")
    file = BufferedInputFile(raw, filename="joker_backup.json")
    await message.answer_document(file, caption="Моя память. Храните бережно.")

# --- ТЕКСТОВЫЕ СООБЩЕНИЯ ---
@router.message(F.text & ~F.text.startswith("/"))
async def on_text(message: Message, bot: Bot):
    await bot.send_chat_action(message.chat.id, ChatAction.TYPING)
    response = await ask_aiiven(message.text, context="Тебе пишет госпожа Эвелина.")
    
    # ГЛАВНОЕ ИСПРАВЛЕНИЕ: Если нейросеть вернула None (ошибка), просто выходим
    if not response:
        return 
        
    await message.answer(response)

# --- ГОЛОСОВЫЕ ---
@router.message(F.voice)
async def on_voice(message: Message, bot: Bot):
    await bot.send_chat_action(message.chat.id, ChatAction.TYPING)
    try:
        file = await bot.get_file(message.voice.file_id)
        buf = io.BytesIO()
        await bot.download_file(file.file_path, buf)
        audio = buf.getvalue()
    except Exception as e:
        return

    text = await ask_with_media("Госпожа прислала голосовое. Послушай и ответь.", audio, "audio/ogg")
    if not text:
        return
    await message.answer(text)

# --- ФОТО ---
@router.message(F.photo)
async def on_photo(message: Message, bot: Bot):
    await bot.send_chat_action(message.chat.id, ChatAction.TYPING)
    try:
        photo = message.photo[-1]
        file = await bot.get_file(photo.file_id)
        buf = io.BytesIO()
        await bot.download_file(file.file_path, buf)
        img = buf.getvalue()
    except Exception as e:
        return

    caption = message.caption or "Госпожа прислала фото. Прокомментируй."
    text = await ask_with_media(caption, img, "image/jpeg")
    if not text:
        return
    await message.answer(text)
