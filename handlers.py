import io
import json
import logging

from aiogram import Router, F, Bot
from aiogram.enums import ChatAction
from aiogram.filters import Command, CommandStart, Filter
from aiogram.types import Message, BufferedInputFile

from config import config
from ai import ask_aiiven, ask_with_media, reset_history
from storage import read, write

class IsOwner(Filter):
    async def __call__(self, message: Message) -> bool:
        return message.from_user is not None and message.from_user.id == config.owner_id

router = Router()
router.message.filter(IsOwner())

@router.message(CommandStart())
async def cmd_start(message: Message):
    await message.answer("Ну наконец-то, госпожа. Я уж думал, ты про меня забыла в этом цифровом болоте. Чего изволишь?")

@router.message(Command("help"))
async def cmd_help(message: Message):
    text = (
        "🃏 <b>Я умею:</b>\n\n"
        "• Болтать с тобой (просто пиши текст)\n"
        "• Слушать голосовые\n"
        "• Смотреть фото\n\n"
        "<b>Команды:</b>\n"
        "/reset — стереть мне память (я всё забуду)\n"
        "/backup — сохранить нашу переписку в файл\n"
        "/myid — узнать свой ID"
    )
    await message.answer(text, parse_mode="HTML")

@router.message(Command("myid"))
async def cmd_myid(message: Message):
    await message.answer(f"Твой ID: <code>{message.from_user.id}</code>", parse_mode="HTML")

@router.message(Command("reset"))
async def cmd_reset(message: Message):
    await reset_history()
    await message.answer("Память стерта. Кто ты вообще? Шучу. Начинаем с чистого листа.")

@router.message(Command("backup"))
async def cmd_backup(message: Message):
    data = await read()
    raw = json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8")
    file = BufferedInputFile(raw, filename="joker_backup.json")
    await message.answer_document(file, caption="Наша история. Не потеряй.")

@router.message(F.text & ~F.text.startswith("/"))
async def on_text(message: Message, bot: Bot):
    await bot.send_chat_action(message.chat.id, ChatAction.TYPING)
    response = await ask_aiiven(message.text, context="Тебе пишет госпожа Эвелина.")
    if response:
        await message.answer(response)

@router.message(F.voice)
async def on_voice(message: Message, bot: Bot):
    await bot.send_chat_action(message.chat.id, ChatAction.TYPING)
    try:
        file = await bot.get_file(message.voice.file_id)
        buf = io.BytesIO()
        await bot.download_file(file.file_path, buf)
        audio = buf.getvalue()
    except Exception:
        return

    text = await ask_with_media("Госпожа прислала голосовое. Послушай и ответь.", audio, "audio/ogg")
    if text:
        await message.answer(text)

@router.message(F.photo)
async def on_photo(message: Message, bot: Bot):
    await bot.send_chat_action(message.chat.id, ChatAction.TYPING)
    try:
        photo = message.photo[-1]
        file = await bot.get_file(photo.file_id)
        buf = io.BytesIO()
        await bot.download_file(file.file_path, buf)
        img = buf.getvalue()
    except Exception:
        return

    caption = message.caption or "Госпожа прислала фото. Прокомментируй."
    text = await ask_with_media(caption, img, "image/jpeg")
    if text:
        await message.answer(text)
