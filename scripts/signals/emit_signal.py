#!/usr/bin/env python3
"""Grava um sinal da Aurora em `<dir>/<source>.jsonl` (stdlib apenas, com `flock`).

Contrato em `docs/aurora/sinais.md`. Exemplo:

    emit_signal.py --source outlook --kind email_importante --severity warning \
        --title "E-mail de Fulano: contrato" --body "Pede aprovação até hoje" \
        --dedupe-key outlook:msg-123 --data '{"from": "fulano@example.com", "subject": "Contrato"}'

Diretório: `--dir`, senão env `SIGNALS_DIR`, senão `storage/signals` (relativo ao cwd).
Código de saída: 0 gravado; 2 sinal inválido; 1 erro de E/S.
"""

from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

SEVERITIES = ("info", "warning", "critical")
SOURCE_OUTLOOK = "outlook"
TITLE_MAX = 200
BODY_MAX = 1000
OUTLOOK_BODY_MAX = 300
DATA_MAX_BYTES = 4096
ROTATE_BYTES = 5 * 1024 * 1024
DEFAULT_DIR = "storage/signals"
OUTLOOK_DATA_ALLOWLIST = frozenset(
    {"from", "sender", "remetente", "subject", "assunto", "reason", "motivo", "url", "action_url", "importance"}
)
HTML_MARKERS = ("<html", "<body", "<div", "<p>", "<br", "<table", "<span", "</")


class InvalidSignal(ValueError):
    pass


def _clean_data(source: str, raw: object) -> dict:
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise InvalidSignal("--data deve ser um objeto JSON")
    data = dict(raw)
    if source == SOURCE_OUTLOOK:
        data = {k: v for k, v in data.items() if str(k).lower() in OUTLOOK_DATA_ALLOWLIST}
    if len(json.dumps(data, ensure_ascii=False)) > DATA_MAX_BYTES:
        return {"truncated": True}
    return data


def _clean_body(source: str, body: str) -> str:
    body = body.strip()[:BODY_MAX]
    if source != SOURCE_OUTLOOK:
        return body
    if any(marker in body.lower() for marker in HTML_MARKERS):
        return ""
    return body[:OUTLOOK_BODY_MAX]


def _parse_at(value: str | None) -> datetime:
    if not value:
        return datetime.now(timezone.utc).astimezone()
    try:
        moment = datetime.fromisoformat(value)
    except ValueError as exc:
        raise InvalidSignal("--at não é ISO8601") from exc
    if moment.tzinfo is None:
        raise InvalidSignal("--at precisa de fuso (ex.: 2026-11-14T09:00:00-03:00)")
    return moment


def build_signal(args: argparse.Namespace) -> dict:
    source = (args.source or "").strip().lower()
    kind = (args.kind or "").strip()
    title = (args.title or "").strip()[:TITLE_MAX]
    if not (source and kind and title):
        raise InvalidSignal("source, kind e title são obrigatórios")
    if not all(ch.isalnum() or ch in "-_." for ch in source):
        raise InvalidSignal("source inválido (use letras, números, '-', '_' e '.')")
    if args.severity not in SEVERITIES:
        raise InvalidSignal("severity deve ser info, warning ou critical")
    try:
        data = _clean_data(source, json.loads(args.data) if args.data else None)
    except ValueError as exc:
        if isinstance(exc, InvalidSignal):
            raise
        raise InvalidSignal("--data não é JSON válido") from exc
    at = _parse_at(args.at)
    key = (args.dedupe_key or "").strip()[:120]
    if not key:
        digest = hashlib.sha1(f"{source}|{kind}|{title}|{at.isoformat()}".encode(), usedforsecurity=False)
        key = "auto:" + digest.hexdigest()[:16]
    return {
        "at": at.isoformat(timespec="seconds"),
        "source": source,
        "kind": kind,
        "severity": args.severity,
        "title": title,
        "body": _clean_body(source, args.body or ""),
        "dedupe_key": key,
        "data": data,
    }


def write_signal(signal: dict, directory: Path) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / f"{signal['source']}.jsonl"
    line = json.dumps(signal, ensure_ascii=False) + "\n"
    fd = os.open(directory / f"{signal['source']}.lock", os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        try:
            if target.exists() and target.stat().st_size >= ROTATE_BYTES:
                stamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
                target.replace(target.with_name(f"{target.stem}.{stamp}.jsonl.old"))
            with target.open("a", encoding="utf-8") as handle:
                handle.write(line)
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)
    return target


def make_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Grava um sinal da Aurora (storage/signals/<source>.jsonl).")
    parser.add_argument("--source", required=True, help="produtor: outlook, azure, radar, ...")
    parser.add_argument("--kind", required=True, help="tipo: email_importante, pr_review, ...")
    parser.add_argument("--severity", required=True, choices=SEVERITIES)
    parser.add_argument("--title", required=True)
    parser.add_argument("--body", default="")
    parser.add_argument("--dedupe-key", default="", help="mesma chave = mesmo assunto (não reemite)")
    parser.add_argument("--data", default="", help="objeto JSON com detalhes (sem corpo de e-mail)")
    parser.add_argument("--at", default="", help="ISO8601 com fuso; padrão: agora")
    parser.add_argument("--dir", default="", help="diretório; padrão: env SIGNALS_DIR ou storage/signals")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = make_parser().parse_args(argv)
    directory = Path(args.dir or os.environ.get("SIGNALS_DIR") or DEFAULT_DIR)
    try:
        signal = build_signal(args)
        target = write_signal(signal, directory)
    except InvalidSignal as exc:
        sys.stderr.write(f"sinal inválido: {exc}\n")
        return 2
    except OSError as exc:
        sys.stderr.write(f"erro de E/S: {exc.__class__.__name__}\n")
        return 1
    sys.stdout.write(f"{target} <- {signal['dedupe_key']}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
