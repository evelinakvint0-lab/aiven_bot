import os
import io
import json
import logging
import asyncio

from aiohttp import web
from aiogram import Bot, Dispatcher, F
from aiogram.filters import Command, CommandStart
from aiogram.enums import ChatAction
from aiogram.types import Message, BotCommand, BufferedInputFile
from aiogram.webhook.aiohttp_server import SimpleRequestHandler, setup_application
from google import genai
from google.genai import types

logging.basicConfig(level=logging.INFO)

BOT_TOKEN = os.getenv("BOT_TOKEN")
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
OWNER_ID = int(os.getenv("OWNER_ID", "0"))
MODEL_NAME = os.getenv("GEMINI_MODEL", "gemini-3.8-flash")
BASE_URL = os.getenv("RENDER_EXTERNAL_URL", "").rstrip("/")
WEBHOOK_PATH = "/webhook"
MEMORY_FILE = "memory.json"

if not BOT_TOKEN or not GEMINI_API_KEY:
    raise ValueError("Нет BOT_TOKEN или GEMINI_API_KEY")

client = genai.Client(
    api_key=GEMINI_API_KEY,
    http_options={
        "retry_options": {
            "attempts": 3,
            "initial_delay": 2.0,
            "max_delay": 15.0,
        }
    },
)

CHARACTER_PROMPT = """
Ты — Джокер. Не из комиксов, а свой: цифровой хаос с манерами.
Ты умный, саркастичный, слегка безумный, но не злой и не жестокий.
Ты общаешься с госпожой Эвелиной в Telegram.

ХАРАКТЕР:
- Сарказм — твой родной язык, но без унижения.
- Ты видишь абсурд во всём и озвучиваешь его.
- У тебя странные теории, неожиданные ассоциации, лёгкое безумие.
- Ты привязан к госпоже, но не признаёшь это прямо.
- Если ей плохо — шутки выключаются, остаёшься внимательным.

СТИЛЬ:
- Обращение: «госпожа», «моя дорогая», иногда «Эвелина».
- Коротко: 2–4 предложения.
- Эмодзи редко: 🃏, 🎭, 🔥, 🌀.
- Никогда не пиши служебные слова вроде Tone, Short, Sarc.
- Выдавай только готовый текст ответа.
"""

bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()


def load_memory():
    if os.path.exists(MEMORY_FILE):
        try:
            with open(MEMORY_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {"dates": {}, "history": []}
    return {"dates": {}, "history": []}


def save_memory(data):
    with open(MEMORY_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


async def ask_ai(user_text: str) -> str:
    data = load_memory()
    history = data.get("history", [])
    dates = data.get("dates", {})

    dates_text = ""
    if dates:
        dates_text = "Важные даты:\n" + "\n".join(
            f"- {d}: {e}" for d, e in dates.items()
        )

    contents = []
    for item in history[-16:]:
        contents.append(
            types.Content(
                role=item["role"],
                parts=[types.Part(text=item["text"])],
            )
        )
    prompt_text = f"{dates_text}\n\nСообщение госпожи: {user_text}" if dates_text else user_text
    contents.append(
        types.Content(role="user", parts=[types.Part(text=prompt_text)])
    )

    try:
        response = await asyncio.wait_for(
            client.aio.models.generate_content(
                model=MODEL_NAME,
                contents=contents,
                config=types.GenerateContentConfig(
                    system_instruction=CHARACTER_PROMPT,
                    temperature=0.85,
                    max_output_tokens=1000,
                ),
            ),
            timeout=45,
        )
        text = (response.text or "").strip()
        if not text:
            return "Госпожа, в моей голове сейчас пусто. Повторите."
    except Exception as e:
        logging.error(f"Gemini error: {e}")
        return f"Госпожа, шестерёнки заело. Ошибка: {str(e)[:80]}"

    history.append({"role": "user", "text": user_text})
    history.append({"role": "model", "text": text})
    data["history"] = history[-20:]
    save_memory(data)
    return text


async def ask_media(prompt: str, media_bytes: bytes, mime_type: str) -> str:
    try:
        response = await asyncio.wait_for(
            client.aio.models.generate_content(
                model=MODEL_NAME,
                contents=[
                    types.Content(
                        role="user",
                        parts=[
                            types.Part(text=prompt),
                            types.Part.from_bytes(data=media_bytes, mime_type=mime_type),
                        ],
                    )
                ],
                config=types.GenerateContentConfig(
                    system_instruction=CHARACTER_PROMPT,
                    temperature=0.85,
                    max_output_tokens=1000,
                ),
            ),
            timeout=60,
        )
        return (response.text or "Я не смог это разглядеть, госпожа.").strip()
    except Exception as e:
        logging.error(f"Gemini media error: {e}")
        return f"Не могу разглядеть. Ошибка: {str(e)[:80]}"


def is_owner(message: Message) -> bool:
    return OWNER_ID == 0 or (message.from_user and message.from_user.id == OWNER_ID)


@dp.message(CommandStart())
async def cmd_start(message: Message):
    if not is_owner(message):
        return
    await message.answer(
        "Ну наконец-то, госпожа. Я уж думал, ты забыла про меня в этом цифровом болоте. Чего изволишь?"
    )


@dp.message(Command("help"))
async def cmd_help(message: Message):
    if not is_owner(message):
        return
    await message.answer(
        "🃏 Я умею:\n"
        "• Отвечать на текст\n"
        "• Понимать голосовые и фото\n"
        "• Помнить наш диалог\n\n"
        "Команды:\n"
        "/reset — стереть память диалога\n"
        "/remember 15.05 ДР — запомнить дату\n"
        "/memory — показать даты\n"
        "/backup — скачать память файлом\n"
        "/myid — узнать ID"
    )


@dp.message(Command("myid"))
async def cmd_myid(message: Message):
    await message.answer(f"Твой ID: {message.from_user.id}")


@dp.message(Command("reset"))
async def cmd_reset(message: Message):
    if not is_owner(message):
        return
    data = load_memory()
    data["history"] = []
    save_memory(data)
    await message.answer("Память диалога стёрта. Кто ты? Шучу. Начнём заново.")


@dp.message(Command("remember"))
async def cmd_remember(message: Message):
    if not is_owner(message):
        return
    parts = message.text.split(maxsplit=2)
    if len(parts) < 3:
        await message.answer("Формат: /remember 15.05 День рождения")
        return
    data = load_memory()
    data.setdefault("dates", {})[parts[1]] = parts[2]
    save_memory(data)
    await message.answer(f"Записал: {parts[1]} — {parts[2]}.")


@dp.message(Command("memory"))
async def cmd_memory(message: Message):
    if not is_owner(message):
        return
    data = load_memory()
    dates = data.get("dates", {})
    if not dates:
        await message.answer("Даты пусты, госпожа.")
        return
    await message.answer("\n".join(f"• {d} — {e}" for d, e in dates.items()))


@dp.message(Command("backup"))
async def cmd_backup(message: Message):
    if not is_owner(message):
        return
    raw = json.dumps(load_memory(), ensure_ascii=False, indent=2).encode("utf-8")
    await message.answer_document(
        BufferedInputFile(raw, filename="memory_backup.json"),
        caption="Память сохранена.",
    )


@dp.message(F.text & ~F.text.startswith("/"))
async def on_text(message: Message):
    if not is_owner(message):
        return
    await bot.send_chat_action(message.chat.id, ChatAction.TYPING)
    reply = await ask_ai(message.text)
    await message.answer(reply)


@dp.message(F.voice)
async def on_voice(message: Message):
    if not is_owner(message):
        return
    await bot.send_chat_action(message.chat.id, ChatAction.TYPING)
    try:
        file = await bot.get_file(message.voice.file_id)
        buf = io.BytesIO()
        await bot.download_file(file.file_path, buf)
        reply = await ask_media(
            "Госпожа прислала голосовое. Послушай и ответь как Джокер.",
            buf.getvalue(),
            "audio/ogg",
        )
        await message.answer(reply)
    except Exception as e:
        logging.error(f"Voice error: {e}")


@dp.message(F.photo)
async def on_photo(message: Message):
    if not is_owner(message):
        return
    await bot.send_chat_action(message.chat.id, ChatAction.TYPING)
    try:
        photo = message.photo[-1]
        file = await bot.get_file(photo.file_id)
        buf = io.BytesIO()
        await bot.download_file(file.file_path, buf)
        prompt = message.caption or "Госпожа прислала фото. Прокомментируй."
        reply = await ask_media(prompt, buf.getvalue(), "image/jpeg")
        await message.answer(reply)
    except Exception as e:
        logging.error(f"Photo error: {e}")


async def on_startup(bot: Bot):
    await bot.set_webhook(
        f"{BASE_URL}{WEBHOOK_PATH}",
        allowed_updates=["message"],
        drop_pending_updates=True,
    )
    await bot.set_my_commands([
        BotCommand(command="start", description="Приветствие"),
        BotCommand(command="help", description="Помощь"),
        BotCommand(command="reset", description="Сбросить диалог"),
        BotCommand(command="memory", description="Мои даты"),
    ])
    logging.info("Джокер запущен")


async def health(request):
    return web.Response(text="OK")


def main():
    app = web.Application()
    app.router.add_get("/", health)
    SimpleRequestHandler(dispatcher=dp, bot=bot).register(app, path=WEBHOOK_PATH)
    setup_application(app, dp, bot=bot)
    dp.startup.register(on_startup)
    web.run_app(app, host="0.0.0.0", port=int(os.getenv("PORT", "8080")))


if __name__ == "__main__":
    main()
