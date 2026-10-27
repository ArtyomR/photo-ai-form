"""Уведомления владельцу в Telegram: заходы, нажатия и копия заявки. Фото не пересылаются."""

import ipaddress
import logging
from urllib.parse import urlparse

import httpx

from photo_ai_form.settings import Settings

logger = logging.getLogger(__name__)
TG_LIMIT = 4000

BOT_MARKERS = ("bot", "crawler", "spider", "preview", "headless", "curl", "python", "wget")
# Порядок важен: Edge/Opera/Яндекс содержат в UA и «Chrome», а Chrome — «Safari»
BROWSERS = (
    ("YaBrowser", "Яндекс Браузер"),
    ("Edg", "Edge"),
    ("OPR", "Opera"),
    ("Firefox", "Firefox"),
    ("FxiOS", "Firefox"),
    ("CriOS", "Chrome"),
    ("Chrome", "Chrome"),
    ("Safari", "Safari"),
)
SYSTEMS = (
    ("iPhone", "iPhone"),
    ("iPad", "iPad"),
    ("Android", "Android"),
    ("Windows", "Windows"),
    ("Mac OS", "macOS"),
    ("Linux", "Linux"),
)


def _enabled(settings: Settings) -> bool:
    return bool(settings.telegram_bot_token and settings.telegram_chat_id)


async def send_telegram(settings: Settings, text: str) -> None:
    if not _enabled(settings):
        return
    url = f"https://api.telegram.org/bot{settings.telegram_bot_token}/sendMessage"
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            r = await client.post(
                url, json={"chat_id": settings.telegram_chat_id, "text": text[:TG_LIMIT]}
            )
            r.raise_for_status()
    except httpx.HTTPError as e:
        # Без деталей запроса: в URL токен бота
        logger.warning("telegram: не удалось отправить уведомление (%s)", type(e).__name__)


def describe_device(ua: str) -> str:
    if not ua:
        return "неизвестное устройство"
    if any(m in ua.lower() for m in BOT_MARKERS):
        return f"🤖 бот: {ua[:80]}"
    system = next((name for key, name in SYSTEMS if key in ua), "")
    browser = next((name for key, name in BROWSERS if key in ua), "")
    if not (system or browser):
        return ua[:80]
    return ", ".join(p for p in (system, browser) if p)


async def geo_by_ip(ip: str) -> str:
    try:
        if not ipaddress.ip_address(ip).is_global:
            return ""
    except ValueError:
        return ""
    # Бесплатный тариф ip-api.com — только http, без ключа, до 45 запросов в минуту
    url = f"http://ip-api.com/json/{ip}?fields=status,country,city,isp&lang=ru"
    try:
        async with httpx.AsyncClient(timeout=5) as client:
            r = await client.get(url)
            r.raise_for_status()
            data = r.json()
    except (httpx.HTTPError, ValueError) as e:
        logger.warning("geo: не удалось определить город (%s)", type(e).__name__)
        return ""
    if data.get("status") != "success":
        return ""
    place = ", ".join(p for p in (data.get("city"), data.get("country")) if p)
    return f"{place} ({data['isp']})" if data.get("isp") else place


def describe_source(referer: str, query: str) -> str:
    parts = [urlparse(referer).netloc or referer] if referer else []
    if query:
        parts.append(query)
    return " · ".join(parts) or "напрямую"


async def notify_visit(settings: Settings, ip: str, ua: str, referer: str, query: str) -> None:
    if not _enabled(settings):
        return
    geo = await geo_by_ip(ip)
    who = " · ".join(p for p in (describe_device(ua), geo) if p)
    await send_telegram(
        settings,
        f"👀 Зашли на сайт\n{who}\nIP: {ip}\nОткуда: {describe_source(referer, query)}",
    )


async def notify_click(settings: Settings, ip: str, ua: str, photos: int) -> None:
    await send_telegram(
        settings,
        f"🔘 Нажали «Получить разбор»\n{describe_device(ua)}\nIP: {ip}, фото: {photos}",
    )


async def notify_owner(
    settings: Settings, answers_text: str, result: str, info: dict[str, object]
) -> None:
    tokens = f", токены {info['input_tokens']} → {info['output_tokens']}"
    model = (
        f"Модель: {info['model']}{' (запасная)' if info['fallback'] else ''}, "
        f"{info['seconds']} с{tokens if info['input_tokens'] is not None else ''}"
    )
    await send_telegram(
        settings,
        f"Новая заявка (фото: {info['photos']})\n{model}\n\n{answers_text}\n\nОтвет ИИ:\n{result}",
    )
