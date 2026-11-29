#!/usr/bin/env bash
# Publica la rama "data" (un solo commit que se reescribe) con DOS salvaguardas contra el borrado del histórico.
#
#  1. Antes de reemplazar la rama se compara con lo que hay publicado: el histórico solo crece (historico.csv, alarmas_historicas.csv,
#     disponibilidad.csv, energia_exportada.csv). Si lo que se va a subir tiene MENOS filas que lo publicado, se aborta el push
#     (salvo FORZAR_REDUCCION=1, solo para una limpieza hecha a propósito).
#  2. Una vez por día (UTC) la versión que acaba de pasar la salvaguarda 1 se copia a la rama «data-respaldo» (un solo commit). Solo se actualiza si
#     tiene al menos tantas filas como el respaldo anterior, así el respaldo tampoco puede ser pisado por una copia vacía.
#
# Uso (desde la raíz del repo, tras trabajar en ./datos):  bash .github/scripts/guardar_data.sh "mensaje de commit"
set -u
MSG="${1:?falta el mensaje de commit}"
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# DATA_REMOTE solo se usa en las pruebas locales (tests/test_proteccion_data.sh)
REMOTE="${DATA_REMOTE:-https://x-access-token:${GITHUB_TOKEN:?falta GITHUB_TOKEN}@github.com/${GITHUB_REPOSITORY:?falta GITHUB_REPOSITORY}.git}"
ARCHIVOS_QUE_SOLO_CRECEN="historico.csv alarmas_historicas.csv disponibilidad.csv energia_exportada.csv"
BOT=(-c user.name="FusionSolar Bot" -c user.email="fusionsolar-bot@users.noreply.github.com")

filas() {   # filas de un archivo de una referencia git (0 si no existe)
  git -C "$1" show "$2:$3" 2>/dev/null | wc -l | tr -d ' '
}

cd datos || { echo "::error::No existe la carpeta datos"; exit 1; }
git add -A
git "${BOT[@]}" commit -q --allow-empty --amend -m "$MSG" 2>/dev/null || git "${BOT[@]}" commit -q -m "$MSG"

# --- salvaguarda 1: comparar con lo publicado
if bash "$HERE/reintentar.sh" 3 10 git fetch -q --depth 1 origin data; then
  for f in $ARCHIVOS_QUE_SOLO_CRECEN; do
    publicado=$(filas . FETCH_HEAD "$f"); nuevo=$(filas . HEAD "$f")
    if [ "$nuevo" -lt "$publicado" ] && [ "${FORZAR_REDUCCION:-0}" != "1" ]; then
      echo "::error::$f tendría $nuevo filas y la rama data publicada tiene $publicado. NO se publica (el histórico solo crece); se evita un borrado."
      exit 1
    fi
  done
  PUBLICADO_OK=1
else
  # No se pudo leer lo publicado: sin poder comparar no se arriesga el histórico. (Si la rama no existe aún, se permite.)
  timeout 60 git ls-remote --exit-code --heads "$REMOTE" data >/dev/null 2>&1; rc=$?
  if [ "$rc" -ne 2 ]; then
    echo "::error::No se pudo comparar con la rama data publicada (código $rc). No se publica nada esta vez."
    exit 1
  fi
  PUBLICADO_OK=0
fi

bash "$HERE/reintentar.sh" 3 10 git push -q --force origin HEAD:data || exit 1

# --- salvaguarda 2: respaldo diario en «data-respaldo»
if [ "${PUBLICADO_OK:-0}" = "1" ]; then
  hoy=$(date -u +%Y-%m-%d)
  if git fetch -q --depth 1 origin data-respaldo 2>/dev/null; then
    dia_resp=$(git log -1 --format=%cs FETCH_HEAD)
    filas_resp=$(filas . FETCH_HEAD historico.csv)
  else
    dia_resp=""; filas_resp=0
  fi
  if [ "$dia_resp" != "$hoy" ] && [ "$(filas . HEAD historico.csv)" -ge "$filas_resp" ]; then
    bash "$HERE/reintentar.sh" 3 10 git push -q --force origin HEAD:refs/heads/data-respaldo \
      && echo "Respaldo diario actualizado en la rama data-respaldo ($hoy)." \
      || echo "::warning::No se pudo actualizar data-respaldo (no afecta a los datos)."
  fi
fi
