"""Guarda: ids de revisão do Alembic cabem em alembic_version.version_num (varchar(32))."""

from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory

MAX_REVISION_LEN = 32
BACKEND_DIR = Path(__file__).resolve().parents[1]


def _script_directory() -> ScriptDirectory:
    cfg = Config()
    cfg.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    return ScriptDirectory.from_config(cfg)


def test_revision_ids_fit_version_num_column() -> None:
    revisions = list(_script_directory().walk_revisions())
    assert revisions
    too_long = [r.revision for r in revisions if len(r.revision) > MAX_REVISION_LEN]
    assert not too_long, f"ids > {MAX_REVISION_LEN} chars: {too_long}"


def test_single_head() -> None:
    assert len(_script_directory().get_heads()) == 1
