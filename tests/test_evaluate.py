"""Comparación de configuraciones del filtro, con respuestas simuladas."""
import json

from twn.filter.evaluate import CONFIGS, compare, load_fixture, report, run_config
from twn.ingest.finnhub import parse_news, to_raw
from tests.test_llm_classifier import TICKERS, _r


class RoutingMessages:
    """Responde según el modelo, para simular que Opus y Haiku discrepan."""

    def __init__(self, by_model):
        self.by_model, self.calls = by_model, []

    def create(self, **kw):
        from types import SimpleNamespace
        self.calls.append(kw)
        ids = [e["id"] for e in json.loads(kw["messages"][0]["content"].split("\n", 2)[2])]
        res = [self.by_model[kw["model"]](i) for i in ids]
        return SimpleNamespace(stop_reason="end_turn",
                               content=[SimpleNamespace(type="text", text=json.dumps({"results": res}))],
                               usage=SimpleNamespace(input_tokens=1000, output_tokens=100))


def _client(by_model):
    from types import SimpleNamespace
    m = RoutingMessages(by_model)
    return SimpleNamespace(beta=SimpleNamespace(messages=m)), m


NEWS = {"NVDA": [{"title": t, "summary": "", "published_at": None, "external_id": str(i)}
                 for i, t in enumerate(["Nvidia delays 10-Q", "Nvidia CEO testifies",
                                        "Nvidia wins Pentagon contract"])]}
NO = dict(relevant=False, event="otro", direction="neutral")


def test_compare_precision_recall_direction():
    opus = lambda i: _r(i) if i in ("0", "1") else _r(i, **NO)
    haiku = lambda i: _r(i, direction="positive") if i in ("0", "2") else _r(i, **NO)
    client, _ = _client({"claude-opus-5-5": opus, "claude-haiku-5-5": haiku})
    ref = run_config(CONFIGS["opus"], NEWS, TICKERS, client=client, effort="low", min_confidence=0.6)
    hk = run_config(CONFIGS["haiku"], NEWS, TICKERS, client=client, effort="low", min_confidence=0.6)
    m = compare(ref, hk)
    assert (m["precision"], m["cobertura"], m["direccion"]) == (0.5, 0.5, 0.0)
    assert m["perdidos"] == [("NVDA", "Nvidia CEO testifies")]
    assert m["sobrantes"] == [("NVDA", "Nvidia wins Pentagon contract")]
    lines = report([ref, hk], {"opus": 0.45, "haiku": 0.03}, per_day=100)
    fila = next(l for l in lines if l.startswith("| haiku |"))
    # 0,03 $ / 3 titulares = 10 $/1000; 100 al día = 1 $/día, 30 $/mes
    assert fila == "| haiku | 3 | 2 | 50% | 50% | 0% | 0.030 $ | 10.00 $/1000 | 1.00 $ | 30.0 $ | ? |"
    assert any("pierde" in l and "CEO testifies" in l for l in lines)


def test_titles_only_config_sends_no_summary():
    client, msgs = _client({"claude-haiku-5-5": lambda i: _r(i, **NO)})
    news = {"NVDA": [{"title": "Nvidia delays 10-Q", "summary": "RESUMEN", "published_at": None,
                      "external_id": "x"}]}
    run_config(CONFIGS["haiku_titulos"], news, TICKERS, client=client, effort="low", min_confidence=0.6)
    assert "RESUMEN" not in msgs.calls[0]["messages"][0]["content"]


def test_fixture_roundtrip(tmp_path):
    raw = [{"id": 5, "headline": "Nvidia delays 10-Q", "summary": "s", "url": "u", "source": "Yahoo",
            "datetime": 1796569192}]
    items = parse_news(json.dumps(raw))
    path = tmp_path / "fx.json"
    path.write_text(json.dumps({"NVDA": [to_raw(it) for it in items]}), encoding="utf-8")
    assert load_fixture(str(path))["NVDA"] == items


def test_sonnet_configs_exist():
    assert CONFIGS["sonnet"].model == "claude-sonnet-5-5" and CONFIGS["sonnet"].first_pass_model is None
    assert CONFIGS["haiku_sonnet"].first_pass_model == "claude-haiku-5-5"


def test_ollama_config_on_the_fly_and_seconds_column():
    from twn.filter.evaluate import Run, get_config
    c = get_config("ollama:qwen3:8b")
    assert c.model == "ollama:qwen3:8b" and c.first_pass_model is None
    assert get_config("haiku_medium").effort == "medium"
    run = Run(c, classified=10)
    lines = report([run], {"ollama:qwen3:8b": 0.0}, seconds={"ollama:qwen3:8b": 25.0})
    fila = next(l for l in lines if l.startswith("| ollama:qwen3:8b |"))
    assert fila.endswith("| 0.000 $ | 0.00 $/1000 | 0.00 $ | 0.0 $ | 2.5 |")
