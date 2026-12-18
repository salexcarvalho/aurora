"""Texto falado do Bom dia: saudação, linhas por seção, limite de tamanho e dados externos."""

from __future__ import annotations

from app.services import morning_speech as speech

WEATHER = {
    "available": True,
    "temp_now": 22.4,
    "temp_min": 17.0,
    "temp_max": 29.6,
    "rain": {"will_rain": True, "prob_max": 80, "periods": ["14h-17h", "20h-21h"]},
    "alerts": [{"level": "amarelo", "event": "Vendaval"}],
}


def test_saudacao_pela_hora_com_e_sem_nome():
    assert speech.greeting_for_hour(0) == "Bom dia" and speech.greeting_for_hour(11) == "Bom dia"
    assert speech.greeting_for_hour(12) == "Boa tarde" and speech.greeting_for_hour(17) == "Boa tarde"
    assert speech.greeting_for_hour(18) == "Boa noite" and speech.greeting_for_hour(23) == "Boa noite"
    assert speech.build_speech(greeting="Bom dia", name="Ana", sections={}, tomorrow=False, afternoon=False) == (
        "Bom dia, Ana."
    )
    assert speech.build_speech(greeting="Boa noite", name=None, sections={}, tomorrow=True, afternoon=False) == (
        "Boa noite."
    )


def test_clima_hoje_e_amanha():
    today = speech.weather_line(WEATHER, tomorrow=False)
    assert today == (
        "Agora estão 22 graus, com mínima de 17 graus e máxima de 30 graus. "
        "Chuva prevista das 14 às 17 horas e das 20 às 21 horas. Atenção: alerta amarelo de Vendaval."
    )
    tomorrow = speech.weather_line({**WEATHER, "temp_now": None, "alerts": []}, tomorrow=True)
    assert tomorrow.startswith("Amanhã deve ficar entre 17 graus e 30 graus.")
    assert speech.weather_line({"available": False}, tomorrow=False) is None
    assert "chance de chuva" in speech.weather_line(
        {"available": True, "temp_now": 20, "rain": {"will_rain": True, "periods": []}}, tomorrow=False
    )


def test_reunioes_e_aviso_de_gravacao():
    meetings = {
        "available": True,
        "total": 5,
        "meetings": [{}],
        "missing_recording": [{"title": "A"}, {"title": "B"}, {"title": "C"}, {"title": "D"}],
    }
    line = speech.meetings_line(meetings, tomorrow=False, afternoon=False)
    assert line == "Você tem 5 reuniões hoje. Atenção: A, B e C e mais 1 não estão configuradas para gravar."
    one = speech.meetings_line({**meetings, "total": 1, "missing_recording": [{"title": "A"}]}, True, False)
    assert one == "Você tem 1 reunião amanhã. Atenção: A não está configurada para gravar."
    assert "restantes hoje" in speech.meetings_line({**meetings, "missing_recording": []}, False, True)
    assert speech.meetings_line({"available": True, "total": 0, "meetings": []}, False, False) == "Sem reuniões hoje."
    assert speech.meetings_line({"available": False}, False, False) is None


def test_meetbot_indisponivel_nao_gera_aviso():
    meetings = {"available": False, "total": 2, "meetings": [{}], "missing_recording": []}
    assert speech.meetings_line(meetings, False, False) == "Você tem 2 reuniões hoje."


def test_azure_titulos_curtos_e_sem_quebra_de_linha():
    long_title = "Título " + "muito " * 30 + "\nlongo"
    azure = {
        "available": True,
        "configured": True,
        "count": 4,
        "items": [{"title": "Um"}, {"title": long_title}, {"title": "Três"}, {"title": "Quatro"}],
    }
    line = speech.azure_line(azure)
    assert line.startswith("No Azure você tem 4 atividades na sprint: Um, Título")
    assert "\n" not in line and "Quatro" not in line and "…" in line
    assert speech.azure_line({"available": True, "configured": True, "count": 0, "items": []}) == (
        "Nenhuma atividade pendente na sprint do Azure."
    )
    assert speech.azure_line({"available": True, "configured": True, "error": "x"}) == (
        "Não consegui consultar o Azure DevOps."
    )
    assert speech.azure_line({"available": True, "configured": False}) is None


def test_limite_de_tamanho_descarta_do_fim_para_o_comeco():
    sections = {
        "weather": WEATHER | {"available": True},
        "meetings": {"available": True, "total": 1, "meetings": [{}], "missing_recording": []},
        "projects": {"available": True, "top": [{"name": "Aurora", "suggestion": "x" * 850}]},
    }
    text = speech.build_speech(greeting="Bom dia", name="Ana", sections=sections, tomorrow=False, afternoon=False)
    assert len(text) <= speech.MAX_CHARS
    assert "Sobre Aurora" not in text and "Você tem 1 reunião hoje." in text
