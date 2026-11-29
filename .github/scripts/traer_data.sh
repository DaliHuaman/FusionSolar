#!/usr/bin/env bash
# Trae la rama "data" (Excel + CSV + estados) a la carpeta ./datos.
#
# Regla de oro: un fallo de red o de GitHub NUNCA debe confundirse con «la rama no existe». Antes se usaba
#   if git ls-remote --exit-code --heads ... ; then clone; else carpeta vacía; fi
# y cualquier error pasajero de ls-remote (26/11/2026 16:01 UTC: tardó 2 min y falló) caía en el «else»: la corrida arrancó con la
# carpeta vacía, reconstruyó el Excel desde cero y el «git push --force» borró todo el histórico de la rama.
#
# `git ls-remote --exit-code` devuelve 0 = la rama existe, 2 = la rama NO existe (respuesta válida del servidor), cualquier otro
# código (p. ej. 128) = error de red/servidor. Solo se acepta «no existe» si el servidor lo dice 3 veces seguidas, y aun así la carpeta
# vacía solo se admite si PERMITIR_DATA_NUEVA=1 (primera vez del proyecto). Si no se puede traer, la corrida FALLA (no escribe nada).
#
# Uso: bash .github/scripts/traer_data.sh   (usa GITHUB_TOKEN y GITHUB_REPOSITORY del entorno; deja ./datos y el commit base en ./datos)
set -u
# DATA_REMOTE solo se usa en las pruebas locales (tests/test_proteccion_data.sh)
REMOTE="${DATA_REMOTE:-https://x-access-token:${GITHUB_TOKEN:?falta GITHUB_TOKEN}@github.com/${GITHUB_REPOSITORY:?falta GITHUB_REPOSITORY}.git}"
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export GIT_HTTP_LOW_SPEED_LIMIT=1000 GIT_HTTP_LOW_SPEED_TIME=30      # un cuelgue de red se corta en 30 s en vez de esperar 2 min

no_existe=0
for intento in 1 2 3 4 5 6; do
  timeout 60 git ls-remote --exit-code --heads "$REMOTE" data >/dev/null 2>&1
  rc=$?
  if [ "$rc" -eq 0 ]; then
    rm -rf datos
    if bash "$HERE/reintentar.sh" 4 10 git clone -q --depth 1 --branch data "$REMOTE" datos; then
      echo "Rama data traída: $(git -C datos log -1 --format='%h %cd %s' --date=iso)"
      exit 0
    fi
    echo "::error::La rama data existe pero no se pudo clonar. No se continúa para no escribir sobre un histórico vacío."
    exit 1
  elif [ "$rc" -eq 2 ]; then
    no_existe=$((no_existe + 1))
    [ "$no_existe" -ge 3 ] && break
    sleep "${PAUSA_S:-10}"
  else
    echo "::warning::ls-remote falló (código $rc) en el intento $intento/6; se reintenta."
    no_existe=0
    sleep $((intento * ${PAUSA_S:-15}))
  fi
done

if [ "$no_existe" -ge 3 ] && [ "${PERMITIR_DATA_NUEVA:-0}" = "1" ]; then
  echo "::warning::La rama data no existe y PERMITIR_DATA_NUEVA=1: se empieza una nueva."
  rm -rf datos && mkdir datos && git -C datos init -q -b data && git -C datos remote add origin "$REMOTE"
  exit 0
fi
echo "::error::No se pudo confirmar la rama data (red/GitHub, o la rama no existe). Se cancela la corrida SIN escribir nada, para no borrar el histórico. Se reintenta en la próxima corrida."
exit 1
