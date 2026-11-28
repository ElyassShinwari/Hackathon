# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Every contract model accepts a valid example and rejects it with any required field missing
(13 §4 P2-02 acceptance, "new test needed"). The model list is discovered, so a new model
without an example fails here."""

from __future__ import annotations

import importlib
import inspect
import pkgutil

import pytest
from domain_examples import example, models_with_examples
from pydantic import ValidationError

import sentinel.domain
from sentinel.domain.common import ContractModel

# Models whose every field has a default, by decision: Usage starts at zero; Trigger defaults
# to operator/cli (14 L189 N6); ManagerRecoveredData's lists all default to empty, and its
# validator refuses an event with all of them empty (P3-LC; `test_domain_p3_contracts.py`).
# Any other model must have at least one required field.
NO_REQUIRED_FIELDS = {"Usage", "Trigger", "ManagerRecoveredData"}


def _contract_models() -> list[type[ContractModel]]:
    found: dict[str, type[ContractModel]] = {}
    for info in pkgutil.iter_modules(sentinel.domain.__path__):
        module = importlib.import_module(f"sentinel.domain.{info.name}")
        for name, obj in inspect.getmembers(module, inspect.isclass):
            if (
                issubclass(obj, ContractModel)
                and obj is not ContractModel
                and obj.__module__ == module.__name__
                and not name.startswith("_")
            ):
                found[f"{module.__name__}.{name}"] = obj
    return [found[key] for key in sorted(found)]


MODELS = _contract_models()


def test_every_model_has_an_example() -> None:
    missing = {m.__qualname__ for m in MODELS} - {m.__qualname__ for m in models_with_examples()}
    assert not missing, f"models without an example: {sorted(missing)}"
    assert len(MODELS) >= 90, len(MODELS)


@pytest.mark.parametrize("model", MODELS, ids=lambda m: m.__name__)
def test_valid_example_is_accepted_and_round_trips(model: type[ContractModel]) -> None:
    instance = model.model_validate(example(model))
    again = model.model_validate_json(instance.model_dump_json())
    assert again == instance


@pytest.mark.parametrize("model", MODELS, ids=lambda m: m.__name__)
def test_missing_required_field_is_rejected(model: type[ContractModel]) -> None:
    required = [name for name, field in model.model_fields.items() if field.is_required()]
    if model.__name__ in NO_REQUIRED_FIELDS:
        assert required == []
        return
    assert required, f"{model.__name__} has no required field"
    for name in required:
        data = example(model)
        data.pop(name, None)
        with pytest.raises(ValidationError):
            model.model_validate(data)


@pytest.mark.parametrize("model", MODELS, ids=lambda m: m.__name__)
def test_unknown_field_is_rejected(model: type[ContractModel]) -> None:
    data = example(model)
    data["unexpected_field"] = 1
    with pytest.raises(ValidationError):
        model.model_validate(data)


@pytest.mark.parametrize("model", MODELS, ids=lambda m: m.__name__)
def test_models_are_immutable(model: type[ContractModel]) -> None:
    instance = model.model_validate(example(model))
    first_field = next(iter(model.model_fields))
    with pytest.raises(ValidationError):
        setattr(instance, first_field, getattr(instance, first_field))
