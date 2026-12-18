from app.services import agent_manifests, branding

# Nomes de franquias/personagens de terceiros que não podem aparecer na apresentação pública.
FORBIDDEN_REFERENCES = ("avengers", "vingadores", "marvel", "jarvis")


def test_brand_profiles_cover_all_agents():
    expected = set(agent_manifests.load_manifests())
    profiles = branding.load_profiles()
    assert set(profiles) == {"neutral", "aurora"}
    assert all(set(profile.agents) == expected for profile in profiles.values())


def test_default_profile_is_aurora():
    assert branding.active_profile().key == "aurora"


def test_neutral_profile_has_functional_presentation():
    neutral = branding.load_profiles()["neutral"]
    presentation = " ".join(
        [
            neutral.app_name,
            neutral.orchestrator_name,
            neutral.protocol_name,
            *(agent.name for agent in neutral.agents.values()),
        ]
    ).lower()
    assert neutral.legacy is False
    assert neutral.wake_word == "Central"
    for protected_reference in FORBIDDEN_REFERENCES:
        assert protected_reference not in presentation


def test_aurora_profile_usa_codinomes_originais():
    profile = branding.load_profiles()["aurora"]
    assert profile.legacy is False
    assert profile.app_name == "Aurora"
    assert profile.orchestrator_name == "Aurora"
    assert profile.wake_word == "Aurora"
    assert profile.agents["aurora"].name == "Aurora"
    assert profile.agents["pilar"].name == "Pilar"
    assert profile.agents["pilar"].role == "Arquitetura de software"
    presentation = " ".join(
        [profile.app_name, profile.protocol_name, *(agent.name for agent in profile.agents.values())]
    ).lower()
    for protected_reference in FORBIDDEN_REFERENCES:
        assert protected_reference not in presentation
