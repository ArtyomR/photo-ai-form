# photo-ai-form

Страница для сайта: пользователь прикрепляет 1–3 фото, отвечает на пару вопросов — vision-модель
возвращает разбор по готовому промпту. Демо-сценарий — «разбор интерьера», меняется без правки кода.
https://photo-ai-form.onrender.com/

## Что умеет
- Форма из конфигурации: вопросы (`select` / `text` / `textarea`), заголовки и согласие — в
  [config/scenario.json](config/scenario.json), промпт — в [config/prompt.md](config/prompt.md).
- Фото: проверка, что это действительно JPG/PNG/WEBP, уменьшение до 1280 px, удаление EXIF
  (геометок). На сервере фото не сохраняются.
- Провайдеры ИИ:
  - `openrouter` — бесплатные vision-модели с автоматическим переключением при сбое
    (по умолчанию `google/gemma-4-31b-it:free` → `nvidia/nemotron-3.5-super-vl:free` → `google/gemma-4-26b-a4b-it:free`)
    или любая платная (GPT, Claude, Gemini) — одной строкой в `.env`;
  - `gigachat` — `GigaChat-2-Pro` / `GigaChat-2-Max` (данные остаются в РФ); файлы удаляются
    из хранилища GigaChat сразу после ответа;
  - `mock` — без ключей, для проверки вёрстки.
- Согласие на обработку данных, лимит 5 разборов в час с одного IP (`RATE_LIMIT_PER_HOUR`, остаток виден на странице), ограничения размера и числа фото.
- Необязательная копия ответов и разбора владельцу в Telegram.
- Встраивается в любой сайт (в т.ч. Tilda, WordPress): отдельный поддомен или `<iframe>`.

## Запуск
```bash
uv sync
cp .env.example .env        # выбрать LLM_PROVIDER и вписать ключ
uv run photo-ai-form        # http://127.0.0.1:8000
```

Тесты и линт:
```bash
uv run pytest
uv run ruff check .
```

## Встраивание
```html
<iframe src="https://ai.example.ru/" style="width:100%;min-height:900px;border:0"></iframe>
```
В продакшене — за nginx с HTTPS (`uvicorn` слушает 127.0.0.1:8000).

## Персональные данные
Фото людей — персональные данные (152-ФЗ). В форме есть согласие. Отправка в зарубежную
модель (OpenRouter) — трансграничная передача; если это критично — провайдер `gigachat`.

## API
- `GET /api/scenario` — вопросы и тексты формы (без промпта).
- `POST /api/analyze` — `multipart/form-data`: `photos` (1–3 файла), `answers` (JSON), `consent=true`
  → `{"result": "<markdown>", "info": {...}}`, где `info` — как отработала модель: `provider`,
  `model` (какая ответила), `fallback` (ответила запасная), `seconds`, `input_tokens`,
  `output_tokens`, `photos`. Те же сведения показываются под разбором, пишутся в лог и в Telegram.
- `GET /api/health` — статус и активный провайдер.
