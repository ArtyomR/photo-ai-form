"""Необязательная копия заявки владельцу в Telegram. Фото не пересылаются."""

import logging

import httpx

from photo_ai_form.settings import Settings

logger = logging.getLogger(__name__)
TG_LIMIT = 4000


async def notify_owner(
    settings: Settings, answers_text: str, result: str, info: dict[str, object]
) -> None:
    if not (settings.telegram_bot_token and settings.telegram_chat_id):
        return
    tokens = f", токены {info['input_tokens']} → {info['output_tokens']}"
    model = (
        f"Модель: {info['model']}{' (запасная)' if info['fallback'] else ''}, "
        f"{info['seconds']} с{tokens if info['input_tokens'] is not None else ''}"
    )
    text = (
        f"Новая заявка (фото: {info['photos']})\n{model}\n\n{answers_text}\n\nОтвет ИИ:\n{result}"
    )[:TG_LIMIT]
    url = f"https://api.telegram.org/bot{settings.telegram_bot_token}/sendMessage"
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            r = await client.post(url, json={"chat_id": settings.telegram_chat_id, "text": text})
            r.raise_for_status()
    except httpx.HTTPError as e:
        # Без деталей запроса: в URL токен бота
        logger.warning("telegram: не удалось отправить копию (%s)", type(e).__name__)
