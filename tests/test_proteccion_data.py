"""Pruebas de las salvaguardas de la rama «data» (.github/scripts/traer_data.sh y guardar_data.sh) con un repositorio remoto local."""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
TRAER = RAIZ / ".github" / "scripts" / "traer_data.sh"
GUARDAR = RAIZ / ".github" / "scripts" / "guardar_data.sh"


def git(cwd: Path, *args: str) -> str:
    r = subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=cwd, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return r.stdout


def correr(script: Path, cwd: Path, remoto: str, *args: str, extra: dict | None = None) -> subprocess.CompletedProcess:
    env = {**os.environ, "DATA_REMOTE": remoto, "PAUSA_S": "0", "GITHUB_TOKEN": "x", "GITHUB_REPOSITORY": "o/r", **(extra or {})}
    return subprocess.run(["bash", str(script), *args], cwd=cwd, env=env, capture_output=True, text=True, timeout=120)


@pytest.fixture
def remoto(tmp_path: Path) -> str:
    """Remoto local con la rama data (3 filas de histórico + cabecera) ya publicada."""
    bare = tmp_path / "remoto.git"
    subprocess.run(["git", "init", "-q", "--bare", str(bare)], check=True)
    sem = tmp_path / "semilla"
    sem.mkdir()
    git(sem, "init", "-q", "-b", "data")
    (sem / "historico.csv").write_text("h\n1\n2\n3\n")
    git(sem, "add", "-A")
    git(sem, "commit", "-q", "-m", "semilla")
    git(sem, "push", "-q", str(bare), "data")
    return f"file://{bare}"


def test_traer_clona_la_rama_existente(tmp_path: Path, remoto: str) -> None:
    trabajo = tmp_path / "w"
    trabajo.mkdir()
    r = correr(TRAER, trabajo, remoto)
    assert r.returncode == 0, r.stdout + r.stderr
    assert (trabajo / "datos" / "historico.csv").read_text().count("\n") == 4


def test_traer_no_arranca_vacio_si_el_remoto_falla(tmp_path: Path) -> None:
    """El caso del 26/11: ls-remote falla (error de red) -> NO se crea una carpeta vacía, la corrida falla."""
    trabajo = tmp_path / "w"
    trabajo.mkdir()
    r = correr(TRAER, trabajo, f"file://{tmp_path}/no_existe.git")
    assert r.returncode != 0
    assert not (trabajo / "datos").exists()
    assert "SIN escribir nada" in r.stdout


def test_traer_rama_inexistente_solo_con_permiso(tmp_path: Path) -> None:
    bare = tmp_path / "vacio.git"
    subprocess.run(["git", "init", "-q", "--bare", str(bare)], check=True)
    trabajo = tmp_path / "w"
    trabajo.mkdir()
    assert correr(TRAER, trabajo, f"file://{bare}").returncode != 0
    assert not (trabajo / "datos").exists()
    r = correr(TRAER, trabajo, f"file://{bare}", extra={"PERMITIR_DATA_NUEVA": "1"})
    assert r.returncode == 0 and (trabajo / "datos" / ".git").exists()


def test_guardar_bloquea_un_borrado_del_historico(tmp_path: Path, remoto: str) -> None:
    trabajo = tmp_path / "w"
    trabajo.mkdir()
    assert correr(TRAER, trabajo, remoto).returncode == 0
    (trabajo / "datos" / "historico.csv").write_text("h\n1\n")          # histórico reducido (como tras arrancar vacío)
    r = correr(GUARDAR, trabajo, remoto, "Datos prueba")
    assert r.returncode != 0 and "NO se publica" in r.stdout
    publicado = git(tmp_path / "remoto.git", "show", "data:historico.csv")
    assert publicado.count("\n") == 4                                     # lo publicado sigue intacto
    r = correr(GUARDAR, trabajo, remoto, "Datos prueba", extra={"FORZAR_REDUCCION": "1"})
    assert r.returncode == 0


def test_guardar_publica_lo_que_crece_y_crea_el_respaldo_diario(tmp_path: Path, remoto: str) -> None:
    trabajo = tmp_path / "w"
    trabajo.mkdir()
    assert correr(TRAER, trabajo, remoto).returncode == 0
    (trabajo / "datos" / "historico.csv").write_text("h\n1\n2\n3\n4\n")
    r = correr(GUARDAR, trabajo, remoto, "Datos prueba")
    assert r.returncode == 0, r.stdout + r.stderr
    assert git(tmp_path / "remoto.git", "show", "data:historico.csv").count("\n") == 5
    assert git(tmp_path / "remoto.git", "show", "data-respaldo:historico.csv").count("\n") == 5
