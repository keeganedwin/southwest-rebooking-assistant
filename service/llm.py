"""Minimal OpenRouter client using only the standard library."""
import json
import time
import urllib.error
import urllib.request

from db import setting

URL = "https://openrouter.ai/api/v1/chat/completions"
DEFAULT_MODEL = "anthropic/claude-haiku-5.5"  # Cheap enough to run for every booking.
FATAL = {401, 402, 403, 404}  # Bad key, no credit, not allowed, unknown model.


class ModelError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status, self.message = status, message


def model_name():
    return setting("OPENROUTER_MODEL") or DEFAULT_MODEL


def ask(system, user, attempts=3):
    """One chat completion. Returns the model's text."""
    key = setting("OPENROUTER_API_KEY")
    if not key:
        raise ModelError(401, "OPENROUTER_API_KEY is missing from .env")
    body = {"model": model_name(), "max_tokens": 1500,
            "messages": [{"role": "system", "content": system},
                         {"role": "user", "content": user}]}
    request = urllib.request.Request(
        URL, data=json.dumps(body).encode(),
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json",
                 "User-Agent": "rebooking-service"})
    for attempt in range(1, attempts + 1):
        try:
            with urllib.request.urlopen(request, timeout=90) as response:
                reply = json.load(response)
            return reply["choices"][0]["message"]["content"] or ""
        except urllib.error.HTTPError as error:
            failure = ModelError(error.code, error.read().decode(errors="replace")[:300])
        except (urllib.error.URLError, TimeoutError, KeyError, ValueError) as error:
            failure = ModelError(0, f"No usable reply: {error}")
        if failure.status in FATAL or attempt == attempts:
            raise failure
        time.sleep(2 * attempt)
