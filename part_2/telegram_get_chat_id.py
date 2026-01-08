# Мини-скрипт для получения chat_id из Telegram через Bot API.
"""
Получает chat_id из последних обновлений Telegram Bot API.

Пример:
  export TELEGRAM_BOT_TOKEN="your_token"
  python3 telegram_get_chat_id.py
"""

import json
import os
import sys
import urllib.request


def main():
    token = os.getenv("TELEGRAM_BOT_TOKEN")
    if not token:
        print("Ошибка: Не указан токен. Установите TELEGRAM_BOT_TOKEN", file=sys.stderr)
        sys.exit(1)

    url = f"https://api.telegram.org/bot{token}/getUpdates"
    
    try:
        with urllib.request.urlopen(url) as response:
            data = json.loads(response.read().decode("utf-8"))
    except Exception as e:
        print(f"Ошибка: {e}", file=sys.stderr)
        sys.exit(1)

    if not data.get("ok"):
        print(f"Ошибка: {data.get('description', 'Неизвестная ошибка')}", file=sys.stderr)
        sys.exit(1)

    updates = data.get("result", [])
    if not updates:
        print("Нет обновлений. Отправьте сообщение боту и попробуйте снова.", file=sys.stderr)
        sys.exit(1)

    seen = set()
    for update in updates:
        message = update.get("message") or update.get("channel_post")
        if not message:
            continue
        
        chat = message.get("chat")
        if not chat:
            continue
        
        chat_id = chat.get("id")
        if chat_id and chat_id not in seen:
            seen.add(chat_id)
            
            # Формируем имя пользователя/чата
            name_parts = []
            
            # Для личного чата
            if chat.get("first_name"):
                name = chat.get("first_name", "")
                if chat.get("last_name"):
                    name += f" {chat.get('last_name')}"
                name_parts.append(name)
            # Для группы/канала
            elif chat.get("title"):
                name_parts.append(chat.get("title"))
            
            # Username
            if chat.get("username"):
                name_parts.append(f"@{chat.get('username')}")
            
            # Формируем строку вывода
            if name_parts:
                name_str = " | ".join(name_parts)
                print(f"{name_str} | {chat_id}")
            else:
                print(chat_id)


if __name__ == "__main__":
    main()
