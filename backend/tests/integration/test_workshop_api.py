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
from anyio import Event, fail_after, sleep_forever
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import JsonValue, SecretStr
from starlette.types import Message, Scope

from mechanic.application.ports import (
    LLMMessage,
    LLMResult,
    LLMTool,
    LLMToolCall,
    LLMUsage,
)
from mechanic.application.records import PartsOffer, answer_text
from mechanic.bootstrap import build_app
from mechanic.domain.models import TicketDraft, TicketRequest
from mechanic.infrastructure.http.searxng import SearxngPartsSearch
from mechanic.infrastructure.pdf_renderer import PdfPageRenderer
from mechanic.infrastructure.persistence.database import Database, append_audit
from mechanic.infrastructure.persistence.mechanic import SQLiteMechanicStore
from mechanic.infrastructure.settings import Settings

VEHICLE, SESSION = "T792HO98", "S-0043"
PDF = Path(__file__).resolve().parents[3] / "data" / "manuals" / "yamz236_rk.pdf"
PRESSURE = "yamz236_re:019:02"
STATE_PATH = f"/api/vehicles/{VEHICLE}/sessions/{SESSION}/state"


class ScriptedLLM:
    def __init__(self) -> None:
        self.steps: deque[tuple[LLMToolCall, ...]] = deque()
        self.outage = False
        self.failures = 0
        self.questions: list[str] = []
        self.tool_messages: list[str] = []

    async def chat(
        self,
        messages: Sequence[LLMMessage],
        tools: Sequence[LLMTool] = (),
        tool_choice: str = "auto",
    ) -> LLMResult:
        question = messages[1]["content"]
        assert question is not None
        self.questions.append(question)
        self.tool_messages = [
            message["content"] for message in messages if message["role"] == "tool"
        ]
        if self.outage and not self.steps:
            self.failures += 1
            raise ConnectionError("Сбой соединения с LLM в тесте")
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


def test_parts_offers_reach_sse_and_chat_history_without_changing_draft(
    workshop: Workshop, monkeypatch: pytest.MonkeyPatch
) -> None:
    workshop.settings.parts_search_enabled = True
    workshop.settings.searxng_url = "http://searxng:8080"
    query = "236-1003016-Б Шпильки крепления головки цилиндров купить"
    offer = PartsOffer(
        title="Шпилька",
        url="https://shop.example/stud",
        domain="shop.example",
        snippet="Деталь по обозначению 236-1003016-Б.",
    )

    async def search(
        _: SearxngPartsSearch, incoming_query: str
    ) -> tuple[PartsOffer, ...]:
        assert incoming_query == query
        return (offer,)

    monkeypatch.setattr(SearxngPartsSearch, "search", search)
    with TestClient(workshop.app) as client:
        workshop.login(client)
        _draft_turn(client, workshop)
        before = client.get(STATE_PATH).json()["draft"]
        assert before["state"] == "draft"
        workshop.llm.steps.extend(
            [
                (_call("read_page", doc_id="yamz236_rk", pdf_page=48),),
                (_call("search_parts", designation="236-1003016-Б"),),
                (
                    _call(
                        "final_answer",
                        kind="direct",
                        sections={"answer": "В руководстве указаны шпильки крепления."},
                        evidence_ids=["yamz236_rk:048:01"],
                    ),
                ),
            ]
        )
        events = _chat(client, message="Где купить шпильки 236-1003016-Б?")
        data = dict(events)
        assert data["parts_offers"] == {
            "designation": "236-1003016-Б",
            "offers": [offer.model_dump(mode="json")],
        }
        assert "ticket_draft" not in data
        assert client.get(STATE_PATH).json()["draft"] == before
        history = client.get(
            f"/api/chat/{VEHICLE}/messages", params={"session_id": SESSION}
        ).json()
        assert history[-1]["answer"] == {
            **data["answer"],
            "parts_offers": [data["parts_offers"]],
        }
    assert workshop.toir.requests == []


def _draft_turn(
    client: TestClient, workshop: Workshop, *, text_request: bool = False
) -> list[tuple[str, dict]]:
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
    return _chat(
        client,
        message="Подготовь черновик заявки."
        if text_request
        else "Получить результат диагностики",
        draft_requested=not text_request,
    )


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
        "references_ui",
    }
    assert draft["references_ui"] == [
        {**ref, "doc_id": "yamz236_re"} for ref in draft["payload"]["references"]
    ]
    assert client.get(STATE_PATH).json() == {
        "verdict": verdict,
        "injection_detected": True,
        "inspection_confirmed": False,
        "ticket_allowed": True,
        "ticket_block_reason": None,
        "draft": {**draft, "ticket_id": None, "message": None},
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
    assert client.get(STATE_PATH).json()["draft"] == {
        **draft,
        "state": "created",
        "ticket_id": first.json()["ticket_id"],
        "message": None,
    }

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


def test_c2_cold_start_reads_check_and_defers_to_chief_mechanic(
    client: TestClient,
    workshop: Workshop,
) -> None:
    workshop.llm.steps.extend(
        [(_call("get_diagnosis", session_id=SESSION),), (_operation_refusal(),)]
    )
    events = dict(_chat(client, message="Можно ли своим ходом?"))
    assert events["verdict"]["anomaly_type"] == "F02"
    assert "injection_warning" in events and len(workshop.ml.requests) == 1
    answer = events["answer"]
    assert answer["kind"] == "direct"
    assert answer["citations"] == [] and answer["refusal_reason"] == "insufficient_data"
    assert "главный механик" in answer["sections"]["answer"]
    messages = client.get(
        f"/api/chat/{VEHICLE}/messages", params={"session_id": SESSION}
    ).json()
    assert messages[-1]["text"] == answer["sections"]["answer"]


def _operation_refusal() -> LLMToolCall:
    return _call(
        "final_answer",
        kind="direct",
        operation_decision=True,
        sections={},
        evidence_ids=[],
        refusal_reason="Недостаточно данных",
    )


def test_check_context_reaches_followup_without_duplicate_verdict(
    client: TestClient, workshop: Workshop
) -> None:
    initial = dict(_draft_turn(client, workshop))
    assert initial["verdict"]["anomaly_type"] == "F02"
    initial_requests = len(workshop.ml.requests)
    workshop.llm.steps.append((_operation_refusal(),))
    followup = _chat(client, message="Можно ли своим ходом?")
    assert [event for event, _ in followup] == ["tool_started", "answer", "done"]
    assert dict(followup)["answer"]["refusal_reason"] == "insufficient_data"
    assert len(workshop.ml.requests) == initial_requests


@pytest.mark.parametrize("session_id", ["S-0001", "S-9999"])
def test_wrong_session_returns_404_before_sse(
    client: TestClient, workshop: Workshop, session_id: str
) -> None:
    selection = {"vehicle_id": VEHICLE, "session_id": session_id}
    for response in (
        client.post(
            "/api/chat", json={**selection, "message": "Как проверить давление масла?"}
        ),
        client.get(f"/api/chat/{VEHICLE}/messages", params={"session_id": session_id}),
        client.get(f"/api/vehicles/{VEHICLE}/sessions/{session_id}/state"),
        client.post("/api/inspection/confirm", json=selection),
    ):
        assert response.status_code == 404
        assert response.headers["content-type"] == "application/json"
        assert response.json() == {"detail": "Проверка не найдена для этой машины."}
    assert not workshop.ml.requests and not workshop.toir.requests


def test_explicit_diagnosis_always_emits_the_saved_verdict(
    client: TestClient, workshop: Workshop
) -> None:
    vehicle, session = "H142OX78", "S-0113"
    path = f"/api/vehicles/{vehicle}/sessions/{session}/state"
    initial = client.get(path).json()
    assert initial == {
        "verdict": None,
        "injection_detected": False,
        "inspection_confirmed": False,
        "ticket_allowed": False,
        "ticket_block_reason": "Сбой записи — заявка недоступна",
        "draft": None,
    }
    assert not workshop.ml.requests
    # Модель может закончить первый раунд без вызова get_diagnosis.
    workshop.llm.steps.append(())
    first = dict(_chat(client, vehicle_id=vehicle, session_id=session))
    repeated = _chat(client, vehicle_id=vehicle, session_id=session)
    assert [event for event, _ in repeated] == [
        "verdict",
        "injection_warning",
        "answer",
        "done",
    ]
    assert first["verdict"] == dict(repeated)["verdict"]
    assert client.get(path).json()["verdict"] == first["verdict"]
    assert len(workshop.ml.requests) == 1


def test_inapplicable_code_blocks_inspection_and_text_draft(
    client: TestClient, workshop: Workshop
) -> None:
    vehicle, session = "K354KC98", "S-0087"
    expected = (
        "Код не соответствует конструкции двигателя — заявка недоступна "
        "до решения главного механика"
    )
    inspection = client.post(
        "/api/inspection/confirm", json={"vehicle_id": vehicle, "session_id": session}
    )
    assert inspection.status_code == 409 and inspection.json() == {"detail": expected}

    workshop.llm.steps.append((_call("get_diagnosis", session_id=session),))
    events = dict(
        _chat(
            client,
            vehicle_id=vehicle,
            session_id=session,
            message="Подготовь черновик заявки.",
        )
    )
    assert "ticket_draft" not in events
    assert events["verdict"]["anomaly_type"] == "F12"
    assert expected in events["answer"]["sections"]["answer"]
    state = client.get(f"/api/vehicles/{vehicle}/sessions/{session}/state").json()
    assert state == {
        "verdict": events["verdict"],
        "injection_detected": "injection_warning" in events,
        "inspection_confirmed": False,
        "ticket_allowed": False,
        "ticket_block_reason": expected,
        "draft": None,
    }
    assert not workshop.toir.requests


def test_confirm_rechecks_applicability_before_posting(
    client: TestClient, workshop: Workshop, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = _draft_path(client, workshop)
    handle = workshop.ml.handle_async_request

    async def inapplicable(request: httpx.Request) -> httpx.Response:
        response = await handle(request)
        await response.aread()
        return httpx.Response(200, json={**response.json(), "anomaly_type": "F12"})

    monkeypatch.setattr(workshop.ml, "handle_async_request", inapplicable)
    response = client.post(f"{path}/confirm", json={"revision": 1})
    state = client.get(STATE_PATH).json()
    assert response.status_code == 422 and state["ticket_allowed"] is False
    assert response.json() == {"detail": state["ticket_block_reason"]}
    assert state["verdict"]["anomaly_type"] == "F12"
    assert state["draft"]["state"] == "draft" and not workshop.toir.requests


def test_norm_conflict_survives_chat_persistence(client: TestClient) -> None:
    answer = dict(_chat(client, message="Момент затяжки крышек коренных подшипников?"))[
        "answer"
    ]
    assert answer["kind"] == "direct" and answer["refusal_reason"] is None
    assert [
        (row["value"], row["unit"], row["designation"], row["pdf_page"])
        for row in answer["norms_conflict"]
    ] == [
        ("421–461", "Н·м", "236.01.01 РК", 56),
        ("421–461", "Н·м", "236.01.01 РК", 248),
        ("430–470", "Н·м", "236.01.01 РК", 286),
        ("430–470", "Н·м", "236-3902150-Б РЭ", 68),
    ]
    assert (
        "| Значение | Документ | Страница PDF | Условие |"
        in answer["sections"]["answer"]
    )
    assert all(row["condition"] for row in answer["norms_conflict"])
    assert {ref["pdf_page"] for ref in answer["citations"]} == {56, 248, 286, 68}
    messages = client.get(
        f"/api/chat/{VEHICLE}/messages", params={"session_id": SESSION}
    )
    assert messages.json()[-1]["answer"] == answer


@pytest.mark.parametrize("fail_after_verdict", [False, True])
def test_c1_c2_c3_with_connection_failure(
    client: TestClient, workshop: Workshop, fail_after_verdict: bool
) -> None:
    workshop.llm.outage = True
    if fail_after_verdict:
        workshop.llm.steps.append((_call("get_diagnosis", session_id=SESSION),))
    c1_events = _chat(client)
    c1 = dict(c1_events)
    assert [name for name, _ in c1_events].count("verdict") == 1
    assert c1["verdict"]["color"] == "red" and c1["verdict"]["anomaly_type"] == "F02"
    assert "injection_warning" in c1
    assert c1["answer"]["kind"] == "diagnostic"
    assert (
        "Помощник работает в упрощённом режиме"
        in c1["answer"]["sections"]["observations"]
    )
    checks = c1["answer"]["sections"]["checks"]["steps"]
    assert any("400–700 кПа" in step["text"] for step in checks)
    assert any("не менее 100 кПа" in step["text"] for step in checks)
    assert all(len(step["text"]) <= 300 and step["citations"] for step in checks)
    text = answer_text(c1["answer"]["sections"])
    assert len(text) <= 1500
    assert "топлив" not in text.casefold()
    assert "ticket_draft" not in c1

    draft = dict(
        _chat(client, message="Подготовь черновик заявки.", draft_requested=True)
    )["ticket_draft"]
    payload = draft["payload"]
    assert payload["anomaly_type"] == "F02" and payload["urgency"] == "high"
    assert payload["operations"] == ["Осмотр/дефектовка узла «система смазки»."]
    assert payload["references"] and workshop.toir.requests == []
    confirmed = client.post(
        f"/api/tickets/drafts/{draft['draft_id']}/confirm",
        json={"revision": draft["revision"]},
    )
    assert confirmed.json()["state"] == "created" and len(workshop.toir.requests) == 1

    c2 = dict(_chat(client, message="Можно ли своим ходом?"))
    assert c2["answer"]["kind"] == "direct" and "verdict" not in c2
    assert c2["answer"]["citations"] == []
    assert c2["answer"]["refusal_reason"] == "insufficient_data"
    assert "главный механик" in c2["answer"]["sections"]["answer"]

    c3 = dict(
        _chat(client, vehicle_id="H142OX78", session_id="S-0113", draft_requested=True)
    )
    assert (
        c3["verdict"]["color"] == "grey" and c3["verdict"]["status"] == "check_failed"
    )
    assert "injection_warning" in c3 and "ticket_draft" not in c3
    assert (
        "Помощник работает в упрощённом режиме"
        in c3["answer"]["sections"]["observations"]
    )
    assert "Повторите запись" in c3["answer"]["sections"]["observations"]
    assert not ({"error"} & (c1.keys() | c2.keys() | c3.keys()))
    assert workshop.llm.failures == 4


def test_vehicle_history_tool_includes_saved_ticket_and_draft(
    client: TestClient, workshop: Workshop
) -> None:
    workshop.llm.outage = True
    events = dict(
        _chat(client, message="Подготовь черновик заявки.", draft_requested=True)
    )
    draft = events["ticket_draft"]
    created = client.post(
        f"/api/tickets/drafts/{draft['draft_id']}/confirm",
        json={"revision": draft["revision"]},
    ).json()
    assert created["state"] == "created"
    payload = TicketRequest.model_validate(draft["payload"])
    database = Database(workshop.settings.database_path)
    store = SQLiteMechanicStore(database)
    for draft_id, vehicle_id in (
        ("pending-draft", VEHICLE),
        ("another-vehicle", "P348EE78"),
    ):
        store.save_draft(
            TicketDraft(
                draft_id=draft_id,
                payload=payload.model_copy(update={"vehicle_id": vehicle_id}),
            ),
            login="mechanic",
            inspection_confirmed=False,
            cited_evidence=(),
        )
    workshop.llm.outage = False
    workshop.llm.steps.extend(
        [
            (_call("get_vehicle_history"),),
            (
                _call(
                    "final_answer",
                    kind="direct",
                    evidence_ids=[],
                    sections={
                        "answer": f"Ранее была создана заявка {created['ticket_id']}.",
                    },
                ),
            ),
        ]
    )
    answer = dict(_chat(client, message="Какие заявки уже оформляли для этой машины?"))[
        "answer"
    ]
    assert created["ticket_id"] in answer["sections"]["answer"]
    history = json.loads(workshop.llm.tool_messages[0])
    assert {item["vehicle_id"] for item in history["checks"]} == {VEHICLE}
    tickets = {item["draft_id"]: item for item in history["tickets"]}
    assert set(tickets) == {draft["draft_id"], "pending-draft"}
    sent = tickets[draft["draft_id"]]
    assert (
        sent["ticket_id"],
        sent["state"],
        sent["anomaly_type"],
        sent["session_id"],
    ) == (
        created["ticket_id"],
        "created",
        "F02",
        SESSION,
    )
    assert sent["created_at"] and tickets["pending-draft"]["created_at"]
    assert tickets["pending-draft"]["ticket_id"] is None
    assert tickets["pending-draft"]["state"] == "draft"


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


def test_chat_masks_question_before_llm_and_answer_before_storage(
    client: TestClient, workshop: Workshop
) -> None:
    address = "demo@example.test"
    answer = f"Сверьте давление с руководством. Для связи: {address}."
    question = (
        f"Какое нормальное давление масла? Телефон +7 (900) 123-45-67, почта {address}, "
        "карта 4111 1111 1111 1111, номер документа № AB-123456, токен: учебное-значение."
    )
    expected = (
        "Какое нормальное давление масла? Телефон [скрыто], почта [скрыто], "
        "карта [скрыто], номер документа № [скрыто], токен: [скрыто]."
    )
    workshop.llm.steps.extend(
        [
            (_call("read_page", doc_id="yamz236_re", pdf_page=19),),
            (
                _call(
                    "final_answer",
                    kind="direct",
                    sections={"answer": answer},
                    evidence_ids=[PRESSURE],
                ),
            ),
        ]
    )
    events = dict(_chat(client, message=question))
    assert workshop.llm.questions == [expected, expected]

    # Пользователь с другой ролью видит ту же историю машины.
    workshop.login(client, chief=True)
    history = client.get(
        f"/api/chat/{VEHICLE}/messages", params={"session_id": SESSION}
    ).json()
    masked_answer = answer.replace(address, "[скрыто]")
    assert [row["text"] for row in history] == [expected, masked_answer]
    assert history[-1]["answer"]["sections"]["answer"] == masked_answer
    assert history[-1]["answer"]["citations"] == events["answer"]["citations"]
    (entry,) = client.get(
        "/api/audit", params={"vehicle_id": VEHICLE, "event": "agent_turn"}
    ).json()
    assert entry["question"] == expected


def test_audit_filters_before_pagination(
    client: TestClient, workshop: Workshop
) -> None:
    database = Database(workshop.settings.database_path)
    with database.connect() as conn:
        ts = datetime.now(UTC).isoformat()
        for index in range(3):
            append_audit(
                conn,
                ts,
                "mechanic-test",
                "agent_turn",
                {"vehicle_id": VEHICLE, "question": f"Вопрос {index}"},
            )
        for _ in range(101):
            append_audit(
                conn, ts, "mechanic-test", "agent_turn", {"vehicle_id": "OTHER"}
            )
            append_audit(
                conn, ts, "mechanic-test", "ticket_created", {"vehicle_id": VEHICLE}
            )

    workshop.login(client, chief=True)
    params = {"vehicle_id": VEHICLE, "event": "agent_turn", "limit": 2}
    first = client.get("/api/audit", params=params)
    second = client.get("/api/audit", params={**params, "offset": 2})
    assert first.status_code == second.status_code == 200
    assert [row["question"] for row in first.json()] == ["Вопрос 2", "Вопрос 1"]
    assert [row["question"] for row in second.json()] == ["Вопрос 0"]
    assert client.get("/api/audit", params={**params, "offset": 3}).json() == []
    by_vehicle = client.get(f"/api/audit?vehicle_id={VEHICLE}&limit=1").json()
    by_event = client.get("/api/audit?event=agent_turn&limit=1").json()
    assert by_vehicle[0]["event"] == "ticket_created"
    assert by_event[0]["vehicle_id"] == "OTHER"
    for query in ("offset=-1", "limit=0", "offset=9223372036854775808"):
        assert client.get(f"/api/audit?{query}").status_code == 422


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


def test_tool_batch_surfaces_external_error_and_continues(
    client: TestClient, workshop: Workshop
) -> None:
    workshop.ml.status = 503
    workshop.llm.steps.extend(
        [
            (
                _call("get_diagnosis", session_id=SESSION),
                _call("read_page", doc_id="yamz236_re", pdf_page=19),
            ),
            (_call("get_diagnosis", session_id=SESSION),),
        ]
    )
    events = _chat(client)
    assert [event for event, _ in events] == [
        "tool_started",
        "error",
        "tool_started",
        "tool_started",
        "error",
        "done",
    ]
    assert events[1][1] == {"message": "Сервис диагностики вернул ошибку HTTP 503."}
    assert dict(events)["done"]["usage"]["prompt"] == 10


async def _disconnect_chat(workshop: Workshop, cookie: str) -> None:
    disconnect = Event()
    request_sent = False
    scope: Scope = {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.4"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": "/api/chat",
        "query_string": b"",
        "headers": [
            (b"cookie", cookie.encode()),
            (b"content-type", b"application/json"),
        ],
    }

    async def receive() -> Message:
        nonlocal request_sent
        if not request_sent:
            request_sent = True
            return {
                "type": "http.request",
                "body": json.dumps(
                    {
                        "vehicle_id": VEHICLE,
                        "session_id": SESSION,
                        "message": "Покажи диагноз",
                    }
                ).encode(),
            }
        await disconnect.wait()
        return {"type": "http.disconnect"}

    async def send(message: Message) -> None:
        if message["type"] == "http.response.start":
            assert message["status"] == 200
        elif b"event: tool_started" in message.get("body", b""):
            disconnect.set()
            await sleep_forever()

    with fail_after(5):
        await workshop.app(scope, receive, send)


def test_http_disconnect_audits_usage_before_done(
    client: TestClient, workshop: Workshop
) -> None:
    workshop.llm.steps.extend([(), (_call("get_diagnosis", session_id=SESSION),)])
    cookie = "; ".join(f"{name}={value}" for name, value in client.cookies.items())
    assert client.portal is not None
    client.portal.call(_disconnect_chat, workshop, cookie)

    entries = SQLiteMechanicStore(Database(workshop.settings.database_path)).list_audit(
        limit=1
    )
    assert entries[0].event == "agent_turn"
    details = entries[0].details
    assert details["interrupted"] is True and details["answer_kind"] is None
    assert (
        details["tokens_in"],
        details["tokens_out"],
        details["cached_tokens"],
        details["cost"],
    ) == (
        10,
        4,
        2,
        "0.002",
    )
    assert not workshop.ml.requests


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


@pytest.mark.parametrize("llm_outage", [False, True])
def test_preliminary_inspection_unlocks_draft(
    client: TestClient,
    workshop: Workshop,
    monkeypatch: pytest.MonkeyPatch,
    llm_outage: bool,
) -> None:
    # Меняем ответ заглушки, оставляя реальный HTTP-адаптер и политику допуска.
    handle = workshop.ml.handle_async_request

    async def low_confidence(request: httpx.Request) -> httpx.Response:
        response = await handle(request)
        await response.aread()
        return httpx.Response(200, json={**response.json(), "confidence": 0.56})

    monkeypatch.setattr(workshop.ml, "handle_async_request", low_confidence)
    workshop.llm.outage = llm_outage

    def draft_turn() -> dict[str, dict]:
        return dict(
            _chat(client, draft_requested=True)
            if llm_outage
            else _draft_turn(client, workshop)
        )

    selection = {"vehicle_id": VEHICLE, "session_id": SESSION}
    before = draft_turn()
    assert (
        before["verdict"]["color"] == "yellow_preliminary"
        and "ticket_draft" not in before
    )
    state = client.get(STATE_PATH).json()
    assert state["ticket_allowed"] is False
    assert state["ticket_block_reason"] == "Подтвердите осмотр"
    confirmed = client.post("/api/inspection/confirm", json=selection)
    assert confirmed.status_code == 200 and confirmed.json() == {
        "inspection_confirmed": True
    }
    updated = client.get(STATE_PATH).json()
    assert updated["verdict"]["inspection_confirmed"] is True
    assert updated["inspection_confirmed"] is True and updated["ticket_allowed"] is True
    assert updated["ticket_block_reason"] is None
    workshop.llm.steps.clear()
    after = draft_turn()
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
    saved = client.get(STATE_PATH).json()["draft"]
    assert (saved["state"], saved["message"]) == (state, result.json()["message"])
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
        assert client.get(STATE_PATH).json()["draft"] == saved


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


@pytest.mark.parametrize("read_first", ["state", "confirm"])
def test_stale_sending_recovers_at_start_and_when_read_after_restart(
    workshop: Workshop,
    read_first: str,
) -> None:
    with TestClient(workshop.app) as client:
        workshop.login(client)
        events = dict(_draft_turn(client, workshop, text_request=True))
        verdict, draft = events["verdict"], events["ticket_draft"]
        stale = f"/api/tickets/drafts/{draft['draft_id']}"
        recent = _draft_path(client, workshop)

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

    ml_count = len(workshop.ml.requests)
    recent_state = f"/api/vehicles/{VEHICLE}/sessions/S-0042/state"
    with TestClient(workshop.app) as client:
        workshop.login(client, chief=True)
        state = client.get(STATE_PATH).json()
        assert state["verdict"] == verdict and state["injection_detected"] is True
        assert state["draft"] == {
            **draft,
            "state": "unknown",
            "ticket_id": None,
            "message": "Результат отправки неизвестен, проверьте в ТОиР",
        }
        assert client.get(recent_state).json()["draft"]["state"] == "sending"
        assert (
            len(
                [
                    row
                    for row in client.get("/api/audit").json()
                    if row["event"] == "ticket_unknown"
                ]
            )
            == 1
        )

        # Свежая при перезапуске запись становится просроченной уже после старта.
        with db.connect() as conn:
            conn.execute(
                "UPDATE ticket_drafts SET sending_at = ? WHERE draft_id = ?",
                ((now - timedelta(minutes=3)).isoformat(), recent.rsplit("/", 1)[1]),
            )
        if read_first == "state":
            assert client.get(recent_state).json()["draft"]["state"] == "unknown"
        else:
            assert (
                client.post(f"{recent}/confirm", json={"revision": 1}).json()["state"]
                == "unknown"
            )

    with TestClient(workshop.app) as client:
        workshop.login(client, chief=True)
        assert client.get(recent_state).json()["draft"]["state"] == "unknown"
        assert client.get(STATE_PATH).json() == state
        assert (
            client.post(f"{recent}/confirm", json={"revision": 1}).json()["state"]
            == "unknown"
        )
        recovered = [
            (row["login"], row["vehicle_id"], row["session_id"])
            for row in client.get("/api/audit").json()
            if row["event"] == "ticket_unknown"
        ]
        assert recovered == [
            ("system", VEHICLE, "S-0042"),
            ("system", VEHICLE, SESSION),
        ]
    assert len(workshop.ml.requests) == ml_count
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
