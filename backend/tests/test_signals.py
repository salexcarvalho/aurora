"""Aurora F · contrato de sinais: parser tolerante, saneamento, flock e CLI emit_signal."""

from __future__ import annotations

import importlib.util
import json
import threading
from datetime import datetime, timezone
from pathlib import Path

import pytest

from app.services import signals

CLI_PATH = Path(__file__).resolve().parents[2] / "scripts" / "signals" / "emit_signal.py"
AT = "2026-11-14T09:00:00-03:00"


def _raw(**over):
    base = {
        "at": AT,
        "source": "azure",
        "kind": "pr_review",
        "severity": "warning",
        "title": "PR #12 aguarda seu review",
        "body": "Projeto X",
        "dedupe_key": "azure:pr:12",
        "data": {"url": "https://dev.azure.com/x/pr/12"},
    }
    base.update(over)
    return base


def _load_cli():
    spec = importlib.util.spec_from_file_location("emit_signal_cli", CLI_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_parser_tolerante_pula_e_conta_linhas_invalidas(tmp_path):
    good = json.dumps(_raw())
    lines = [
        good,
        "{json quebrado",
        json.dumps({"at": AT, "source": "x", "kind": "k", "severity": "warning"}),  # sem title
        json.dumps(_raw(severity="urgente")),  # severidade fora do contrato
        json.dumps(_raw(at="ontem")),
        json.dumps(_raw(source="a/b")),
        "[1, 2]",
        "",
        json.dumps(_raw(dedupe_key="azure:pr:13", at="2026-11-14T10:00:00-03:00")),
    ]
    (tmp_path / "azure.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")
    result = signals.read_signals(tmp_path)
    assert [s.dedupe_key for s in result.signals] == ["azure:pr:13", "azure:pr:12"]  # mais recente primeiro
    assert result.skipped == 6


def test_read_diretorio_ausente_e_vazio(tmp_path):
    result = signals.read_signals(tmp_path / "nao-existe")
    assert result.signals == [] and result.skipped == 0


def test_read_junta_todos_os_jsonl_e_filtra_since(tmp_path):
    signals.append_signal(_raw(), tmp_path)
    signals.append_signal(_raw(source="radar", dedupe_key="r1", at="2026-11-14T12:00:00-03:00"), tmp_path)
    (tmp_path / ".heartbeat-state.json").write_text("{}", encoding="utf-8")
    assert {s.source for s in signals.read_signals(tmp_path).signals} == {"azure", "radar"}
    recent = signals.read_signals(tmp_path, since=datetime(2026, 11, 14, 13, 0, tzinfo=timezone.utc).astimezone())
    assert [s.source for s in recent.signals] == ["radar"]


def test_campos_faltando_ganham_defaults(tmp_path):
    sig = signals.normalize(
        {"at": "2026-11-14T09:00:00", "source": "Radar", "kind": "k", "severity": "info", "title": "t"}
    )
    assert sig.source == "radar" and sig.body == "" and sig.data == {}
    assert sig.at.utcoffset() is not None  # sem fuso = Brasília
    assert sig.dedupe_key.startswith("auto:")


def test_outlook_nunca_guarda_corpo_de_email():
    sig = signals.normalize(
        _raw(
            source="outlook",
            kind="email_importante",
            body="<html><body>texto completo do e-mail</body></html>",
            data={"from": "a@b.com", "subject": "Contrato", "body": "corpo", "html": "<p>x</p>", "conteudo": "y"},
        )
    )
    assert sig.body == ""
    assert sig.data == {"from": "a@b.com", "subject": "Contrato"}
    longo = signals.normalize(_raw(source="outlook", body="x" * 900))
    assert len(longo.body) == signals.OUTLOOK_BODY_MAX


def test_title_e_data_sao_limitados():
    sig = signals.normalize(_raw(title="t" * 500, data={"k": "v" * 5000}))
    assert len(sig.title) == signals.TITLE_MAX
    assert sig.data == {"truncated": True}


def test_append_valida_e_levanta(tmp_path):
    with pytest.raises(signals.SignalError):
        signals.append_signal(_raw(severity="alta"), tmp_path)
    assert not list(tmp_path.glob("*.jsonl"))


def test_append_concorrente_com_flock_nao_corrompe(tmp_path):
    def worker(n):
        for i in range(25):
            signals.append_signal(_raw(dedupe_key=f"k{n}-{i}"), tmp_path)

    threads = [threading.Thread(target=worker, args=(n,)) for n in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    result = signals.read_signals(tmp_path)
    assert len(result.signals) == 100 and result.skipped == 0


def test_rotacao_move_arquivo_grande(tmp_path, monkeypatch):
    monkeypatch.setattr(signals, "ROTATE_BYTES", 10)
    signals.append_signal(_raw(), tmp_path)
    signals.append_signal(_raw(dedupe_key="outro"), tmp_path)
    assert len(list(tmp_path.glob("azure.*.jsonl.old"))) == 1
    assert [s.dedupe_key for s in signals.read_signals(tmp_path).signals] == ["outro"]


# ------------------------------------------------------------------ CLI


def test_cli_grava_sinal_valido(tmp_path, capsys):
    cli = _load_cli()
    code = cli.main(
        [
            "--source",
            "azure",
            "--kind",
            "task_atribuida",
            "--severity",
            "warning",
            "--title",
            "Task 77",
            "--dedupe-key",
            "azure:task:77",
            "--at",
            AT,
            "--data",
            '{"url": "https://x.example/77"}',
            "--dir",
            str(tmp_path),
        ]
    )
    assert code == 0 and "azure:task:77" in capsys.readouterr().out
    # o parser do backend lê exatamente o que a CLI gravou
    [sig] = signals.read_signals(tmp_path).signals
    assert (sig.source, sig.kind, sig.severity, sig.dedupe_key) == (
        "azure",
        "task_atribuida",
        "warning",
        "azure:task:77",
    )
    assert sig.data == {"url": "https://x.example/77"}


def test_cli_usa_env_signals_dir_e_gera_chave(tmp_path, monkeypatch):
    cli = _load_cli()
    monkeypatch.setenv("SIGNALS_DIR", str(tmp_path / "env"))
    assert cli.main(["--source", "radar", "--kind", "novidade", "--severity", "info", "--title", "Algo novo"]) == 0
    [sig] = signals.read_signals(tmp_path / "env").signals
    assert sig.dedupe_key.startswith("auto:")


def test_cli_rejeita_invalido_sem_gravar(tmp_path, capsys):
    cli = _load_cli()
    base = ["--source", "azure", "--kind", "k", "--title", "t", "--dir", str(tmp_path)]
    assert cli.main([*base, "--severity", "info", "--at", "2026-11-14T09:00:00"]) == 2  # sem fuso
    assert cli.main([*base, "--severity", "info", "--data", "{quebrado"]) == 2
    assert cli.main([*base, "--severity", "info", "--data", "[1]"]) == 2
    assert (
        cli.main(["--source", "a/b", "--kind", "k", "--title", "t", "--severity", "info", "--dir", str(tmp_path)]) == 2
    )
    assert "sinal inválido" in capsys.readouterr().err
    assert not list(tmp_path.glob("*.jsonl"))
    with pytest.raises(SystemExit):  # argparse recusa severidade fora do contrato
        cli.main([*base, "--severity", "urgente"])


def test_cli_outlook_descarta_corpo(tmp_path):
    cli = _load_cli()
    code = cli.main(
        [
            "--source",
            "outlook",
            "--kind",
            "email_importante",
            "--severity",
            "warning",
            "--title",
            "E-mail de Fulano",
            "--body",
            "<div>corpo html</div>",
            "--data",
            '{"from": "f@x.com", "subject": "S", "body": "corpo"}',
            "--dir",
            str(tmp_path),
        ]
    )
    assert code == 0
    [sig] = signals.read_signals(tmp_path).signals
    assert sig.body == "" and sig.data == {"from": "f@x.com", "subject": "S"}
