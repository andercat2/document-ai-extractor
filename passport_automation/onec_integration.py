from __future__ import annotations

import base64
import json
import socket
import ssl
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd
from pandas.errors import EmptyDataError


ONEC_EXCHANGE_JSON_NAME = "Пакет_обмена_1С.json"
ONEC_EXCHANGE_ZIP_NAME = "Пакет_обмена_1С.zip"
ONEC_EXCHANGE_LOG_NAME = "Журнал_обмена_1С.json"


@dataclass
class OneCIntegrationConfig:
    endpoint: str
    username: str = ""
    password: str = ""
    token: str = ""
    timeout_seconds: int = 30
    verify_ssl: bool = True
    send_format: str = "zip"


@dataclass
class OneCTransferResult:
    success: bool
    endpoint: str
    status_code: int
    response_text: str
    package_path: str
    send_format: str
    sent_at_utc: str


def _read_csv_records(csv_path: Path) -> list[dict[str, Any]]:
    if not csv_path.exists():
        return []
    try:
        return pd.read_csv(csv_path).fillna("").to_dict(orient="records")
    except EmptyDataError:
        return []


def _collect_relative_files(output_dir: Path) -> list[str]:
    candidates: list[Path] = []
    explicit_files = [
        output_dir / "documents_for_1c.csv",
        output_dir / "parts_registry.csv",
        output_dir / "parts_registry.xlsx",
        output_dir / "cabinets.csv",
        output_dir / "cabinet_documents.csv",
        output_dir / "digital_key_journal.csv",
        output_dir / "serial_numbers.csv",
        output_dir / "documents.xlsx",
        output_dir / "review_report.html",
        output_dir / "results.json",
        output_dir / "Карточки_привязки.csv",
        output_dir / "Карточки_привязки.html",
    ]
    for file_path in explicit_files:
        if file_path.exists():
            candidates.append(file_path)

    for directory_name in [
        "Паспорта_со_штрихкодом",
        "Штрихкоды_документов",
        "Штрихкоды_шкафов",
        "Карточки_шкафов",
        "Превью_страниц",
    ]:
        directory = output_dir / directory_name
        if not directory.exists():
            continue
        for file_path in sorted(directory.rglob("*")):
            if file_path.is_file():
                candidates.append(file_path)

    unique_rel_paths: list[str] = []
    seen: set[str] = set()
    for path in candidates:
        rel = str(path.relative_to(output_dir))
        if rel not in seen:
            seen.add(rel)
            unique_rel_paths.append(rel)
    return unique_rel_paths


def build_onec_exchange_payload(output_dir: Path) -> dict[str, Any]:
    artifacts = {
        "documents_for_1c": _read_csv_records(output_dir / "documents_for_1c.csv"),
        "parts_registry": _read_csv_records(output_dir / "parts_registry.csv"),
        "cabinets": _read_csv_records(output_dir / "cabinets.csv"),
        "cabinet_documents": _read_csv_records(output_dir / "cabinet_documents.csv"),
        "digital_key_journal": _read_csv_records(output_dir / "digital_key_journal.csv"),
        "serial_numbers": _read_csv_records(output_dir / "serial_numbers.csv"),
        "manual_bindings": _read_csv_records(output_dir / "Карточки_привязки.csv"),
    }

    return {
        "exchange_format": "document-extractor-1c-http-v1",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "source_application": "document_ai_extractor",
        "output_directory": output_dir.name,
        "counts": {
            "documents": len(artifacts["documents_for_1c"]),
            "parts_registry_rows": len(artifacts["parts_registry"]),
            "cabinets": len(artifacts["cabinets"]),
            "cabinet_documents": len(artifacts["cabinet_documents"]),
            "serial_numbers": len(artifacts["serial_numbers"]),
            "digital_key_rows": len(artifacts["digital_key_journal"]),
        },
        "files_manifest": _collect_relative_files(output_dir),
        "payload": artifacts,
    }


def write_onec_exchange_package(output_dir: Path) -> dict[str, str]:
    output_dir.mkdir(parents=True, exist_ok=True)
    json_path = output_dir / ONEC_EXCHANGE_JSON_NAME
    zip_path = output_dir / ONEC_EXCHANGE_ZIP_NAME
    log_path = output_dir / ONEC_EXCHANGE_LOG_NAME

    payload = build_onec_exchange_payload(output_dir)
    json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.write(json_path, arcname=ONEC_EXCHANGE_JSON_NAME)
        for rel_path in payload["files_manifest"]:
            absolute_path = output_dir / rel_path
            if absolute_path.exists() and absolute_path.is_file():
                archive.write(absolute_path, arcname=rel_path)

    if not log_path.exists():
        log_path.write_text("[]", encoding="utf-8")

    return {
        "onec_exchange_json": str(json_path.resolve()),
        "onec_exchange_zip": str(zip_path.resolve()),
        "onec_exchange_log": str(log_path.resolve()),
    }


def _append_exchange_log(log_path: Path, entry: dict[str, Any]) -> None:
    try:
        payload = json.loads(log_path.read_text(encoding="utf-8")) if log_path.exists() else []
        if not isinstance(payload, list):
            payload = []
    except Exception:
        payload = []
    payload.append(entry)
    log_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def send_onec_exchange_package(output_dir: Path, config: OneCIntegrationConfig) -> OneCTransferResult:
    if not config.endpoint.strip():
        raise ValueError("Не указан endpoint для 1С HTTP-сервиса.")

    package_paths = write_onec_exchange_package(output_dir)
    log_path = Path(package_paths["onec_exchange_log"])

    if config.send_format == "json":
        package_path = Path(package_paths["onec_exchange_json"])
        content_type = "application/json; charset=utf-8"
        body = package_path.read_bytes()
    else:
        package_path = Path(package_paths["onec_exchange_zip"])
        content_type = "application/zip"
        body = package_path.read_bytes()

    headers = {
        "Content-Type": content_type,
        "X-Exchange-Format": "document-extractor-1c-http-v1",
        "X-Exchange-Package-Name": urllib.parse.quote(package_path.name, safe=""),
    }
    if config.token.strip():
        headers["Authorization"] = f"Bearer {config.token.strip()}"
    elif config.username.strip():
        credentials = f"{config.username}:{config.password}".encode("utf-8")
        headers["Authorization"] = f"Basic {base64.b64encode(credentials).decode('ascii')}"

    request = urllib.request.Request(
        config.endpoint.strip(),
        data=body,
        headers=headers,
        method="POST",
    )

    context = None
    if not config.verify_ssl:
        context = ssl._create_unverified_context()

    sent_at = datetime.now(timezone.utc).isoformat()
    try:
        with urllib.request.urlopen(request, timeout=config.timeout_seconds, context=context) as response:
            response_text = response.read().decode("utf-8", errors="replace")
            result = OneCTransferResult(
                success=200 <= response.status < 300,
                endpoint=config.endpoint.strip(),
                status_code=response.status,
                response_text=response_text,
                package_path=str(package_path.resolve()),
                send_format=config.send_format,
                sent_at_utc=sent_at,
            )
    except urllib.error.HTTPError as exc:
        response_text = exc.read().decode("utf-8", errors="replace")
        result = OneCTransferResult(
            success=False,
            endpoint=config.endpoint.strip(),
            status_code=exc.code,
            response_text=response_text,
            package_path=str(package_path.resolve()),
            send_format=config.send_format,
            sent_at_utc=sent_at,
        )
    except urllib.error.URLError as exc:
        result = OneCTransferResult(
            success=False,
            endpoint=config.endpoint.strip(),
            status_code=0,
            response_text=str(exc.reason),
            package_path=str(package_path.resolve()),
            send_format=config.send_format,
            sent_at_utc=sent_at,
        )
    except socket.timeout:
        result = OneCTransferResult(
            success=False,
            endpoint=config.endpoint.strip(),
            status_code=0,
            response_text="Превышен таймаут ожидания ответа от HTTP-сервиса 1С.",
            package_path=str(package_path.resolve()),
            send_format=config.send_format,
            sent_at_utc=sent_at,
        )

    _append_exchange_log(log_path, asdict(result))
    return result
