"""Freno de gasto: sin crédito o con el tope diario, el ciclo sigue con el prefiltro."""
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from twn.filter.guard import GuardedClient, LLMUnavailable, SpendState, is_fatal
from twn.filter.llm import LLMError, classify
from twn.filter.pipeline import dry_report

NOW = datetime(2026, 12, 7, 15, 0, tzinfo=timezone.utc)


class ApiError(Exception):
    def __init__(self, msg, status):
        super().__init__(msg)
        self.status_code = status


SIN_CREDITO = ApiError("Your credit balance is too low to access the Anthropic API.", 400)


class Inner:
    """Cliente falso: lanza `error` o devuelve una respuesta con `usage`."""

    def __init__(self, error=None, text='{"results": []}', tin=1_000_000, tout=0):
        self.calls, self.error, self.text, self.tin, self.tout = 0, error, text, tin, tout
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self.create))

    def create(self, **kw):
        self.calls += 1
        if self.error:
            raise self.error
        return SimpleNamespace(stop_reason="end_turn",
                               content=[SimpleNamespace(type="text", text=self.text)],
                               usage=SimpleNamespace(input_tokens=self.tin, output_tokens=self.tout))


def guarded(inner, tmp_path, logs, **kw):
    return GuardedClient(inner, state_path=tmp_path / "spend.json", now=lambda: NOW,
                         log=logs.append, **kw)


def call(client, model="claude-haiku-5-5"):
    return client.beta.messages.create(model=model, max_tokens=10, system=[], messages=[],
                                       output_config={})


def test_errores_fatales():
    assert is_fatal(SIN_CREDITO)
    assert is_fatal(ApiError("invalid x-api-key", 401))
    assert is_fatal(ApiError("forbidden", 403))
    assert not is_fatal(ApiError("prompt too long", 400))
    assert not is_fatal(ApiError("overloaded", 529))
    assert not is_fatal(TimeoutError("timeout"))


def test_sin_credito_un_aviso_y_sin_mas_llamadas(tmp_path):
    inner, logs = Inner(error=SIN_CREDITO), []
    g = guarded(inner, tmp_path, logs)
    for _ in range(3):
        with pytest.raises(LLMUnavailable):
            call(g)
    assert inner.calls == 1          # no reintenta contra la API
    assert len(logs) == 1 and "crédito" in logs[0] and "prefiltro" in logs[0]


def test_pausa_persiste_entre_ejecuciones(tmp_path):
    call_logs = []
    with pytest.raises(LLMUnavailable):
        call(guarded(Inner(error=SIN_CREDITO), tmp_path, call_logs))
    inner2, logs2 = Inner(), []
    with pytest.raises(LLMUnavailable):
        call(guarded(inner2, tmp_path, logs2))    # siguiente ciclo, dentro de la hora
    assert inner2.calls == 0 and len(logs2) == 1 and "pausa" in logs2[0]
    later = GuardedClient(inner2, state_path=tmp_path / "spend.json",
                          now=lambda: NOW.replace(hour=17), log=lambda m: None)
    call(later)                                     # pasada la pausa, vuelve a intentarlo
    assert inner2.calls == 1


def test_error_normal_no_pausa(tmp_path):
    inner, logs = Inner(error=ApiError("overloaded", 529)), []
    g = guarded(inner, tmp_path, logs)
    for _ in range(2):
        with pytest.raises(ApiError):
            call(g)
    assert inner.calls == 2 and logs == [] and g.blocked is None


def test_tope_diario(tmp_path):
    inner, logs = Inner(tin=1_000_000), []          # 1 M tokens de Haiku = 0,10 $
    g = guarded(inner, tmp_path, logs, max_usd_per_day=0.15)
    call(g)
    call(g)                                          # 0,10 < 0,15: aún pasa
    with pytest.raises(LLMUnavailable):
        call(g)                                      # 0,20 >= 0,15: cortado
    assert inner.calls == 2 and len(logs) == 1 and "tope diario" in logs[0]
    assert SpendState(tmp_path / "spend.json").spent_today(NOW) == pytest.approx(0.2)
    # Al día siguiente (UTC) el contador empieza de cero.
    manana = GuardedClient(inner, state_path=tmp_path / "spend.json", max_usd_per_day=0.15,
                           now=lambda: NOW.replace(day=8), log=lambda m: None)
    call(manana)
    assert inner.calls == 3


def test_sin_tope_y_ollama_no_cuentan(tmp_path):
    inner, logs = Inner(), []
    g = guarded(inner, tmp_path, logs, max_usd_per_day=0)   # 0 = sin tope
    for _ in range(5):
        call(g)
    local = guarded(Inner(tin=10**9), tmp_path / "b", logs, max_usd_per_day=0.01)
    for _ in range(3):
        call(local, model="ollama:qwen3:8b")
    assert logs == []


def test_estado_corrupto_no_para(tmp_path):
    (tmp_path / "spend.json").write_text("{no es json", encoding="utf-8")
    call(guarded(Inner(), tmp_path, []))


def test_classify_propaga_llmunavailable(tmp_path):
    g = guarded(Inner(error=SIN_CREDITO), tmp_path, [])
    with pytest.raises(LLMUnavailable):
        classify([{"id": "0", "title": "Nvidia beats", "summary": ""}], "NVDA", ["NVDA"],
                 client=g, model="claude-haiku-5-5")
    assert issubclass(LLMUnavailable, LLMError)


def test_dry_report_sin_credito_muestra_solo_prefiltro(tmp_path):
    logs = []
    g = guarded(Inner(error=SIN_CREDITO), tmp_path, logs)
    items = [{"title": "Nvidia signs supply deal with Microsoft", "summary": "",
              "published_at": "2026-12-07T14:00:00+00:00", "publisher": "X"}]
    for ticker in ("NVDA", "NVDA"):
        lines = dry_report(items, ticker, ["NVDA"], client=g, model="claude-haiku-5-5")
        assert any("Nvidia signs" in l for l in lines)
        assert not any("error" in l for l in lines)
    assert len(logs) == 1
