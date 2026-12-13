import asyncio
import logging
import re

from google import genai
from google.genai import types

from config import config
from prompts import CHARACTER_PROMPT
from storage import get_key, mutate

client = genai.Client(api_key=config.gemini_key)
MODEL = "gemini-4-hydrogen" 

def _build_contents(history: list, user_text: str) -> list:
    contents = []
    # Берем последние 20 сообщений (10 пар "вопрос-ответ")
    for item in history[-20:]:
        contents.append(types.Content(
            role=item["role"],
            parts=[types.Part(text=item["text"])],
        ))
    contents.append(types.Content(
        role="user",
        parts=[types.Part(text=user_text)],
    ))
    return contents

async def _save_exchange(user_text: str, model_text: str) -> None:
    def _mut(data: dict) -> None:
        history = data.get("history", [])
        history.append({"role": "user", "text": user_text})
        history.append({"role": "model", "text": model_text})
        data["history"] = history[-20:] # Храним только 20 последних
    await mutate(_mut)

async def ask_aiiven(prompt: str, context: str = "") -> str:
    history = await get_key("history", [])
    user_text = prompt if not context else f"{context}\n\n{prompt}"

    try:
        response = await asyncio.wait_for(
            client.aio.models.generate_content(
                model=MODEL,
                contents=_build_contents(history, user_text),
                config=types.GenerateContentConfig(
                    system_instruction=CHARACTER_PROMPT,
                    temperature=0.85, 
                    max_output_tokens=1000, # Увеличили, чтобы не обрывалось
                ),
            ),
            timeout=45,
        )
        text = response.text
        if not text:
            return "Мой разум пуст, госпожа. Это бывает. Повторите."
            
        # Очистка от технических символов
        text = re.sub(r'^\s*[\*\-\d\.]+\s*', '', text)
        if "* Tone:" in text or "Short (" in text:
            return "Я сегодня не в настроении разговаривать техническими терминами, госпожа."
            
        text = text.strip()
    except Exception as e:
        logging.error(f"Gemini error: {e}")
        return f"Госпожа, мои шестерёнки заело. Ошибка: {str(e)[:60]}..."

    await _save_exchange(prompt, text)
    return text

async def ask_with_media(prompt: str, media_bytes: bytes, mime_type: str) -> str | None:
    try:
        response = await asyncio.wait_for(
            client.aio.models.generate_content(
                model=MODEL,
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
        text = response.text
        if not text or "* Tone:" in text:
            return None
        return text.strip()
    except Exception as e:
        logging.error(f"Gemini media error: {e}")
        return "Госпожа, я не могу это разглядеть. Мои оптические сенсоры сегодня пьяны."

async def reset_history() -> None:
    def _mut(data: dict) -> None:
        data["history"] = []
    await mutate(_mut)
