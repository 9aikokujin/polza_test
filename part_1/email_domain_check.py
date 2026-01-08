"""
Проверка MX-записей доменов из списка email-адресов.

Короткая инструкция по запуску:
- Требуется Python 3.8+ (достаточно стандартной библиотеки, без установок).
- Запуск с аргументами:
  python3 email_domain_check.py user@example.com test@gmail.com
- Запуск из файла (один email на строку, UTF-8):
  python3 email_domain_check.py -f emails_test.txt
- Запуск через stdin:
  cat emails_test.txt | python3 email_domain_check.py
"""

import argparse
import random
import socket
import struct
import sys
from typing import Dict, List, Optional, Tuple

STATUS_VALID = "домен валиден"
STATUS_NO_DOMAIN = "домен отсутствует"
STATUS_BAD_MX = "MX-записи отсутствуют или некорректны"

DNS_PORT = 53
DNS_SERVERS = ["8.8.8.8", "1.1.1.1"]


def normalize_domain(email: str) -> Optional[str]:
    """Возвращает нормализованный домен или None, если email некорректен."""
    email = email.strip()
    if not email or "@" not in email:
        return None
    local, domain = email.rsplit("@", 1)
    if not local or not domain:
        return None
    domain = domain.strip().strip(".")
    if not domain:
        return None
    try:
        return domain.encode("idna").decode("ascii").lower()
    except UnicodeError:
        return None


def build_dns_query(domain: str, query_id: int) -> bytes:
    """Создает простой DNS-запрос для MX записей."""
    # Заголовок: ID, флаги (RD=1), 1 вопрос, остальное 0
    header = struct.pack("!HHHHHH", query_id, 0x0100, 1, 0, 0, 0)
    
    # Кодируем домен
    qname = b""
    for part in domain.split("."):
        qname += struct.pack("!B", len(part)) + part.encode("ascii")
    qname += b"\x00"
    
    # Вопрос: тип MX (15), класс IN (1)
    question = qname + struct.pack("!HH", 15, 1)
    
    return header + question


def parse_dns_response(data: bytes, query_id: int) -> Tuple[bool, bool]:
    """Парсит DNS-ответ. Возвращает (есть_записи, домен_не_существует)."""
    if len(data) < 12:
        return False, False
    
    resp_id, flags, qdcount, ancount = struct.unpack("!HHHH", data[:8])
    if resp_id != query_id:
        return False, False
    
    rcode = flags & 0x000F
    if rcode == 3:  # NXDOMAIN
        return False, True
    
    if rcode != 0:
        return False, False
    
    # Пропускаем вопросы
    offset = 12
    for _ in range(qdcount):
        while offset < len(data) and data[offset] != 0:
            if data[offset] & 0xC0 == 0xC0:  # указатель
                offset += 2
                break
            offset += data[offset] + 1
        else:
            offset += 1
        if offset + 4 > len(data):
            return False, False
        offset += 4  # тип + класс
    
    # Проверяем ответы на наличие MX записей
    for _ in range(ancount):
        if offset >= len(data):
            break
        # Пропускаем имя
        while offset < len(data):
            if data[offset] & 0xC0 == 0xC0:  # указатель
                offset += 2
                break
            if data[offset] == 0:
                offset += 1
                break
            offset += data[offset] + 1
        
        if offset + 10 > len(data):
            break
        
        rtype, rclass, _, rdlength = struct.unpack("!HHIH", data[offset:offset+10])
        offset += 10
        
        if rtype == 15 and rclass == 1:  # MX, IN
            return True, False
        
        if offset + rdlength > len(data):
            break
        offset += rdlength
    
    return False, False


def check_mx(domain: str) -> str:
    """Проверяет MX-записи домена."""
    query_id = random.randint(1, 65535)
    query = build_dns_query(domain, query_id)
    
    for dns_server in DNS_SERVERS:
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.settimeout(3)
            sock.sendto(query, (dns_server, DNS_PORT))
            response, _ = sock.recvfrom(512)
            sock.close()
            
            has_mx, nxdomain = parse_dns_response(response, query_id)
            if nxdomain:
                return STATUS_NO_DOMAIN
            if has_mx:
                return STATUS_VALID
        except Exception:
            continue
    
    # Если MX не найдены, проверяем существование домена
    try:
        socket.getaddrinfo(domain, None)
        return STATUS_BAD_MX
    except socket.gaierror:
        return STATUS_NO_DOMAIN
    except Exception:
        return STATUS_BAD_MX


def collect_emails(args: argparse.Namespace) -> List[str]:
    """Собирает email-адреса из файла, аргументов или stdin."""
    if args.file:
        with open(args.file, "r", encoding="utf-8") as handle:
            lines = handle.read().splitlines()
    elif args.emails:
        lines = args.emails
    else:
        lines = [line.rstrip("\n") for line in sys.stdin]
    
    return [line.strip() for line in lines if line.strip()]


def main() -> int:
    """Точка входа CLI."""
    parser = argparse.ArgumentParser(
        description="Проверка MX-записей доменов из списка email-адресов."
    )
    parser.add_argument(
        "emails",
        nargs="*",
        help="Список email-адресов (если не указаны, читаем stdin)",
    )
    parser.add_argument(
        "-f",
        "--file",
        help="Файл со списком email-адресов (по одному на строку)",
    )
    args = parser.parse_args()
    
    emails = collect_emails(args)
    if not emails:
        parser.error("Не указаны email-адреса")
    
    domain_cache: Dict[str, str] = {}
    
    for email in emails:
        domain = normalize_domain(email)
        if not domain:
            status = STATUS_NO_DOMAIN
        elif domain in domain_cache:
            status = domain_cache[domain]
        else:
            status = check_mx(domain)
            domain_cache[domain] = status
        print(f"{email}: {status}")
    
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
