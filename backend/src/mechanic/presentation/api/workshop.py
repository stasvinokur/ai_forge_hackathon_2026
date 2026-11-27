"""HTTP API диагностики, чата, руководств, заявок и парка."""

from collections.abc import AsyncIterator
from contextlib import aclosing
from typing import Annotated, Any, cast

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request, Response
from sse_starlette import EventSourceResponse, JSONServerSentEvent
from starlette.concurrency import run_in_threadpool

from mechanic.application.ports import PageRendererPort
from mechanic.application.use_cases.mechanic import (
    MechanicService,
    SessionState,
    TicketConfirmation,
    TicketDraftView,
)
from mechanic.application.use_cases.question_quota import DailyQuestionQuota
from mechanic.application.vehicle_memory import VehicleResume
from mechanic.domain.models import NonEmptyText, Role, User
from mechanic.domain.rules.triage import TriageStatus
from mechanic.presentation.api.auth import AuthErrorResponse, require_role
from mechanic.presentation.api.schemas import (
    AuditRecord,
    ChatMessage,
    ChatRequest,
    CheckSelection,
    DraftRevision,
    DraftUpdate,
    FleetCounts,
    FleetResponse,
    FleetVehicle,
    InspectionConfirmation,
    Session,
    TicketSummary,
    VehicleDetail,
    VehicleHistoryResponse,
    VehicleListItem,
    VehicleSummary,
)

_mechanic = Depends(require_role(Role.MECHANIC))
_MAX_AUDIT_PAGE_PARAM = 2**63 - 1
type OpenAPIResponses = dict[int | str, dict[str, Any]]

_errors: OpenAPIResponses = {
    401: {"model": AuthErrorResponse, "description": "Требуется вход"},
    403: {"model": AuthErrorResponse, "description": "Требуется согласие или доступ"},
    422: {"model": AuthErrorResponse, "description": "Некорректные данные запроса"},
}
_not_found: OpenAPIResponses = {
    404: {"model": AuthErrorResponse, "description": "Не найдено"}
}
_conflict: OpenAPIResponses = {
    409: {
        "model": AuthErrorResponse,
        "description": "Действие недоступно в текущем состоянии",
    }
}
_external_error: OpenAPIResponses = {
    502: {"model": AuthErrorResponse, "description": "Ошибка внешнего сервиса"}
}
router = APIRouter(prefix="/api", dependencies=[_mechanic], responses=_errors)
chief_router = APIRouter(
    prefix="/api",
    dependencies=[Depends(require_role(Role.CHIEF))],
    responses=_errors,
)

MechanicUser = Annotated[User, _mechanic]


def _get_service(request: Request) -> MechanicService:
    return cast(MechanicService, request.app.state.mechanic)


def _get_renderer(request: Request) -> PageRendererPort:
    return request.app.state.page_renderer


def _get_question_quota(request: Request) -> DailyQuestionQuota:
    return cast(DailyQuestionQuota, request.app.state.question_quota)


Service = Annotated[MechanicService, Depends(_get_service)]
Renderer = Annotated[PageRendererPort, Depends(_get_renderer)]
QuestionQuota = Annotated[DailyQuestionQuota, Depends(_get_question_quota)]


@router.get("/vehicles", summary="Машины и последние проверки")
def vehicles(service: Service) -> list[VehicleListItem]:
    return [
        VehicleListItem.from_item(item)
        for item in service.fleet_overview(include_delay_costs=False).vehicles
    ]


@router.get("/vehicles/{vehicle_id}", summary="Карточка машины", responses=_not_found)
def vehicle_detail(vehicle_id: str, service: Service) -> VehicleDetail:
    history = service.vehicle_history(vehicle_id)
    summary = VehicleSummary.from_vehicle(history.vehicle, history.triage)
    return VehicleDetail(
        **summary.model_dump(),
        sessions=tuple(Session.from_check(check) for check in history.checks),
    )


@router.get(
    "/vehicles/{vehicle_id}/history", summary="История машины", responses=_not_found
)
def vehicle_history(vehicle_id: str, service: Service) -> VehicleHistoryResponse:
    return VehicleHistoryResponse.from_history(service.vehicle_history(vehicle_id))


@router.get(
    "/vehicles/{vehicle_id}/resume",
    summary="На чём остановились по машине",
    responses=_not_found,
)
def vehicle_resume(vehicle_id: str, service: Service) -> VehicleResume:
    return service.resume(vehicle_id)


@router.get(
    "/vehicles/{vehicle_id}/sessions/{session_id}/state",
    summary="Снимок состояния проверки",
    responses=_not_found,
)
def session_state(vehicle_id: str, session_id: str, service: Service) -> SessionState:
    return service.session_state(vehicle_id, session_id)


@router.post(
    "/chat",
    summary="Чат с агентом",
    response_class=EventSourceResponse,
    responses={
        200: {
            "description": "Поток событий SSE",
            "content": {"text/event-stream": {"schema": {"type": "string"}}},
        },
        429: {
            "model": AuthErrorResponse,
            "description": "Исчерпан дневной лимит вопросов",
            "headers": {"Retry-After": {"schema": {"type": "integer"}}},
        },
        **_not_found,
    },
)
async def chat(
    body: ChatRequest, user: MechanicUser, service: Service, quota: QuestionQuota
) -> EventSourceResponse:
    service.validate_chat_selection(body.vehicle_id, body.session_id)
    retry_after = await run_in_threadpool(quota.retry_after, user.login)
    if retry_after is not None:
        raise HTTPException(
            429,
            "Дневной лимит вопросов исчерпан. Попробуйте завтра.",
            headers={"Retry-After": str(retry_after)},
        )

    async def stream() -> AsyncIterator[JSONServerSentEvent]:
        async with aclosing(
            service.ask_question(
                user=user,
                vehicle_id=body.vehicle_id,
                session_id=body.session_id,
                question=body.message,
                draft_requested=body.draft_requested,
            )
        ) as events:
            async for event in events:
                yield JSONServerSentEvent(event.data, event=event.event)

    return EventSourceResponse(stream())


@router.get(
    "/chat/{vehicle_id}/messages",
    summary="История сообщений",
    response_model_exclude_unset=True,
    responses=_not_found,
)
def chat_messages(
    vehicle_id: str, service: Service, session_id: NonEmptyText | None = None
) -> list[ChatMessage]:
    messages = []
    for message in service.chat_messages(vehicle_id, session_id):
        data = message.model_dump(exclude_unset=True)
        if message.answer is not None:
            data["answer"] = {"status": None, "nearest": [], **message.answer}
        messages.append(ChatMessage.model_validate(data))
    return messages


@router.post(
    "/inspection/confirm",
    summary="Подтвердить дефект по результатам осмотра",
    responses=_not_found | _conflict | _external_error,
)
async def confirm_inspection(
    body: CheckSelection, user: MechanicUser, service: Service
) -> InspectionConfirmation:
    await service.confirm_inspection(
        user=user, vehicle_id=body.vehicle_id, session_id=body.session_id
    )
    return InspectionConfirmation(inspection_confirmed=True)


@router.patch(
    "/tickets/drafts/{draft_id}",
    summary="Изменить срочность или детали черновика",
    responses=_not_found | _conflict,
)
def update_draft(
    draft_id: str, body: DraftUpdate, user: MechanicUser, service: Service
) -> TicketDraftView:
    draft = service.update_draft(
        draft_id,
        body.revision,
        user=user,
        urgency_override=body.urgency_override
        if "urgency_override" in body.model_fields_set
        else "unchanged",
        spare_parts=body.spare_parts if "spare_parts" in body.model_fields_set else None,
    )
    return service.draft_view(draft)


@router.post(
    "/tickets/drafts/{draft_id}/confirm",
    summary="Подтвердить отправку заявки",
    responses=_not_found | _conflict | _external_error,
)
async def confirm_ticket(
    draft_id: str, body: DraftRevision, user: MechanicUser, service: Service
) -> TicketConfirmation:
    return await service.confirm_ticket(draft_id, body.revision, user=user)


@router.get("/tickets", summary="Отправленные заявки")
def tickets(
    service: Service, vehicle_id: NonEmptyText | None = None
) -> list[TicketSummary]:
    return [
        TicketSummary.from_ticket(ticket) for ticket in service.list_tickets(vehicle_id)
    ]


@router.get(
    "/pages/{doc_id}/{pdf_page}.png",
    summary="Изображение страницы руководства",
    response_class=Response,
    responses={
        200: {
            "content": {"image/png": {"schema": {"type": "string", "format": "binary"}}}
        },
        **_not_found,
        **_external_error,
    },
)
def page_png(
    doc_id: str,
    pdf_page: Annotated[int, Path(ge=1)],
    renderer: Renderer,
    highlight: str | None = None,
) -> Response:
    page = renderer.render_with_highlight(doc_id, pdf_page, highlight)
    return Response(
        page.png, media_type="image/png", headers={"X-Highlight": page.highlight.value}
    )


@chief_router.get("/fleet", summary="Сводка по парку")
def fleet(service: Service, engine_model: NonEmptyText | None = None) -> FleetResponse:
    overview = service.fleet_overview(engine_model=engine_model)
    return FleetResponse(
        counts=FleetCounts.model_validate(overview.counts),
        vehicles=tuple(
            FleetVehicle(
                **VehicleListItem.from_item(item).model_dump(),
                reason=item.triage.reason,
                repeat_codes=item.repeat_codes,
                has_ticket=item.triage.status == TriageStatus.IN_REPAIR,
                delay_cost=item.delay_cost,
            )
            for item in overview.vehicles
        ),
    )


@chief_router.get("/audit", summary="Журнал аудита")
def audit(
    service: Service,
    vehicle_id: str | None = None,
    event: str | None = None,
    offset: Annotated[int, Query(ge=0, le=_MAX_AUDIT_PAGE_PARAM)] = 0,
    limit: Annotated[int, Query(ge=1, le=_MAX_AUDIT_PAGE_PARAM)] = 100,
) -> list[AuditRecord]:
    entries = service.audit_list(
        limit=limit, offset=offset, vehicle_id=vehicle_id, event=event
    )
    return [AuditRecord.from_entry(entry) for entry in entries]
