from twn.config import load_settings


def test_sin_variables_usa_settings():
    base = load_settings(environ={})
    assert base["llm"]["model"]


def test_variable_cambia_solo_el_modelo():
    base = load_settings(environ={})
    cfg = load_settings(environ={"TWN_LLM_MODEL": " ollama:qwen3:8b ", "OTRA": "x"})
    assert cfg["llm"]["model"] == "ollama:qwen3:8b"
    assert cfg["risk"] == base["risk"] and cfg["alerts"] == base["alerts"]


def test_primera_pasada_vacia_desactiva():
    cfg = load_settings(environ={"TWN_LLM_FIRST_PASS_MODEL": ""})
    assert cfg["llm"]["first_pass_model"] == ""
