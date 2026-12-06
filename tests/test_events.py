"""Agrupación de titulares relevantes por evento, con respuestas simuladas."""
import json

from twn.filter.events import group_relevant, parse_groups
from tests.test_llm_classifier import TICKERS, _r, fake_client


def test_parse_groups_validates():
    text = json.dumps({"events": [
        {"label": "retraso 10-Q", "ids": ["2", "0", "0", "99"]},   # repetido e inexistente fuera
        {"label": "otro", "ids": ["0", "3"]},                         # "0" ya usado → solo "3"
    ]})
    assert parse_groups(text, ["0", "1", "2", "3"]) == [
        ("retraso 10-Q", ["0", "2"]), ("", ["1"]), ("otro", ["3"])]
    assert parse_groups("basura", ["0", "1"]) == [("", ["0"]), ("", ["1"])]


def test_group_relevant_skips_call_for_one_and_survives_errors():
    client, msgs = fake_client()
    assert group_relevant([{"id": "0", "title": "a"}], "NVDA", client=client) == ([("", ["0"])], None)
    assert msgs.calls == []
    client, _ = fake_client(ConnectionError("dns"))
    grupos, err = group_relevant([{"id": "0", "title": "a"}, {"id": "1", "title": "b"}], "NVDA",
                                 client=client)
    assert grupos == [("", ["0"]), ("", ["1"])] and "ConnectionError" in err


def test_dry_report_groups_only_relevant_across_batches():
    from twn.filter.pipeline import dry_report
    titulos = ["Nvidia delays 10-Q filing", "Nvidia's 10-Q is late: what to know",
               "Nvidia misses 10-Q deadline, cites material weakness",
               "Warren mocks Jensen Huang", "Nvidia: Cerebras IPO filing"]
    items = [{"title": t, "summary": "", "publisher": "X", "published_at": "2026-12-06T15:00:00+00:00"}
             for t in titulos]
    clasif = json.dumps({"results": [_r("0", conf=0.8), _r("1", conf=0.7), _r("2", conf=0.95),
                                     _r("3", relevant=False, event="otro", direction="neutral"),
                                     _r("4", relevant=False, event="otro", direction="neutral")]})
    grupos = json.dumps({"events": [{"label": "retraso del 10-Q", "ids": ["0", "1", "2"]}]})
    client, msgs = fake_client(("end_turn", clasif), ("end_turn", grupos))
    lines = dry_report(items, "NVDA", TICKERS, client=client, min_confidence=0.6)
    # al agrupador solo llegan los relevantes
    enviados = json.loads(msgs.calls[1]["messages"][0]["content"].split("\n", 2)[2])
    assert [e["id"] for e in enviados] == ["0", "1", "2"]
    cabeza = [l for l in lines if "RELEVANTE" in l]
    assert len(cabeza) == 1 and "material weakness" in cabeza[0]
    assert "(+2 del mismo evento: retraso del 10-Q)" in cabeza[0]
    assert not any("≡" in l and ("Warren" in l or "Cerebras" in l) for l in lines)
    assert "1 eventos relevantes" in lines[-1]
