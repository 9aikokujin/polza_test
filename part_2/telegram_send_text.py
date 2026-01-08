"""
Отправляет текст из .txt файла в Telegram-чат через Bot API.

Пример использования:
  python3 telegram_send_text.py --file path/to/text.txt --token YOUR_BOT_TOKEN --chat-id YOUR_CHAT_ID

Или через переменные окружения:
  export TELEGRAM_BOT_TOKEN="your_bot_token"
  export TELEGRAM_CHAT_ID="your_chat_id"
  python3 telegram_send_text.py --file path/to/text.txt

Обязательные параметры:
  --token / TELEGRAM_BOT_TOKEN - токен вашего Telegram бота (получить у @BotFather)
  --chat-id / TELEGRAM_CHAT_ID - ID вашего чата (куда отправлять сообщения)
  --file - путь к текстовому файлу для отправки

Примечание: 
  Для удобства тестирования развернул собственного бота @my_testpolza_bot - Токен прикрепил в сообщении.
  От вас потребуется только получить chat_id из скрипта telegram_get_chat_id.py.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path


API_BASE = "https://api.telegram.org"
MAX_MESSAGE_LEN = 4096
DEFAULT_LOG_FILE = "telegram_send_text.log"


def env_int(name: str, default: int) -> int:
    """Безопасно читает int из окружения."""
    value = os.getenv(name)
    if value is None:
        return default
    try:
        return int(value)
    except ValueError:
        return default


def env_float(name: str, default: float) -> float:
    """Безопасно читает float из окружения."""
    value = os.getenv(name)
    if value is None:
        return default
    try:
        return float(value)
    except ValueError:
        return default


def split_message(text: str, limit: int = MAX_MESSAGE_LEN) -> list[str]:
    """Разбивает текст на части, стараясь резать по последнему пробелу."""
    if len(text) <= limit:
        return [text]

    chunks: list[str] = []
    remaining = text
    while remaining:
        if len(remaining) <= limit:
            chunks.append(remaining)
            break

        # Стараемся резать по последнему пробелу, чтобы сохранить читаемость.
        cut = remaining.rfind(" ", 0, limit + 1)
        if cut <= 0:
            cut = limit
        elif cut < limit:
            # Если пробел помещается, оставляем его в конце текущего чанка.
            cut += 1
        chunk = remaining[:cut]
        chunks.append(chunk)
        remaining = remaining[cut:]
    return chunks


def send_message(token: str, chat_id: str, text: str, timeout: int) -> dict:
    """Отправляет одно сообщение и возвращает ответ API как словарь."""
    url = f"{API_BASE}/bot{token}/sendMessage"
    payload = {
        "chat_id": chat_id,
        "text": text,
        "disable_web_page_preview": True,
    }
    # Отправляем form-urlencoded, как ожидает Bot API.
    data = urllib.parse.urlencode(payload).encode("utf-8")
    request = urllib.request.Request(url, data=data)
    with urllib.request.urlopen(request, timeout=timeout) as response:
        body = response.read().decode("utf-8")
    return json.loads(body)


def compute_backoff_delay(attempt: int, base: float, cap: float) -> float:
    """Считает задержку для ретрая по формуле экспоненциального бэкоффа."""
    delay = base * (2 ** attempt)
    return min(delay, cap)


def setup_logger(log_file: str) -> logging.Logger:
    """Создает логер с выводом в файл и консоль."""
    logger = logging.getLogger("telegram_send_text")
    logger.setLevel(logging.INFO)
    logger.propagate = False

    if logger.handlers:
        for handler in list(logger.handlers):
            logger.removeHandler(handler)

    formatter = logging.Formatter("%(asctime)s | %(levelname)s | %(message)s")
    log_path = Path(log_file)
    if not log_path.is_absolute():
        log_path = Path(__file__).resolve().parent / log_path
    log_path.parent.mkdir(parents=True, exist_ok=True)

    file_handler = logging.FileHandler(log_path, encoding="utf-8")
    file_handler.setFormatter(formatter)

    stream_handler = logging.StreamHandler()
    stream_handler.setFormatter(formatter)

    logger.addHandler(file_handler)
    logger.addHandler(stream_handler)
    logger.info(f"Логирование в файл: {log_path}")
    return logger


def send_with_retries(
    token: str,
    chat_id: str,
    text: str,
    timeout: int,
    max_retries: int,
    backoff_base: float,
    backoff_max: float,
    logger: logging.Logger,
) -> bool:
    """Отправляет сообщение с ретраями при временных ошибках и 429."""
    attempt = 0
    while True:
        try:
            result = send_message(token, chat_id, text, timeout)
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")
            should_retry = exc.code == 429 or 500 <= exc.code < 600
            if should_retry and attempt < max_retries:
                delay = compute_backoff_delay(attempt, backoff_base, backoff_max)
                logger.warning(
                    f"HTTP {exc.code} при отправке, ретрай {attempt + 1}/{max_retries} через {delay:.1f}s: {detail}"
                )
                time.sleep(delay)
                attempt += 1
                continue
            logger.error(f"Telegram API HTTP ошибка: {detail}")
            return False
        except urllib.error.URLError as exc:
            if attempt < max_retries:
                delay = compute_backoff_delay(attempt, backoff_base, backoff_max)
                logger.warning(
                    f"Сетевая ошибка при отправке, ретрай {attempt + 1}/{max_retries} через {delay:.1f}s: {exc}"
                )
                time.sleep(delay)
                attempt += 1
                continue
            logger.error(f"Сетевая ошибка при отправке: {exc}")
            return False

        if result.get("ok"):
            return True

        error_code = result.get("error_code")
        if error_code in (429,) or (isinstance(error_code, int) and error_code >= 500):
            if attempt < max_retries:
                retry_after = result.get("parameters", {}).get("retry_after")
                delay = compute_backoff_delay(attempt, backoff_base, backoff_max)
                # Учитываем рекомендацию Telegram для 429, если она больше бэкоффа.
                if isinstance(retry_after, int) and retry_after > delay:
                    delay = float(retry_after)
                logger.warning(
                    f"Telegram API ошибка {error_code}, ретрай {attempt + 1}/{max_retries} через {delay:.1f}s: {result.get('description')}"
                )
                time.sleep(delay)
                attempt += 1
                continue

        logger.error(f"Telegram API ответ не ok: {result}")
        return False


def main() -> int:
    """Читает файл и отправляет его содержимое в Telegram."""
    parser = argparse.ArgumentParser(description="Отправить текстовый файл в Telegram.")
    parser.add_argument("--file", required=True, help="Путь к .txt файлу для отправки.")
    parser.add_argument("--token", default=os.getenv("TELEGRAM_BOT_TOKEN"), help="Токен бота.")
    parser.add_argument("--chat-id", default=os.getenv("TELEGRAM_CHAT_ID"), help="ID чата.")
    parser.add_argument("--timeout", type=int, default=15, help="HTTP таймаут в секундах.")
    parser.add_argument(
        "--retries",
        type=int,
        default=env_int("TELEGRAM_MAX_RETRIES", 3),
        help="Количество ретраев при временных ошибках.",
    )
    parser.add_argument(
        "--backoff-base",
        type=float,
        default=env_float("TELEGRAM_BACKOFF_BASE", 1.0),
        help="Базовая задержка для экспоненциального бэкоффа.",
    )
    parser.add_argument(
        "--backoff-max",
        type=float,
        default=env_float("TELEGRAM_BACKOFF_MAX", 30.0),
        help="Максимальная задержка для бэкоффа.",
    )
    parser.add_argument(
        "--log-file",
        default=os.getenv("TELEGRAM_LOG_FILE", DEFAULT_LOG_FILE),
        help="Файл для логов.",
    )
    args = parser.parse_args()

    try:
        logger = setup_logger(args.log_file)
    except OSError as exc:
        print(f"Не удалось настроить логер: {exc}", file=sys.stderr)
        return 2

    if args.retries < 0:
        logger.error("Количество ретраев не может быть отрицательным.")
        return 2
    if args.timeout <= 0:
        logger.error("HTTP таймаут должен быть больше нуля.")
        return 2
    if args.backoff_base <= 0 or args.backoff_max <= 0:
        logger.error("Параметры бэкоффа должны быть больше нуля.")
        return 2

    if not args.token:
        logger.error("Не указан токен бота. Используйте --token или TELEGRAM_BOT_TOKEN.")
        return 2
    if not args.chat_id:
        logger.error("Не указан chat id. Используйте --chat-id или TELEGRAM_CHAT_ID.")
        return 2

    try:
        with open(args.file, "r", encoding="utf-8") as handle:
            text = handle.read()
    except OSError as exc:
        logger.error(f"Не удалось прочитать файл: {exc}")
        return 2

    if not text.strip():
        logger.error("Файл пустой или содержит только пробелы.")
        return 2

    # Telegram ограничивает длину сообщения, поэтому может понадобиться несколько отправок.
    chunks = split_message(text)
    logger.info(f"Подготовлено чанков: {len(chunks)}")
    for idx, chunk in enumerate(chunks, start=1):
        logger.info(f"Отправка чанка {idx}/{len(chunks)} (длина {len(chunk)})")
        ok = send_with_retries(
            args.token,
            args.chat_id,
            chunk,
            args.timeout,
            args.retries,
            args.backoff_base,
            args.backoff_max,
            logger,
        )
        if not ok:
            logger.error(f"Остановка после ошибки на чанке {idx}/{len(chunks)}.")
            return 1

    logger.info(f"Отправлено {len(chunks)} сообщение(й) в чат {args.chat_id}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
