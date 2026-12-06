"""Backend local y gratuito con Ollama (https://ollama.com), intercambiable con Claude.

Un modelo se elige con el prefijo "ollama:", por ejemplo "ollama:qwen3:8b". Ollama corre en
la misma máquina (o en otra de tu red) y no cuesta nada por llamada; a cambio, en CPU es lento
y los modelos pequeños clasifican peor que Claude: mídelo con run_eval.py antes de usarlo.

Sin dependencias nuevas: usa la API HTTP de Ollama (/api/chat) con urllib y su salida
estructurada (format = JSON Schema). Devuelve objetos con la misma forma que la respuesta de
Anthropic que usa call_json (stop_reason, content[].text, usage), así el resto no cambia.
"""
from __future__ import annotations
import json
import os
import urllib.request
from types import SimpleNamespace

PREFIX = "ollama:"
DEFAULT_HOST = "http://localhost:11434"


def is_ollama(model: str) -> bool:
    return (model or "").startswith(PREFIX)


class OllamaMessages:
    def __init__(self, host: str, timeout: float, opener=urllib.request.urlopen):
        self.host, self.timeout, self._open = host.rstrip("/"), timeout, opener

    def create(self, *, model: str, max_tokens: int, system, messages, output_config: dict, **_):
        sys_text = system if isinstance(system, str) else "\n".join(b["text"] for b in system)
        body = {
            "model": model[len(PREFIX):],
            "messages": [{"role": "system", "content": sys_text}] + list(messages),
            "format": output_config["format"]["schema"],
            "stream": False,
            "think": False,                                  # más rápido; clasificar es sencillo
            "options": {"temperature": 0, "num_predict": max_tokens},
        }
        req = urllib.request.Request(f"{self.host}/api/chat", data=json.dumps(body).encode("utf-8"),
                                     headers={"Content-Type": "application/json"})
        with self._open(req, timeout=self.timeout) as r:
            data = json.loads(r.read().decode("utf-8"))
        stop = "max_tokens" if data.get("done_reason") == "length" else "end_turn"
        text = (data.get("message") or {}).get("content", "")
        usage = SimpleNamespace(input_tokens=int(data.get("prompt_eval_count") or 0),
                                output_tokens=int(data.get("eval_count") or 0))
        return SimpleNamespace(stop_reason=stop, content=[SimpleNamespace(type="text", text=text)],
                               usage=usage)


class RoutingClient:
    """Cliente único: los modelos "ollama:..." van a Ollama y el resto a Anthropic.

    El cliente de Anthropic solo se crea si hace falta (sin clave, Ollama funciona igual).
    """

    def __init__(self, anthropic_factory=None, host: str | None = None, timeout: float = 600,
                 opener=urllib.request.urlopen):
        self._factory = anthropic_factory
        self._anthropic = None
        self._ollama = OllamaMessages(host or os.environ.get("OLLAMA_HOST") or DEFAULT_HOST,
                                      timeout, opener)
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create))

    def _create(self, **kw):
        if is_ollama(kw.get("model", "")):
            return self._ollama.create(**kw)
        if self._anthropic is None:
            if self._factory is None:
                raise RuntimeError("falta ANTHROPIC_API_KEY para usar un modelo de Claude")
            self._anthropic = self._factory()
        return self._anthropic.beta.messages.create(**kw)
