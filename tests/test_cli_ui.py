import pytest

from oeis_matcher import cli, web


@pytest.mark.parametrize(
    ("argv", "expected"),
    [
        (["ui"], {"host": "127.0.0.1", "port": None, "open_browser": True}),
        (
            ["ui", "--host", "localhost", "--port", "9876", "--no-browser"],
            {"host": "localhost", "port": 9876, "open_browser": False},
        ),
    ],
)
def test_ui_launcher(monkeypatch, argv, expected):
    calls = []
    monkeypatch.setattr(web, "serve", lambda **kwargs: calls.append(kwargs))

    assert cli.main(argv) == 0
    assert calls == [expected]


def test_ui_rejects_non_loopback_host():
    with pytest.raises(SystemExit):
        cli.main(["ui", "--host", "0.0.0.0"])


def test_launch_reuses_running_ui(monkeypatch):
    import threading

    with web.make_server(port=0) as existing:
        thread = threading.Thread(target=existing.serve_forever, daemon=True)
        thread.start()
        opened = []
        monkeypatch.setattr(web, "_open_browser", opened.append)
        try:
            assert cli.main(["ui", "--port", str(existing.server_port)]) == 0
            assert opened == [f"http://127.0.0.1:{existing.server_port}/"]
        finally:
            existing.shutdown()
            thread.join()
