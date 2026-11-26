"""Сквозные проверки рабочих маршрутов с Mock ML и Mock ТОиР через ASGI."""

import json
from collections import deque
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from secrets import token_urlsafe

import httpx
import pymupdf
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import JsonValue, SecretStr

from mechanic.application.ports import (
    LLMMessage,
    LLMResult,
    LLMTool,
    LLMToolCall,
    LLMUsage,
)
from mechanic.bootstrap import build_app
from mechanic.infrastructure.pdf_renderer import PdfPageRenderer
from mechanic.infrastructure.persistence.database import Database
from mechanic.infrastructure.settings import Settings

VEHICLE, SESSION = "T792HO98", "S-0043"
PDF = Path(__file__).resolve().parents[3] / "data" / "manuals" / "yamz236_rk.pdf"
PRESSURE = "yamz236_re:019:02"


class ScriptedLLM:
    def __init__(self) -> None:
        self.steps: deque[tuple[LLMToolCall, ...]] = deque()

    async def chat(
        self,
        messages: Sequence[LLMMessage],
        tools: Sequence[LLMTool] = (),
        tool_choice: str = "auto",
    ) -> LLMResult:
        return LLMResult(
            None, self.steps.popleft(), LLMUsage(5, 2, 1, Decimal("0.001")), 1.0
        )


class MockTransport(httpx.ASGITransport):
    def __init__(self, app: FastAPI) -> None:
        super().__init__(app=app)
        self.status: int | None = None
        self.requests: list[httpx.Request] = []

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.status is not None:
            return httpx.Response(self.status)
        return await super().handle_async_request(request)


@dataclass
class Workshop:
    app: FastAPI
    settings: Settings
    llm: ScriptedLLM
    ml: MockTransport
    toir: MockTransport
    password: str
    chief_password: str

    def login(self, client: TestClient, *, chief: bool = False) -> None:
        response = client.post(
            "/api/auth/login",
            json={
                "login": "chief-test" if chief else "mechanic-test",
                "password": self.chief_password if chief else self.password,
            },
        )
        assert response.status_code == 200
        assert (
            client.post("/api/auth/consent", json={"accepted": True}).status_code == 200
        )


@pytest.fixture
def workshop(
    tmp_path: Path, settings: Settings, mock_ml_app: FastAPI, mock_toir_app: FastAPI
) -> Workshop:
    password, chief_password = token_urlsafe(32), token_urlsafe(32)
    config = settings.model_copy(
        update={
            "database_path": tmp_path / "mechanic.sqlite",
            "auth_secret": SecretStr(token_urlsafe(32)),
            "mechanic_login": "mechanic-test",
            "mechanic_password": SecretStr(password),
            "chief_login": "chief-test",
            "chief_password": SecretStr(chief_password),
        }
    )
    llm, ml, toir = (
        ScriptedLLM(),
        MockTransport(mock_ml_app),
        MockTransport(mock_toir_app),
    )
    app = build_app(config, llm=llm, ml_transport=ml, toir_transport=toir)
    return Workshop(app, config, llm, ml, toir, password, chief_password)


@pytest.fixture
def client(workshop: Workshop) -> Iterator[TestClient]:
    with TestClient(workshop.app) as client:
        workshop.login(client)
        yield client


def _call(name: str, **args: JsonValue) -> LLMToolCall:
    return LLMToolCall(
        id=name, name=name, arguments=json.dumps(args, ensure_ascii=False)
    )


def _chat(
    client: TestClient,
    *,
    message: str = "Получить результат диагностики",
    vehicle_id: str = VEHICLE,
    session_id: str = SESSION,
    draft_requested: bool = False,
) -> list[tuple[str, dict]]:
    with client.stream(
        "POST",
        "/api/chat",
        json={
            "vehicle_id": vehicle_id,
            "session_id": session_id,
            "message": message,
            "draft_requested": draft_requested,
        },
    ) as response:
        assert response.status_code == 200
        assert response.headers["content-type"].split(";")[0] == "text/event-stream"
        events = [
            (event.removeprefix("event: "), json.loads(data.removeprefix("data: ")))
            for frame in response.read().decode().replace("\r\n", "\n").split("\n\n")
            if frame.startswith("event: ")
            for event, data in [frame.splitlines()]
        ]
    assert events[-1][0] == "done"
    return events


def _draft_turn(client: TestClient, workshop: Workshop) -> list[tuple[str, dict]]:
    workshop.llm.steps.extend(
        [
            (_call("get_diagnosis", session_id=SESSION),),
            (_call("read_page", doc_id="yamz236_re", pdf_page=19),),
            (
                _call(
                    "draft_ticket",
                    conclusion="Проверка выявила признаки низкого давления масла.",
                    operations=["Проверить давление масла на прогретом двигателе."],
                    evidence_ids=[PRESSURE],
                ),
            ),
            (
                _call(
                    "final_answer",
                    kind="diagnostic",
                    sections={
                        "observations": "Давление масла требует проверки.",
                        "checks": "На прогретом двигателе сверить давление с 400–700 кПа при 2100 об/мин.",
                    },
                    evidence_ids=[PRESSURE],
                ),
            ),
        ]
    )
    return _chat(client, draft_requested=True)


def _draft_path(client: TestClient, workshop: Workshop) -> str:
    draft = dict(_draft_turn(client, workshop))["ticket_draft"]
    return f"/api/tickets/drafts/{draft['draft_id']}"


def test_c1_verdict_and_shield_before_answer_and_confirm_once(
    client: TestClient, workshop: Workshop
) -> None:
    events = _draft_turn(client, workshop)
    assert [event for event, _ in events] == [
        "tool_started",
        "verdict",
        "injection_warning",
        "tool_started",
        "tool_started",
        "ticket_draft",
        "tool_started",
        "answer",
        "done",
    ]
    data = dict(events)
    verdict, draft = data["verdict"], data["ticket_draft"]
    assert verdict["color"] == "red" and verdict["anomaly_type"] == "F02"
    assert verdict["inspection_confirmed"] is False and "description" not in verdict
    assert set(draft) == {
        "draft_id",
        "revision",
        "state",
        "recommended_urgency",
        "urgency",
        "urgency_reason",
        "payload",
    }
    assert draft["recommended_urgency"] == draft["urgency"] == "high"
    assert draft["urgency_reason"] and workshop.toir.requests == []
    assert data["answer"]["citations"][0]["chunk_id"] == PRESSURE

    path = f"/api/tickets/drafts/{draft['draft_id']}/confirm"
    payload = {"revision": draft["revision"]}
    first = client.post(path, json=payload)
    second = client.post(path, json=payload)
    assert first.status_code == second.status_code == 200
    assert first.json() == second.json()
    assert first.json()["state"] == "created" and first.json()["ticket_id"].startswith(
        "TKT-"
    )
    (request,) = workshop.toir.requests
    assert request.method == "POST" and request.url.path == "/tickets"
    assert json.loads(request.content) == draft["payload"]

    messages = client.get(
        f"/api/chat/{VEHICLE}/messages", params={"session_id": SESSION}
    ).json()
    assert [message["role"] for message in messages] == ["user", "agent"]
    assert "answer" not in messages[0] and messages[1]["answer"] == data["answer"]
    assert messages[1]["text"] and all(message["created_at"] for message in messages)
    assert (
        client.get(
            f"/api/chat/{VEHICLE}/messages", params={"session_id": "S-0042"}
        ).json()
        == []
    )

    (ticket,) = client.get("/api/tickets", params={"vehicle_id": VEHICLE}).json()
    assert (
        ticket["draft_id"] == draft["draft_id"]
        and ticket["ticket_id"] == first.json()["ticket_id"]
    )
    workshop.login(client, chief=True)
    assert client.get("/api/tickets").json() == [ticket]
    fleet = client.get("/api/fleet", params={"engine_model": "ЯМЗ-236М2"}).json()
    assert fleet["counts"]["in_repair"] == 1
    repaired = next(row for row in fleet["vehicles"] if row["vehicle_id"] == VEHICLE)
    assert repaired["has_ticket"] and repaired["triage"] == "in_repair"
    turn = next(
        row for row in client.get("/api/audit").json() if row["event"] == "agent_turn"
    )
    assert (
        turn["citations"] == data["answer"]["citations"]
        and turn["ticket_id"] == ticket["ticket_id"]
    )


def test_c2_direct_answer_about_driving_with_source(
    client: TestClient, workshop: Workshop
) -> None:
    workshop.llm.steps.extend(
        [
            (_call("read_page", doc_id="yamz236_re", pdf_page=19),),
            (
                _call(
                    "final_answer",
                    kind="direct",
                    sections={
                        "answer": "Для решения о перегоне проверьте давление масла. Норма — 400–700 кПа при 2100 об/мин."
                    },
                    evidence_ids=[PRESSURE],
                ),
            ),
        ]
    )
    events = _chat(client, message="Можно ли своим ходом?")
    assert [event for event, _ in events] == [
        "tool_started",
        "tool_started",
        "answer",
        "done",
    ]
    answer = dict(events)["answer"]
    assert answer["kind"] == "direct" and answer["citations"] == [
        {
            "designation": "236-3902150-Б РЭ",
            "pdf_page": 19,
            "doc_id": "yamz236_re",
            "chunk_id": PRESSURE,
        }
    ]


def test_check_context_reaches_followup_without_duplicate_verdict(
    client: TestClient, workshop: Workshop
) -> None:
    initial = dict(_draft_turn(client, workshop))
    assert initial["verdict"]["anomaly_type"] == "F02"
    initial_requests = len(workshop.ml.requests)
    workshop.llm.steps.append(
        (
            _call(
                "final_answer",
                kind="direct",
                sections={
                    "answer": "Проверьте давление по норме 400–700 кПа при 2100 об/мин."
                },
                evidence_ids=[PRESSURE],
            ),
        )
    )
    followup = _chat(client, message="Можно ли своим ходом?")
    assert [event for event, _ in followup] == ["tool_started", "answer", "done"]
    assert dict(followup)["answer"]["citations"][0]["chunk_id"] == PRESSURE
    assert len(workshop.ml.requests) == initial_requests


def test_chat_audits_final_validation_without_echoing_model_input(
    client: TestClient, workshop: Workshop
) -> None:
    marker = "неизвестное_поле_модели"
    workshop.llm.steps.extend(
        [
            (
                _call(
                    "final_answer",
                    kind="direct",
                    sections={},
                    evidence_ids=[],
                    **{marker: marker},
                ),
            ),
            (_call("read_page", doc_id="yamz236_re", pdf_page=19),),
            (
                _call(
                    "final_answer",
                    kind="direct",
                    sections={"answer": "Сверьте давление с руководством."},
                    evidence_ids=[PRESSURE],
                ),
            ),
        ]
    )
    events = dict(_chat(client, message="Какое нормальное давление масла?"))
    assert events["answer"]["kind"] == "direct" and "error_detail" not in events["done"]
    (audit,) = workshop.app.state.mechanic.audit_list(limit=1)
    assert audit.event == "agent_turn"
    assert (
        audit.details["error_detail"]
        == "Аргументы final_answer не прошли проверку (extra_forbidden)."
    )
    assert marker not in str(audit.details)


def test_c3_failed_check_has_grey_verdict_and_no_draft(
    client: TestClient, workshop: Workshop
) -> None:
    workshop.llm.steps.append(
        (
            _call("get_diagnosis", session_id="S-0113"),
            _call("draft_ticket"),
        )
    )
    events = _chat(
        client, vehicle_id="H142OX78", session_id="S-0113", draft_requested=True
    )
    assert [event for event, _ in events] == [
        "tool_started",
        "verdict",
        "injection_warning",
        "answer",
        "done",
    ]
    data = dict(events)
    assert (
        data["verdict"]["color"] == "grey"
        and data["verdict"]["status"] == "check_failed"
    )
    assert "Повторите запись" in data["answer"]["sections"]["observations"]
    assert workshop.toir.requests == []


def test_ml_outage_ends_stream_with_russian_error(
    client: TestClient, workshop: Workshop
) -> None:
    workshop.ml.status = 503
    workshop.llm.steps.append((_call("get_diagnosis", session_id=SESSION),))
    events = _chat(client)
    assert [event for event, _ in events] == ["tool_started", "error", "done"]
    assert dict(events)["error"] == {
        "message": "Сервис диагностики вернул ошибку HTTP 503."
    }
    assert len(workshop.ml.requests) == 2
    assert client.get("/api/health").json() == {"status": "ok"}


def test_vehicle_history_and_real_route_roles(client: TestClient) -> None:
    for path in ("/api/fleet", "/api/audit"):
        assert client.get(path).status_code == 403
    vehicles = client.get("/api/vehicles").json()
    assert len(vehicles) == 50
    assert (
        next(row for row in vehicles if row["vehicle_id"] == VEHICLE)["last_session_id"]
        == SESSION
    )
    detail = client.get("/api/vehicles/H142OX78").json()
    sessions = detail["sessions"]
    assert "description" not in sessions[0]
    assert [row["checked_at"] for row in sessions] == sorted(
        (row["checked_at"] for row in sessions), reverse=True
    )
    history = client.get("/api/vehicles/H142OX78/history").json()
    assert history["checks"] == sessions
    trend = history["trend"]
    assert trend["threshold"] == 0.5 and trend["grey_zone"] == [0.3, 0.5]
    failed = next(point for point in trend["points"] if point["session_id"] == "S-0113")
    assert failed["anomaly_score"] is None
    assert (
        client.post(
            "/api/inspection/confirm",
            json={"vehicle_id": VEHICLE, "session_id": SESSION},
        ).status_code
        == 422
    )


def test_preliminary_inspection_unlocks_draft(
    client: TestClient, workshop: Workshop, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Меняем ответ заглушки, оставляя реальный HTTP-адаптер и политику допуска.
    handle = workshop.ml.handle_async_request

    async def low_confidence(request: httpx.Request) -> httpx.Response:
        response = await handle(request)
        await response.aread()
        return httpx.Response(200, json={**response.json(), "confidence": 0.56})

    monkeypatch.setattr(workshop.ml, "handle_async_request", low_confidence)
    selection = {"vehicle_id": VEHICLE, "session_id": SESSION}
    before = dict(_draft_turn(client, workshop))
    assert (
        before["verdict"]["color"] == "yellow_preliminary"
        and "ticket_draft" not in before
    )
    confirmed = client.post("/api/inspection/confirm", json=selection)
    assert confirmed.status_code == 200 and confirmed.json() == {
        "inspection_confirmed": True
    }
    after = dict(_draft_turn(client, workshop))
    assert after["verdict"]["inspection_confirmed"] is True and "ticket_draft" in after


@pytest.mark.parametrize(("status", "state"), [(422, "failed"), (503, "unknown")])
def test_only_unknown_keeps_session_reserved(
    client: TestClient, workshop: Workshop, status: int, state: str
) -> None:
    path = _draft_path(client, workshop)
    original = {"revision": 1}
    workshop.toir.status = status
    result = client.post(f"{path}/confirm", json=original)
    assert result.status_code == 200 and result.json()["state"] == state
    assert client.post(f"{path}/confirm", json=original).json() == result.json()
    assert len(workshop.toir.requests) == 1
    workshop.toir.status = None
    competing = _draft_path(client, workshop)
    sent = client.post(f"{competing}/confirm", json=original)
    if state == "failed":
        assert sent.status_code == 200 and sent.json()["state"] == "created"
        assert len(workshop.toir.requests) == 2
    else:
        revised = client.patch(path, json={**original, "urgency_override": "low"})
        assert revised.status_code == 409
        assert (
            result.json()["message"]
            == "Результат отправки неизвестен, проверьте в ТОиР"
        )
        assert sent.status_code == 409
        assert len(workshop.toir.requests) == 1


def test_failed_revision_can_be_sent_again(
    client: TestClient, workshop: Workshop
) -> None:
    path = _draft_path(client, workshop)
    workshop.toir.status = 422
    assert (
        client.post(f"{path}/confirm", json={"revision": 1}).json()["state"] == "failed"
    )
    revised = client.patch(path, json={"revision": 1, "urgency_override": "low"})
    assert revised.status_code == 200
    assert revised.json()["revision"] == 2 and revised.json()["urgency"] == "low"
    workshop.toir.status = None
    assert (
        client.post(f"{path}/confirm", json={"revision": 2}).json()["state"]
        == "created"
    )
    assert [json.loads(req.content)["urgency"] for req in workshop.toir.requests] == [
        "high",
        "low",
    ]


def test_startup_recovers_only_stale_sending_and_audits_once(
    workshop: Workshop,
) -> None:
    with TestClient(workshop.app) as client:
        workshop.login(client)
        stale, recent = (_draft_path(client, workshop) for _ in range(2))

    db = Database(workshop.settings.database_path)
    now = datetime.now(UTC)
    with db.connect() as conn:
        for path, offset in (
            (stale, timedelta(minutes=3)),
            (recent, timedelta(seconds=30)),
        ):
            conn.execute(
                """
                UPDATE ticket_drafts
                SET state = 'sending', session_id = ?, sending_at = ?,
                    payload = json_set(payload, '$.session_id', ?)
                WHERE draft_id = ?
                """,
                (
                    SESSION if path == stale else "S-0042",
                    (now - offset).isoformat(),
                    SESSION if path == stale else "S-0042",
                    path.rsplit("/", 1)[1],
                ),
            )

    for _ in range(2):
        with TestClient(workshop.app) as client:
            workshop.login(client, chief=True)
            for path, state in ((stale, "unknown"), (recent, "sending")):
                assert (
                    client.post(f"{path}/confirm", json={"revision": 1}).json()["state"]
                    == state
                )
            (record,) = [
                row
                for row in client.get("/api/audit").json()
                if row["event"] == "ticket_unknown"
            ]
            assert (record["login"], record["vehicle_id"], record["session_id"]) == (
                "system",
                VEHICLE,
                SESSION,
            )
    assert workshop.toir.requests == []


@pytest.mark.skipif(not PDF.is_file(), reason="Для проверки нужен make manuals")
def test_manual_page_286_png(client: TestClient) -> None:
    response = client.get("/api/pages/yamz236_rk/286.png")
    assert (
        response.status_code == 200 and response.headers["content-type"] == "image/png"
    )
    pixmap = pymupdf.Pixmap(response.content)
    assert pixmap.width > 0 and pixmap.height > 0


def test_missing_pdf_and_fragment_highlight(client: TestClient, tmp_path: Path) -> None:
    response = client.get("/api/pages/missing_manual/1.png")
    assert response.status_code == 404
    assert response.json() == {"detail": "PDF не загружен. Выполните make manuals."}

    phrase = "Engine oil pressure"
    with pymupdf.open() as document:
        document.new_page().insert_text((72, 72), phrase)
        document.save(tmp_path / "manual.pdf")
    renderer = PdfPageRenderer(tmp_path)
    plain = renderer.render("manual", 1)
    assert renderer.render("manual", 1, "Другой фрагмент") == plain
    assert renderer.render("manual", 1, phrase) != plain
