"""LLM7.io — free API endpoint, no API key needed."""

from __future__ import annotations

import requests

BASE = "https://api.llm7.io/v1/chat/completions"
MODEL = "gurtapi"
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"


def _proxies(use_tor: bool):
    if not use_tor:
        return None
    return {"http": "socks5h://127.0.0.1:9050", "https": "socks5h://127.0.0.1:9050"}


def ask(query: str, history: str = "", use_tor: bool = False) -> str:
    messages = [{"role": "user", "content": query}]

    r = requests.post(
        BASE,
        json={"model": MODEL, "messages": messages,             "max_tokens": 2048, "temperature": 0.3},
        headers={"User-Agent": UA, "Content-Type": "application/json"},
        proxies=_proxies(use_tor),
        timeout=60,
    )
    r.raise_for_status()

    data = r.json()
    try:
        text = data["choices"][0]["message"]["content"].strip()
        if text.startswith('"') and text.endswith('"'):
            text = text[1:-1]
        return text
    except (KeyError, IndexError) as e:
        raise RuntimeError(f"Unexpected response: {data}") from e
