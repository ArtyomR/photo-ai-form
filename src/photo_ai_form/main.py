import asyncio
import json
import logging
import time
from collections import defaultdict, deque
from collections.abc import Coroutine
from pathlib import Path
from typing import Annotated, Any

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse

from photo_ai_form.images import ImageError, normalize_image
from photo_ai_form.notify import notify_click, notify_owner, notify_visit
from photo_ai_form.providers import ProviderError, VisionProvider, build_provider
from photo_ai_form.scenario import AnswersError, format_answers, load_scenario, validate_answers
from photo_ai_form.settings import Settings, get_settings

logger = logging.getLogger(__name__)
STATIC = Path(__file__).parent / "static"


class RateLimiter:
    """Простой лимит запросов с одного IP в час (в памяти процесса)."""

    def __init__(self, per_hour: int) -> None:
        self.per_hour = per_hour
        self.hits: dict[str, deque[float]] = defaultdict(deque)

    def _recent(self, key: str) -> deque[float]:
        now = time.monotonic()
        q = self.hits[key]
        while q and now - q[0] > 3600:
            q.popleft()
        return q

    def remaining(self, key: str) -> int:
        return max(0, self.per_hour - len(self._recent(key)))

    def reset_in(self, key: str) -> int:
        """Через сколько секунд освободится ближайшая попытка (0 — уже есть)."""
        q = self._recent(key)
        if len(q) < self.per_hour:
            return 0
        return max(1, int(3600 - (time.monotonic() - q[0])) + 1)

    def allow(self, key: str) -> bool:
        if not self.remaining(key):
            return False
        self.hits[key].append(time.monotonic())
        return True

    def refund(self, key: str) -> None:
        if self.hits[key]:
            self.hits[key].pop()


def create_app(settings: Settings | None = None, provider: VisionProvider | None = None) -> FastAPI:
    settings = settings or get_settings()
    scenario, prompt = load_scenario(settings.config_dir)
    provider = provider or build_provider(settings)
    limiter = RateLimiter(settings.rate_limit_per_hour)
    max_bytes = settings.max_photo_mb * 1024 * 1024

    app = FastAPI(title=scenario.title, docs_url=None, redoc_url=None)
    background: set[asyncio.Task[None]] = set()

    def fire(coro: Coroutine[Any, Any, None]) -> None:
        """Уведомление в фоне, чтобы не задерживать ответ."""
        task = asyncio.create_task(coro)
        background.add(task)
        task.add_done_callback(background.discard)

    def client_ip(request: Request) -> str:
        return request.client.host if request.client else "?"

    @app.get("/", include_in_schema=False)
    async def index(request: Request) -> FileResponse:
        fire(
            notify_visit(
                settings,
                client_ip(request),
                request.headers.get("user-agent", ""),
                request.headers.get("referer", ""),
                str(request.query_params),
            )
        )
        return FileResponse(STATIC / "index.html")

    @app.get("/api/health")
    async def health() -> dict[str, str]:
        return {"status": "ok", "provider": provider.name}

    def quota(ip: str) -> dict[str, int]:
        return {
            "limit": limiter.per_hour,
            "remaining": limiter.remaining(ip),
            "reset_in": limiter.reset_in(ip),
        }

    def limit_error(ip: str) -> HTTPException:
        minutes = max(1, round(limiter.reset_in(ip) / 60))
        return HTTPException(
            429,
            f"Лимит {limiter.per_hour} разборов в час исчерпан, следующий — через {minutes} мин.",
        )

    @app.get("/api/quota")
    async def get_quota(request: Request) -> dict[str, int]:
        return quota(client_ip(request))

    @app.get("/api/scenario")
    async def get_scenario() -> dict[str, object]:
        return {
            **scenario.model_dump(),
            "max_photos": settings.max_photos,
            "max_photo_mb": settings.max_photo_mb,
        }

    @app.post("/api/analyze")
    async def analyze(
        request: Request,
        photos: Annotated[list[UploadFile], File()],
        answers: Annotated[str, Form()],
        consent: Annotated[bool, Form()] = False,
    ) -> dict[str, object]:
        ip = client_ip(request)
        fire(notify_click(settings, ip, request.headers.get("user-agent", ""), len(photos)))
        if not consent:
            raise HTTPException(400, "Нужно согласие на обработку данных")
        if not limiter.remaining(ip):
            raise limit_error(ip)
        if not 1 <= len(photos) <= settings.max_photos:
            raise HTTPException(400, f"Прикрепите от 1 до {settings.max_photos} фото")
        try:
            raw = json.loads(answers)
            if not isinstance(raw, dict):
                raise AnswersError("Некорректные ответы")
            clean = validate_answers(scenario, raw)
        except (json.JSONDecodeError, AnswersError) as e:
            msg = str(e) if isinstance(e, AnswersError) else "Некорректные ответы"
            raise HTTPException(400, msg) from e

        images: list[bytes] = []
        for photo in photos:
            if photo.size is not None and photo.size > max_bytes:
                raise HTTPException(413, f"Фото больше {settings.max_photo_mb} МБ")
            data = await photo.read(max_bytes + 1)
            if len(data) > max_bytes:
                raise HTTPException(413, f"Фото больше {settings.max_photo_mb} МБ")
            try:
                images.append(
                    await asyncio.to_thread(normalize_image, data, settings.image_max_side)
                )
            except ImageError as e:
                raise HTTPException(400, f"{photo.filename}: {e}") from e

        answers_text = format_answers(scenario, clean)
        # Попытку списываем только за запрос, дошедший до ИИ
        if not limiter.allow(ip):
            raise limit_error(ip)
        started = time.monotonic()
        try:
            analysis = await provider.analyze(prompt, answers_text, images)
        except ProviderError as e:
            logger.error("analyze: %s", e)
            limiter.refund(ip)
            raise HTTPException(502, "ИИ сейчас недоступен, попробуйте через минуту") from e
        info = {
            "provider": provider.name,
            "model": analysis.model,
            "fallback": analysis.fallback,
            "seconds": round(time.monotonic() - started, 1),
            "input_tokens": analysis.input_tokens,
            "output_tokens": analysis.output_tokens,
            "photos": len(images),
        }
        logger.info("analyze: %s", info)

        fire(notify_owner(settings, answers_text, analysis.text, info))
        return {"result": analysis.text, "info": info, "quota": quota(ip)}

    return app


def run() -> None:
    import uvicorn

    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    settings = get_settings()
    uvicorn.run(
        create_app(settings),
        host=settings.host,
        port=settings.port,
        proxy_headers=True,
        forwarded_allow_ips=settings.forwarded_allow_ips,
    )


if __name__ == "__main__":
    run()
