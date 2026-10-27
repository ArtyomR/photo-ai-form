"""Vision-провайдеры: OpenRouter (в т.ч. бесплатные модели), GigaChat, mock для разработки."""

import asyncio
import base64
import logging
from dataclasses import dataclass
from typing import Protocol

import httpx
from gigachat import GigaChat
from gigachat.models import Chat, Messages, MessagesRole

from photo_ai_form.settings import Settings

logger = logging.getLogger(__name__)


class ProviderError(RuntimeError):
    pass


@dataclass
class Analysis:
    """Ответ модели и сведения о том, как она отработала."""

    text: str
    model: str
    input_tokens: int | None = None
    output_tokens: int | None = None
    fallback: bool = False  # ответила не первая модель из списка


class VisionProvider(Protocol):
    name: str

    async def analyze(self, prompt: str, user_text: str, images: list[bytes]) -> Analysis: ...


class MockProvider:
    name = "mock"

    async def analyze(self, prompt: str, user_text: str, images: list[bytes]) -> Analysis:
        await asyncio.sleep(0.5)
        text = (
            "**Демо-режим** — ответ без обращения к ИИ.\n\n"
            f"Получено фото: {len(images)}.\n\n{user_text}\n\n"
            "Чтобы получить настоящий разбор, задайте `LLM_PROVIDER` и ключ в `.env`."
        )
        return Analysis(text=text, model="mock")


class OpenRouterProvider:
    name = "openrouter"
    url = "https://openrouter.ai/api/v1/chat/completions"
    retries = 3

    def __init__(self, api_key: str, models: list[str], timeout: float,
                 transport: httpx.AsyncBaseTransport | None = None) -> None:
        if not api_key:
            raise ProviderError("Не задан OPENROUTER_API_KEY")
        self.api_key = api_key
        self.models = models
        self.timeout = timeout
        self.transport = transport

    async def analyze(self, prompt: str, user_text: str, images: list[bytes]) -> Analysis:
        # Инструкции — в начале user-сообщения: часть бесплатных моделей (Gemma у некоторых
        # провайдеров) не принимает роль system.
        content: list[dict[str, object]] = [{"type": "text", "text": f"{prompt}\n\n{user_text}"}]
        for img in images:
            b64 = base64.b64encode(img).decode()
            content.append(
                {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}}
            )
        payload = {
            "models": self.models,
            "messages": [{"role": "user", "content": content}],
            "temperature": 0.4,
        }
        headers = {"Authorization": f"Bearer {self.api_key}", "X-Title": "photo-ai-form"}
        async with httpx.AsyncClient(timeout=self.timeout, transport=self.transport) as client:
            for attempt in range(self.retries):
                try:
                    r = await client.post(self.url, json=payload, headers=headers)
                except httpx.TransportError as e:
                    logger.warning("openrouter: сетевая ошибка %s (попытка %d)", e, attempt + 1)
                else:
                    if r.status_code == 200:
                        return _parse_openrouter(r.json(), self.models)
                    logger.warning("openrouter: HTTP %d (попытка %d)", r.status_code, attempt + 1)
                    if r.status_code != 429 and r.status_code < 500:
                        raise ProviderError(f"OpenRouter вернул {r.status_code}: {r.text[:300]}")
                await asyncio.sleep(2**attempt)
        raise ProviderError("OpenRouter недоступен, попробуйте позже")


def _parse_openrouter(data: dict, models: list[str]) -> Analysis:
    if "error" in data:
        raise ProviderError(f"OpenRouter: {data['error']}")
    try:
        text = data["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as e:
        raise ProviderError("OpenRouter вернул неожиданный ответ") from e
    if not text or not text.strip():
        raise ProviderError("Модель вернула пустой ответ")
    model = data.get("model") or "?"
    usage = data.get("usage") or {}
    return Analysis(
        text=text.strip(),
        model=model,
        input_tokens=usage.get("prompt_tokens"),
        output_tokens=usage.get("completion_tokens"),
        fallback=bool(models) and model != models[0],
    )


class GigaChatProvider:
    """Фото загружаются в хранилище GigaChat и удаляются сразу после ответа.

    Ограничение API: одно изображение на сообщение, поэтому каждое фото — отдельное
    user-сообщение, анкета — вместе с последним.
    """

    name = "gigachat"

    def __init__(self, settings: Settings) -> None:
        if not settings.gigachat_credentials:
            raise ProviderError("Не задан GIGACHAT_CREDENTIALS")
        self.settings = settings

    def _client(self) -> GigaChat:
        s = self.settings
        return GigaChat(
            credentials=s.gigachat_credentials,
            scope=s.gigachat_scope,
            model=s.gigachat_model,
            ca_bundle_file=str(s.gigachat_ca_bundle),
            timeout=s.llm_timeout,
            # api.giga.chat периодически рвёт TLS-соединение — SDK повторит сам
            max_retries=3,
            retry_backoff_factor=1.0,
        )

    async def analyze(self, prompt: str, user_text: str, images: list[bytes]) -> Analysis:
        async with self._client() as giga:
            file_ids: list[str] = []
            try:
                for i, img in enumerate(images):
                    uploaded = await giga.aupload_file((f"photo{i + 1}.jpg", img, "image/jpeg"))
                    file_ids.append(uploaded.id_)
                messages = [Messages(role=MessagesRole.SYSTEM, content=prompt)]
                for i, fid in enumerate(file_ids[:-1]):
                    messages.append(
                        Messages(role=MessagesRole.USER, content=f"Фото {i + 1}", attachments=[fid])
                    )
                messages.append(
                    Messages(role=MessagesRole.USER, content=user_text, attachments=file_ids[-1:])
                )
                resp = await giga.achat(
                    Chat(model=self.settings.gigachat_model, messages=messages, temperature=0.4)
                )
            except Exception as e:
                raise ProviderError(f"GigaChat: {type(e).__name__}: {e}") from e
            finally:
                for fid in file_ids:
                    try:
                        await giga.adelete_file(fid)
                    except Exception:
                        logger.warning("gigachat: не удалось удалить файл %s", fid)
        text = resp.choices[0].message.content or ""
        if not text.strip():
            raise ProviderError("Модель вернула пустой ответ")
        usage = resp.usage
        return Analysis(
            text=text.strip(),
            model=resp.model or self.settings.gigachat_model,
            input_tokens=usage.prompt_tokens if usage else None,
            output_tokens=usage.completion_tokens if usage else None,
        )


def build_provider(settings: Settings) -> VisionProvider:
    match settings.llm_provider:
        case "openrouter":
            return OpenRouterProvider(
                settings.openrouter_api_key, settings.openrouter_models, settings.llm_timeout
            )
        case "gigachat":
            return GigaChatProvider(settings)
        case _:
            return MockProvider()
