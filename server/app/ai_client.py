import json
import urllib.error
import urllib.request

from app.config import AI_API_KEY, AI_API_URL, AI_MODEL


def parse_model_payload(payload: dict) -> tuple[str, list[int]]:
    data = payload
    if "choices" in payload:
        content = payload["choices"][0]["message"]["content"]
        data = json.loads(content)
    if "episode_ids" not in data:
        raise ValueError("Модель не вернула список серий")
    comment = data.get("comment") or ""
    return comment, [int(episode_id) for episode_id in data["episode_ids"]]


def request_episode_ids(catalog_payload: dict) -> tuple[str, list[int]]:
    if not AI_API_URL:
        raise ValueError("Адрес модели не задан")
    url = AI_API_URL
    body = catalog_payload
    if url.rstrip("/").endswith("/chat/completions"):
        body = {
            "model": AI_MODEL or "default",
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "Собери порядок премьер. Верни только JSON "
                        '{"comment":"...","episode_ids":[1]}. '
                        "Не смешивай сезоны одного тайтла и не повторяй серию."
                    ),
                },
                {"role": "user", "content": json.dumps(catalog_payload, ensure_ascii=False)},
            ],
        }
    raw = json.dumps(body).encode("utf-8")
    request = urllib.request.Request(url, data=raw, method="POST")
    request.add_header("Content-Type", "application/json")
    if AI_API_KEY:
        request.add_header("Authorization", f"Bearer {AI_API_KEY}")
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        detail = error.read().decode("utf-8", errors="replace")[:500]
        raise ValueError(f"Модель ответила {error.code}: {detail}") from error
    except urllib.error.URLError as error:
        raise ValueError(f"Модель недоступна: {error.reason}") from error
    return parse_model_payload(payload)
