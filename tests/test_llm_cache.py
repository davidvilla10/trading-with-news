"""Caché de clasificaciones y primera pasada barata, con respuestas simuladas."""
import json

from twn.filter.cache import LLMCache, item_key
from twn.filter.llm import Usage
from twn.filter.pipeline import classify_cached, dry_report
from tests.test_llm_classifier import TICKERS, _r, fake_client

HAIKU, OPUS = "claude-haiku-5-5", "claude-opus-5-5"


def _batch(*titles):
    return [{"id": str(i), "title": t, "summary": ""} for i, t in enumerate(titles)]


def test_cache_avoids_paying_twice(tmp_path):
    cache = LLMCache(tmp_path / "c.db")
    batch = _batch("Nvidia delays 10-Q", "Nvidia CEO testifies")
    body = json.dumps({"results": [_r("0"), _r("1", relevant=False, event="otro", direction="neutral")]})
    client, msgs = fake_client(("end_turn", body))
    res, origen, _ = classify_cached(batch, "NVDA", TICKERS, client=client, cache=cache)
    assert len(msgs.calls) == 1 and origen[OPUS] == 2
    # segunda ejecución (otra conexión al mismo fichero): nada que pagar, y con ids nuevos
    cache2 = LLMCache(tmp_path / "c.db")
    batch2 = [{"id": "7", "title": "Nvidia CEO testifies", "summary": ""}]
    res2, origen2, _ = classify_cached(batch2, "NVDA", TICKERS, client=client, cache=cache2)
    assert len(msgs.calls) == 1 and origen2["caché"] == 1
    assert res2["7"].id == "7" and not res2["7"].relevant


def test_cache_key_depends_on_model_and_content():
    k = item_key("NVDA", "t", "s", OPUS)
    assert k != item_key("NVDA", "t", "s", HAIKU) and k != item_key("AMD", "t", "s", OPUS)
    assert k == item_key("NVDA", " t ", "s", OPUS)


def test_first_pass_escalates_only_what_matters():
    batch = _batch("Nvidia delays 10-Q", "Is Nvidia cheap?", "Nvidia mentioned in passing",
                   "Nvidia sponsors a race")
    primera = json.dumps({"results": [
        _r("0", conf=0.9),                                                   # relevante → sube
        _r("1", relevant=False, event="otro", direction="neutral", conf=0.95),  # seguro → se queda
        _r("2", relevant=False, event="otro", direction="neutral", conf=0.5),   # dudoso → sube
        # "3" falta en la respuesta → sube
    ]})
    final = json.dumps({"results": [_r("0", conf=0.85),
                                    _r("2", relevant=False, event="otro", direction="neutral"),
                                    _r("3", relevant=False, event="otro", direction="neutral")]})
    client, msgs = fake_client(("end_turn", primera, 1000, 200), ("end_turn", final, 600, 300))
    u = Usage()
    res, origen, _ = classify_cached(batch, "NVDA", TICKERS, client=client, first_pass_model=HAIKU,
                                     usage=u)
    assert [c["model"] for c in msgs.calls] == [HAIKU, OPUS]
    enviados = json.loads(msgs.calls[1]["messages"][0]["content"].split("\n", 2)[2])
    assert [e["id"] for e in enviados] == ["0", "2", "3"]
    assert origen == {HAIKU: 1, OPUS: 3}
    assert res["0"].confidence == 0.85 and not res["1"].relevant
    assert set(u.by_model) == {HAIKU, OPUS}


def test_dry_report_reuses_cached_groups(tmp_path):
    cache = LLMCache(tmp_path / "c.db")
    items = [{"title": t, "summary": "", "publisher": "X", "published_at": "2026-12-06T15:00:00+00:00"}
             for t in ["Nvidia delays 10-Q filing", "Nvidia's 10-Q is late"]]
    clasif = json.dumps({"results": [_r("0"), _r("1")]})
    grupos = json.dumps({"events": [{"label": "retraso del 10-Q", "ids": ["0", "1"]}]})
    client, msgs = fake_client(("end_turn", clasif), ("end_turn", grupos))
    l1 = dry_report(items, "NVDA", TICKERS, client=client, min_confidence=0.6, cache=cache)
    l2 = dry_report(items, "NVDA", TICKERS, client=client, min_confidence=0.6, cache=cache)
    assert len(msgs.calls) == 2                       # la segunda vez, ni clasificar ni agrupar
    assert "retraso del 10-Q" in "\n".join(l2) and "2 caché" in l2[-1]
    assert "1 eventos relevantes" in l1[-1] and "1 eventos relevantes" in l2[-1]


def test_first_pass_failure_falls_back_to_final_model():
    batch = _batch("Nvidia delays 10-Q")
    client, msgs = fake_client(ConnectionError("dns"), ("end_turn", json.dumps({"results": [_r("0")]})))
    res, origen, _ = classify_cached(batch, "NVDA", TICKERS, client=client, first_pass_model=HAIKU)
    assert res["0"].relevant and origen[OPUS] == 1 and origen["primera pasada falló"] == 1


def test_escalate_below_is_configurable_and_changes_cache_key(monkeypatch):
    import twn.filter.pipeline as pl
    batch = _batch("Tesla Europe registrations fall 20%")
    primera = json.dumps({"results": [_r("0", relevant=False, event="otro", direction="neutral",
                                          conf=0.8)]})
    final = json.dumps({"results": [_r("0", ticker="TSLA", conf=0.75)]})
    # con el umbral por defecto (0,9) un descarte con 0,8 de Haiku sube a Opus
    client, msgs = fake_client(("end_turn", primera), ("end_turn", final))
    res, _, k1 = classify_cached(batch, "TSLA", TICKERS, client=client, first_pass_model=HAIKU)
    assert len(msgs.calls) == 2 and res["0"].relevant
    # con 0,7 se queda en Haiku
    client, msgs = fake_client(("end_turn", primera))
    res, _, k2 = classify_cached(batch, "TSLA", TICKERS, client=client, first_pass_model=HAIKU,
                                 escalate_below=0.7)
    assert len(msgs.calls) == 1 and not res["0"].relevant and k1 != k2
    # cambiar la versión del prompt invalida la caché
    monkeypatch.setattr(pl, "PROMPT_VERSION", 999)
    client, msgs = fake_client(("end_turn", primera))
    _, _, k3 = classify_cached(batch, "TSLA", TICKERS, client=client, first_pass_model=HAIKU,
                               escalate_below=0.7)
    assert k3 != k2


def test_prompt_has_fixed_confidence_scale():
    from twn.filter.llm import SYSTEM
    assert "escala fija" in SYSTEM and "sin compararlo con los demás" in SYSTEM
