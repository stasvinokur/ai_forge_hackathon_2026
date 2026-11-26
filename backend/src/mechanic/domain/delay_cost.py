"""Справочник узлов для оценки цены отказа."""

from pydantic import BaseModel

from mechanic.domain.models import NonEmptyText


class DelayCostRule(BaseModel, extra="forbid", frozen=True):
    failed_node: NonEmptyText
    index_category: NonEmptyText
    basis: NonEmptyText


type DelayCostByEngine = dict[NonEmptyText, DelayCostRule]
