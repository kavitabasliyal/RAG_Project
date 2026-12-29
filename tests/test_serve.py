from src.api import serve


def test_serve_warms_model_and_listens_on_port(monkeypatch):
    calls = []
    monkeypatch.setenv("PORT", "9123")
    monkeypatch.setattr(serve, "load_embedding_model", lambda: calls.append("model"))
    monkeypatch.setattr(serve.uvicorn, "run", lambda app, **kwargs: calls.append((app, kwargs)))

    serve.main()

    assert calls[0] == "model"
    app, kwargs = calls[1]
    assert app == "src.api.app:app"
    assert kwargs == {"host": "0.0.0.0", "port": 9123, "workers": 1, "proxy_headers": False}


def test_serve_defaults_port(monkeypatch):
    seen = {}
    monkeypatch.delenv("PORT", raising=False)
    monkeypatch.setattr(serve, "load_embedding_model", lambda: None)
    monkeypatch.setattr(serve.uvicorn, "run", lambda app, **kwargs: seen.update(kwargs))

    serve.main()

    assert seen["port"] == serve.DEFAULT_PORT
