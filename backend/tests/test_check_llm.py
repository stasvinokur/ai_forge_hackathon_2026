import json
from pathlib import Path
from runpy import run_path

import httpx
import pytest
from pydantic_settings import SettingsConfigDict

from mechanic.infrastructure.settings import Settings

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "check_llm.py"


class _CheckSettings(Settings):
    model_config = SettingsConfigDict(env_file=None, env_prefix="CHECK_LLM_TEST_")


@pytest.mark.parametrize("chat_status", [200, 503])
def test_check_llm_distinguishes_selected_route_from_optional_cloud(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    chat_status: int,
) -> None:
    main = run_path(str(SCRIPT))["main"]
    settings = _CheckSettings(llm_base_url="http://ollama:11434/v1", ollama_api_key=None)
    monkeypatch.setitem(main.__globals__, "Settings", lambda: settings)

    def respond(request: httpx.Request) -> httpx.Response:
        assert request.url.host in {"ollama", "localhost"}
        if request.url.path == "/api/tags":
            return httpx.Response(
                200, json={"models": [{"name": settings.embed_model}]}
            )
        assert request.url.path == "/v1/chat/completions"
        assert json.loads(request.content)["model"] == settings.llm_model
        return httpx.Response(
            chat_status,
            json={
                "choices": [
                    {
                        "message": {
                            "tool_calls": [
                                {
                                    "type": "function",
                                    "function": {
                                        "name": "check_connection",
                                        "arguments": "{}",
                                    },
                                }
                            ]
                        }
                    }
                ],
            },
        )

    client = httpx.Client(transport=httpx.MockTransport(respond))
    monkeypatch.setattr(httpx, "Client", lambda **_: client)
    assert main() == (0 if chat_status == 200 else 1)
    lines = capsys.readouterr().out.splitlines()
    assert lines[0].startswith("OK   Локальный Ollama")
    assert lines[1].startswith(
        ("OK   " if chat_status == 200 else "FAIL ") + "Выбранный маршрут чата"
    )
    assert lines[2].startswith("WARN Прямой вызов облака Ollama")
    assert lines[2].endswith("OLLAMA_API_KEY не задан")
