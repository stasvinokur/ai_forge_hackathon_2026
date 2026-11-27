"""Чтение предметных справочников YAML."""

from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, StrictBool, TypeAdapter

from mechanic.application.agent.procedures import ActionForms, ProcedureActions
from mechanic.application.knowledge import FaultTerms, ManufacturerContact
from mechanic.domain.delay_cost import DelayCostByEngine, DelayCostRule
from mechanic.domain.models import AnomalyCode, ManualPage, NonEmptyText
from mechanic.domain.norms import Norm, ProcedureCondition
from mechanic.domain.parts import KitPart, PartsKit
from mechanic.domain.rules.applicability import Applicability, ApplicabilityMatrix
from mechanic.domain.rules.ticket_policy import UrgencyPolicy
from mechanic.domain.rules.triage import TriageThresholds

DEFAULT_CONFIG_DIR = Path(__file__).resolve().parents[4] / "config"


class _DocumentedApplicability(BaseModel, extra="forbid"):
    applicable: StrictBool
    reason: NonEmptyText
    ref: ManualPage
    quote: NonEmptyText


class _UnknownApplicability(BaseModel, extra="forbid"):
    applicable: Literal["unknown"]
    reason: NonEmptyText


class _PartsCatalog(BaseModel, extra="forbid"):
    kits: tuple[PartsKit, ...]


def _read_yaml(path: Path) -> object:
    with path.open(encoding="utf-8") as file:
        return yaml.safe_load(file)


def load_applicability(config_dir: Path = DEFAULT_CONFIG_DIR) -> ApplicabilityMatrix:
    """Пропускает неизвестные пары, для которых domain возвращает None."""
    entries = TypeAdapter(
        dict[
            NonEmptyText,
            dict[AnomalyCode, _DocumentedApplicability | _UnknownApplicability],
        ]
    ).validate_python(_read_yaml(config_dir / "applicability.yaml"))
    return {
        engine: {
            code: Applicability(
                applicable=entry.applicable, reason=entry.reason, ref=entry.ref
            )
            for code, entry in row.items()
            if isinstance(entry, _DocumentedApplicability)
        }
        for engine, row in entries.items()
    }


def load_fault_terms(config_dir: Path = DEFAULT_CONFIG_DIR) -> dict[str, FaultTerms]:
    return TypeAdapter(dict[AnomalyCode, FaultTerms]).validate_python(
        _read_yaml(config_dir / "fault_terms.yaml")
    )


def load_procedure_actions(config_dir: Path = DEFAULT_CONFIG_DIR) -> ProcedureActions:
    return ProcedureActions(
        TypeAdapter(dict[NonEmptyText, ActionForms]).validate_python(
            _read_yaml(config_dir / "procedure_actions.yaml")
        )
    )


def load_delay_cost(
    config_dir: Path = DEFAULT_CONFIG_DIR,
) -> dict[str, DelayCostRule | DelayCostByEngine]:
    return TypeAdapter(dict[AnomalyCode, DelayCostRule | DelayCostByEngine]).validate_python(
        _read_yaml(config_dir / "delay_cost.yaml")
    )


def load_norms(config_dir: Path = DEFAULT_CONFIG_DIR) -> tuple[Norm | ProcedureCondition, ...]:
    return TypeAdapter(tuple[Norm | ProcedureCondition, ...]).validate_python(
        _read_yaml(config_dir / "norms.yaml")
    )


def load_manufacturer_contacts(
    config_dir: Path = DEFAULT_CONFIG_DIR,
) -> dict[str, ManufacturerContact]:
    entries = TypeAdapter(dict[NonEmptyText, ManufacturerContact | None]).validate_python(
        _read_yaml(config_dir / "manufacturer_contacts.yaml")
    )
    return {doc_id: contact for doc_id, contact in entries.items() if contact is not None}


def load_parts_kits(
    config_dir: Path = DEFAULT_CONFIG_DIR,
) -> dict[tuple[str, str], tuple[KitPart, ...]]:
    catalog = _PartsCatalog.model_validate(_read_yaml(config_dir / "parts_kits.yaml"))
    kits: dict[tuple[str, str], tuple[KitPart, ...]] = {}
    for kit in catalog.kits:
        key = (kit.engine, kit.code)
        if key in kits:
            raise ValueError(
                f"Дублирующийся комплект деталей для {kit.engine}/{kit.code}."
            )
        kits[key] = kit.parts
    return kits


def load_urgency(config_dir: Path = DEFAULT_CONFIG_DIR) -> UrgencyPolicy:
    return UrgencyPolicy.model_validate(_read_yaml(config_dir / "urgency.yaml"))


def load_triage(config_dir: Path = DEFAULT_CONFIG_DIR) -> TriageThresholds:
    return TriageThresholds.model_validate(_read_yaml(config_dir / "triage.yaml"))
