import asyncio
import json
from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import httpx
import pytest
import pytest_asyncio
from pydantic import JsonValue

from mechanic.application.agent import Agent, AgentEvent
from mechanic.application.errors import DraftConflict
from mechanic.application.ports import (
    LLMMessage,
    LLMResult,
    LLMTool,
    LLMToolCall,
    LLMUsage,
)
from mechanic.application.use_cases.mechanic import MechanicService
from mechanic.domain.models import (
    Diagnosis,
    Evidence,
    Role,
    SignalQuality,
    TicketDraft,
    TicketRequest,
    TicketState,
    Urgency,
    User,
)
from mechanic.domain.rules.ticket_policy import (
    TicketPolicyError,
    validate_ticket_request,
)
from mechanic.domain.rules.triage import TriageStatus
from mechanic.infrastructure.config_files import (
    load_applicability,
    load_fault_terms,
    load_procedure_actions,
    load_triage,
    load_urgency,
)
from mechanic.infrastructure.data.vehicles import JsonVehicleRepo
from mechanic.infrastructure.http.toir import ToirHttpClient
from mechanic.infrastructure.persistence import database as database_module
from mechanic.infrastructure.persistence.auth import SQLiteAuthStore
from mechanic.infrastructure.persistence.database import Database, append_audit
from mechanic.infrastructure.persistence.mechanic import SQLiteMechanicStore

_ROOT = Path(__file__).resolve().parents[2]
_USER = User(login="mechanic", role=Role.MECHANIC)
_VEHICLE, _SESSION = "T792HO98", "S-0043"
_SOURCE = Evidence(
    chunk_id="pressure",
    doc_id="yamz236_re",
    designation="236-3902150-Б РЭ",
    pdf_pages=(19,),
    engines=("ЯМЗ-236М2",),
    text="Проверьте давление масла на прогретом двигателе. Промойте масляный фильтр.",
)


class DiagnosticsStub:
    def __init__(self, vehicles: JsonVehicleRepo) -> None:
        self.vehicles = vehicles
        self.preliminary = False
        self.barrier: asyncio.Barrier | None = None

    async def diagnose(self, vehicle_id: str, session_id: str) -> Diagnosis:
        if self.barrier is not None:
            await self.barrier.wait()
        vehicle = self.vehicles.get_vehicle(vehicle_id)
        diagnosis = next(
            check for check in vehicle.sessions if check.session_id == session_id
        )
        if self.preliminary:
            return diagnosis.model_copy(
                update={"signal_quality": SignalQuality.WARNING}
            )
        return diagnosis


class ManualsStub:
    async def search(self, query: str, engine: str, k: int = 5) -> list[Evidence]:
        assert engine in _SOURCE.engines
        return [_SOURCE]

    def read_page(
        self, doc_id: str, pdf_page: int, engine: str
    ) -> tuple[Evidence, ...]:
        return (_SOURCE,)


def _call(name: str, **args: JsonValue) -> LLMToolCall:
    return LLMToolCall(name, name, json.dumps(args, ensure_ascii=False))


class DraftLLM:
    async def chat(
        self,
        messages: Sequence[LLMMessage],
        tools: Sequence[LLMTool] = (),
        tool_choice: str = "auto",
    ) -> LLMResult:
        final = _call(
            "final_answer",
            kind="diagnostic",
            evidence_ids=[_SOURCE.chunk_id],
            sections={
                "observations": "Проверка выявила признаки низкого давления масла."
            },
        )
        if messages[-1]["role"] == "tool":
            assert [
                message["tool_call_id"]
                for message in messages
                if message["role"] == "tool"
            ] == [
                "get_diagnosis",
                "final_answer",
                "search_manual",
                "draft_ticket",
            ]
            return LLMResult(None, (final,), LLMUsage(12, 7, 3, Decimal("0.015")), 1.0)
        return LLMResult(
            None,
            (
                _call("get_diagnosis", session_id=_SESSION),
                final,
                _call("search_manual", query="давление масла"),
                _call(
                    "draft_ticket",
                    conclusion="Низкое давление масла.",
                    operations=["Промыть масляный фильтр."],
                    evidence_ids=[_SOURCE.chunk_id],
                ),
            ),
            LLMUsage(12, 7, 3, Decimal("0.015")),
            1.0,
        )


@dataclass
class ToirStub:
    status: int = 201
    requests: list[TicketRequest] = field(default_factory=list)
    entered: asyncio.Event = field(default_factory=asyncio.Event)
    release: asyncio.Event | None = None

    async def __call__(self, request: httpx.Request) -> httpx.Response:
        assert (request.method, request.url.path) == ("POST", "/tickets")
        self.requests.append(TicketRequest.model_validate_json(request.content))
        self.entered.set()
        if self.release is not None:
            await self.release.wait()
        return httpx.Response(
            self.status, json={"status": "created", "ticket_id": "TKT-0001"}
        )


@dataclass
class Workshop:
    service: MechanicService
    diagnostics: DiagnosticsStub
    toir: ToirStub
    database: Database


@pytest_asyncio.fixture
async def workshop(tmp_path: Path) -> AsyncIterator[Workshop]:
    database = Database(tmp_path / "mechanic.sqlite")
    database.initialize()
    vehicles = JsonVehicleRepo(_ROOT / "mocks/data/vehicles.json")
    diagnostics, manuals, toir = DiagnosticsStub(vehicles), ManualsStub(), ToirStub()
    matrix, thresholds, urgency = load_applicability(), load_triage(), load_urgency()
    agent = Agent(
        vehicles=vehicles,
        diagnostics=diagnostics,
        knowledge=manuals,
        pages=manuals,
        llm=DraftLLM(),
        manuals_by_engine={"ЯМЗ-236М2": frozenset({_SOURCE.doc_id})},
        applicability=matrix,
        fault_terms=load_fault_terms(),
        procedure_actions=load_procedure_actions(),
        thresholds=thresholds,
        urgency_rules=urgency,
    )
    async with httpx.AsyncClient(
        base_url="http://mock-toir", transport=httpx.MockTransport(toir)
    ) as client:
        service = MechanicService(
            vehicles=vehicles,
            diagnostics=diagnostics,
            agent=agent,
            toir=ToirHttpClient(client),
            store=SQLiteMechanicStore(database),
            applicability=matrix,
            thresholds=thresholds,
            urgency_rules=urgency,
        )
        yield Workshop(service, diagnostics, toir, database)


async def _turn(service: MechanicService) -> list[AgentEvent]:
    return [
        event
        async for event in service.draft_ticket(
            user=_USER, vehicle_id=_VEHICLE, session_id=_SESSION
        )
    ]


async def _draft_id(service: MechanicService) -> str:
    draft = next(
        event for event in await _turn(service) if event.event == "ticket_draft"
    )
    assert draft.data["revision"] == 1
    draft_id = draft.data["draft_id"]
    assert isinstance(draft_id, str)
    return draft_id


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "reason", ["unrelated_source", "unsupported_work", "release_prohibition", "inspection_work"]
)
async def test_saved_draft_is_rechecked_before_sending(
    workshop: Workshop,
    reason: str,
) -> None:
    source = _SOURCE
    operations = ("Промыть масляный фильтр.",)
    conclusion = "Проверка выявила отклонение F02."
    if reason == "unrelated_source":
        source = _SOURCE.model_copy(
            update={"text": "Проверьте тепловой зазор клапанов."}
        )
        message = "не найдены ремонтные операции"
    elif reason == "unsupported_work":
        operations += ("Заменить масляный насос.",)
        message = "нет подтверждения для работы «Заменить масляный насос.»."
    elif reason == "inspection_work":
        operations = ("Проверить давление масла.",)
        message = "Заявка — на ремонтные работы"
    else:
        conclusion += " Выпуск запрещён."
        message = "Для ограничения выпуска нужно правило"
    store = SQLiteMechanicStore(workshop.database)
    draft = store.save_draft(
        TicketDraft(
            draft_id="old-draft",
            payload=TicketRequest(
                vehicle_id=_VEHICLE,
                session_id=_SESSION,
                anomaly_type="F02",
                conclusion=conclusion,
                urgency=Urgency.HIGH,
                operations=operations,
                spare_parts=(),
                references=source.references,
            ),
        ),
        login=_USER.login,
        inspection_confirmed=False,
        cited_evidence=(source,),
    )
    with pytest.raises(TicketPolicyError, match=message) as error:
        await workshop.service.confirm_ticket(
            draft.draft_id, draft.revision, user=_USER
        )
    if reason == "unrelated_source":
        assert "отклонение F02 на двигателе ЯМЗ-236М2" in str(error.value)
    assert store.get_draft(draft.draft_id).state == TicketState.DRAFT
    assert not workshop.toir.requests


@pytest.mark.asyncio
@pytest.mark.parametrize("recover_during_send", [False, True])
async def test_concurrent_and_repeated_confirmation_send_one_post(
    workshop: Workshop,
    recover_during_send: bool,
) -> None:
    service, toir = workshop.service, workshop.toir
    draft_id = await _draft_id(service)
    competing_id = await _draft_id(service)
    workshop.diagnostics.barrier = asyncio.Barrier(2)
    toir.release = asyncio.Event()
    async with asyncio.timeout(5), asyncio.TaskGroup() as group:
        tasks = [
            group.create_task(service.confirm_ticket(draft_id, 1, user=_USER))
            for _ in range(2)
        ]
        await toir.entered.wait()
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        assert next(iter(done)).result().state == TicketState.SENDING
        if recover_during_send:
            with workshop.database.connect() as conn:
                conn.execute(
                    "UPDATE ticket_drafts SET sending_at = ? WHERE draft_id = ?",
                    ((datetime.now(UTC) - timedelta(minutes=3)).isoformat(), draft_id),
                )
            payload = toir.requests[0]
            state = service.session_state(payload.vehicle_id, payload.session_id)
            assert state.draft is not None and state.draft.state == TicketState.UNKNOWN
        toir.release.set()
    workshop.diagnostics.barrier = None
    created = await service.confirm_ticket(draft_id, 1, user=_USER)
    assert created.state == TicketState.CREATED
    assert created.ticket_id == "TKT-0001"
    with pytest.raises(DraftConflict, match="По этой проверке"):
        await service.confirm_ticket(competing_id, 1, user=_USER)
    assert len(toir.requests) == 1
    expected_audit = ["ticket_created"]
    if recover_during_send:
        expected_audit.append("ticket_unknown")
    expected_audit.append("ticket_sending")
    assert [entry.event for entry in service.audit_list()][
        : len(expected_audit)
    ] == expected_audit


@pytest.mark.asyncio
async def test_urgency_edit_invalidates_approval_and_requires_new_revision(
    workshop: Workshop,
) -> None:
    service = workshop.service
    draft_id = await _draft_id(service)
    store = SQLiteMechanicStore(workshop.database)
    original = store.get_draft(draft_id)
    # Имитируем сохранённое одобрение, которое ещё не дошло до отправки.
    with workshop.database.connect() as conn:
        conn.execute(
            "UPDATE ticket_drafts SET state = 'approved' WHERE draft_id = ?",
            (draft_id,),
        )
    snapshot = service.session_state(
        original.payload.vehicle_id, original.payload.session_id
    )
    assert snapshot.draft is not None and snapshot.draft.state == TicketState.APPROVED

    revised = service.update_draft(
        draft_id, 1, user=_USER, urgency_override=Urgency.LOW
    )
    assert (revised.revision, revised.state) == (2, TicketState.DRAFT)
    assert revised.content_hash != original.content_hash
    assert revised.recommended_urgency == original.payload.urgency == Urgency.HIGH
    assert revised.urgency_override == revised.payload.urgency == Urgency.LOW
    assert store.get_draft(draft_id) == revised
    with pytest.raises(DraftConflict, match="Ревизия черновика устарела"):
        await service.confirm_ticket(draft_id, 1, user=_USER)
    assert not workshop.toir.requests
    vehicle = workshop.diagnostics.vehicles.get_vehicle(_VEHICLE)
    with pytest.raises(TicketPolicyError, match="Срочность заявки"):
        validate_ticket_request(
            revised.payload,
            vehicle,
            vehicle.sessions[-1],
            matrix=load_applicability(),
            thresholds=load_triage(),
            urgency_rules=load_urgency(),
            cited_evidence=revised.cited_evidence,
        )
    created = await service.confirm_ticket(draft_id, 2, user=_USER)
    assert created.state == TicketState.CREATED
    assert [request.urgency for request in workshop.toir.requests] == [Urgency.LOW]
    audit = next(
        entry for entry in service.audit_list() if entry.event == "draft_updated"
    )
    assert audit.login == _USER.login
    assert audit.details["revision"] == 2
    assert audit.details["urgency_override"] == "low"
    assert audit.details["recommended_urgency"] == "high"


@pytest.mark.asyncio
async def test_history_and_fleet_reflect_created_ticket_and_repeats(
    workshop: Workshop,
) -> None:
    service = workshop.service

    def triage():
        return next(
            item.triage
            for item in service.fleet_overview().vehicles
            if item.vehicle.vehicle_id == _VEHICLE
        )

    before = triage()
    assert before.status != TriageStatus.IN_REPAIR
    by_vehicle = {
        item.vehicle.vehicle_id: item.triage
        for item in service.fleet_overview().vehicles
    }
    assert by_vehicle["O658MX98"].repeat_count == 1
    draft_id = await _draft_id(service)
    created = await service.confirm_ticket(draft_id, 1, user=_USER)
    history, after = service.vehicle_history(_VEHICLE), triage()
    assert after.status == TriageStatus.IN_REPAIR
    assert after.repeat_count == before.repeat_count
    assert (
        service.fleet_overview(engine_model="ЯМЗ-236М2").counts[TriageStatus.IN_REPAIR]
        == 1
    )
    assert history.checks[0].session_id == _SESSION
    (ticket,) = history.tickets
    assert ticket.ticket_id == created.ticket_id
    assert ticket.created_by == _USER.login
    turn = next(entry for entry in service.audit_list() if entry.event == "agent_turn")
    assert turn.details["ticket_id"] == created.ticket_id


@pytest.mark.asyncio
async def test_chat_messages_and_turn_audit_capture_sources_and_cost(
    workshop: Workshop,
) -> None:
    events = await _turn(workshop.service)
    assert events[-1].event == "done"
    (audit,) = workshop.service.audit_list()
    assert (audit.login, audit.event) == (_USER.login, "agent_turn")
    details = audit.details
    assert (details["vehicle_id"], details["session_id"], details["question"]) == (
        _VEHICLE,
        _SESSION,
        "Подготовь черновик заявки.",
    )
    assert details["tools"] == [
        "get_diagnosis",
        "final_answer",
        "search_manual",
        "draft_ticket",
        "final_answer",
    ]
    assert details["evidence"] == [
        {
            "designation": _SOURCE.designation,
            "pdf_page": 19,
            "doc_id": _SOURCE.doc_id,
            "chunk_id": _SOURCE.chunk_id,
        }
    ]
    assert (
        details["answer_kind"],
        details["tokens_in"],
        details["tokens_out"],
        details["cost"],
    ) == (
        "diagnostic",
        24,
        14,
        "0.030",
    )
    assert isinstance(details["latency_ms"], float)
    with workshop.database.connect() as conn:
        messages = conn.execute(
            "SELECT role, content FROM chat_messages WHERE audit_id = ? ORDER BY id",
            (audit.id,),
        ).fetchall()
    assert [(role, json.loads(content)) for role, content in messages] == [
        ("user", details["question"]),
        ("assistant", next(event.data for event in events if event.event == "answer")),
    ]


@pytest.mark.asyncio
async def test_preliminary_draft_requires_audited_inspection(
    workshop: Workshop,
) -> None:
    service = workshop.service
    workshop.diagnostics.preliminary = True
    events = await _turn(service)
    assert (
        next(event for event in events if event.event == "verdict").data["color"]
        == "yellow_preliminary"
    )
    assert all(event.event != "ticket_draft" for event in events)
    with workshop.database.connect() as conn:
        assert conn.execute("SELECT count(*) FROM ticket_drafts").fetchone() == (0,)
    for _ in range(2):
        await service.confirm_inspection(
            user=_USER, vehicle_id=_VEHICLE, session_id=_SESSION
        )
    (audit,) = [
        entry for entry in service.audit_list() if entry.event == "inspection_confirmed"
    ]
    assert audit.login == _USER.login
    assert audit.details["session_id"] == _SESSION
    draft_id = await _draft_id(service)
    assert (
        SQLiteMechanicStore(workshop.database).get_draft(draft_id).inspection_confirmed
    )
    assert (
        await service.confirm_ticket(draft_id, 1, user=_USER)
    ).state == TicketState.CREATED


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status", "state"),
    [(404, TicketState.FAILED), (422, TicketState.FAILED), (503, TicketState.UNKNOWN)],
)
async def test_failed_or_unknown_submission_is_saved_without_retry(
    workshop: Workshop, status: int, state: TicketState
) -> None:
    workshop.toir.status = status
    service = workshop.service
    draft_id = await _draft_id(service)
    result = await service.confirm_ticket(draft_id, 1, user=_USER)
    assert result.state == state
    assert result.message
    assert await service.confirm_ticket(draft_id, 1, user=_USER) == result
    assert not service.vehicle_history(_VEHICLE).tickets
    assert len(workshop.toir.requests) == 1


@pytest.mark.asyncio
async def test_cancelled_submission_preserves_unknown_reservation(
    workshop: Workshop,
) -> None:
    service, toir = workshop.service, workshop.toir
    draft_id = await _draft_id(service)
    toir.release = asyncio.Event()
    async with asyncio.timeout(5):
        submission = asyncio.create_task(
            service.confirm_ticket(draft_id, 1, user=_USER)
        )
        await toir.entered.wait()
        submission.cancel()
        with pytest.raises(asyncio.CancelledError):
            await submission
    assert (
        await service.confirm_ticket(draft_id, 1, user=_USER)
    ).state == TicketState.UNKNOWN
    assert len(toir.requests) == 1


def test_upgrade_from_auth_v2_preserves_audit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    database = Database(tmp_path / "from-v2.sqlite")
    with monkeypatch.context() as patch:
        patch.setattr(database_module, "_MIGRATIONS", database_module._MIGRATIONS[:2])
        database.initialize()
        SQLiteAuthStore(database).append(_USER.login, "login", {})
    database.initialize()
    with database.connect() as conn:
        assert conn.execute("PRAGMA user_version").fetchone() == (10,)
        tables = {
            name
            for (name,) in conn.execute(
                "SELECT name FROM sqlite_schema WHERE type = 'table'"
            )
        }
    assert tables == {
        "users",
        "consents",
        "audit_log",
        "chat_messages",
        "diagnosis_snapshots",
        "ticket_drafts",
        "tickets",
        "fleet_prices",
        "question_quota",
        "agent_turn_traces",
        "admin_signal_resolutions",
    }
    (audit,) = SQLiteMechanicStore(database).list_audit(limit=1)
    assert (audit.login, audit.event, audit.details) == (_USER.login, "login", {})


def test_upgrade_masks_legacy_questions_in_both_tables(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    database = Database(tmp_path / "from-v5.sqlite")
    question = "Позвоните по номеру +7 (900) 123-45-67, почта demo@example.test."
    with monkeypatch.context() as patch:
        patch.setattr(database_module, "_MIGRATIONS", database_module._MIGRATIONS[:5])
        database.initialize()
        with database.connect() as conn:
            audit_id = append_audit(
                conn,
                datetime.now(UTC).isoformat(),
                _USER.login,
                "agent_turn",
                {"vehicle_id": _VEHICLE, "session_id": _SESSION, "question": question},
            )
            conn.execute(
                """
                INSERT INTO chat_messages (audit_id, vehicle_id, session_id, role, content)
                VALUES (?, ?, ?, 'user', ?)
                """,
                (audit_id, _VEHICLE, _SESSION, json.dumps(question)),
            )

    database.initialize()
    store = SQLiteMechanicStore(database)
    (audit,) = store.list_audit(limit=1)
    (message,) = store.list_messages(_VEHICLE, _SESSION)
    assert audit.id == audit_id
    expected = "Позвоните по номеру [скрыто], почта [скрыто]."
    assert audit.details["question"] == message.text == expected
