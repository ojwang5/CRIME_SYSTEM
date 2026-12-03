"""Small model registry on top of the MLModel table and joblib files."""
from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path

import joblib
from django.conf import settings
from django.utils import timezone

from ai_engine.models import MLModel

ARTIFACT_DIR = Path(settings.BASE_DIR) / 'ai_engine' / 'artifacts'


def _timestamp() -> str:
    return timezone.localtime().strftime('%Y%m%d-%H%M%S')


def _json_safe(value):
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(v) for v in value]
    if hasattr(value, 'item'):
        return value.item()
    if isinstance(value, float):
        return round(value, 6)
    return value


def save_bundle(name: str, bundle: dict, metrics: dict, version: str | None = None) -> MLModel:
    """Persist a trained bundle and mark it as the active model of its kind."""
    ARTIFACT_DIR.mkdir(parents=True, exist_ok=True)
    version = version or _timestamp()
    path = ARTIFACT_DIR / f'{name}-{version}.joblib'

    joblib.dump(bundle, path, compress=3)
    MLModel.objects.filter(name=name, is_active=True).update(is_active=False)
    record, _ = MLModel.objects.update_or_create(
        name=name,
        version=version,
        defaults={
            'metrics': _json_safe(metrics),
            'trained_at': timezone.now(),
            'is_active': True,
            'file_path': str(path),
        },
    )
    return record


def load_active(name: str):
    record = MLModel.objects.filter(name=name, is_active=True).first()
    if not record or not record.file_path or not os.path.exists(record.file_path):
        return None, None
    try:
        bundle = joblib.load(record.file_path)
    except Exception:
        return None, record
    return bundle, record


def active_model(name: str):
    return MLModel.objects.filter(name=name, is_active=True).first()


def describe_models() -> list[dict]:
    return [
        {
            'name': model.name,
            'version': model.version,
            'trained_at': model.trained_at,
            'metrics': model.metrics,
            'active': model.is_active,
        }
        for model in MLModel.objects.filter(is_active=True).order_by('name')
    ]
