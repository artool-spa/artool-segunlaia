#!/usr/bin/env bash
# Reglas de seguridad de Firestore (proyecto de BQ_PROJECT/GCP_PROJECT, base "(default)").
#
#   scripts/aplicar_reglas_firestore.sh            # solo MUESTRA la diferencia
#   scripts/aplicar_reglas_firestore.sh --aplicar  # despliega despliegue/firestore.rules
#
# Por omisión no escribe nada: lee el release vigente (API de Firebase Rules,
# con el token de gcloud) y lo compara con despliegue/firestore.rules. Con --aplicar
# muestra la misma diferencia y despliega con la CLI de firebase.
# Código de salida del modo lectura: 0 = vigente igual al archivo, 1 = difiere.
set -euo pipefail

# Sin proyecto por omisión: sin variable no se lee ni se despliega nada.
PROYECTO="${BQ_PROJECT:-${GCP_PROJECT:-}}"
[[ -n "$PROYECTO" ]] || { echo "falta BQ_PROJECT (o GCP_PROJECT): este script no tiene proyecto por omisión" >&2; exit 2; }
RAIZ="$(cd "$(dirname "$0")/.." && pwd)"
ARCHIVO="$RAIZ/despliegue/firestore.rules"
APLICAR=0
[[ "${1:-}" == "--aplicar" ]] && APLICAR=1

TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT
TOKEN_FILE="$TMP/tok"; (umask 077; gcloud auth application-default print-access-token > "$TOKEN_FILE")
api() { curl -sf -H "Authorization: Bearer $(cat "$TOKEN_FILE")" \
  -H "x-goog-user-project: $PROYECTO" "https://firebaserules.googleapis.com/v1/$1"; }

RULESET="$(api "projects/$PROYECTO/releases/cloud.firestore" \
  | python3 -c 'import json,sys; print(json.load(sys.stdin)["rulesetName"])')"
api "$RULESET" | python3 -c '
import json,sys
sys.stdout.write(json.load(sys.stdin)["source"]["files"][0]["content"])' > "$TMP/vigente.rules"

echo "Release vigente: $RULESET"
if diff -u --label vigente --label despliegue/firestore.rules "$TMP/vigente.rules" "$ARCHIVO"; then
  echo "Sin diferencias: lo vigente es igual a despliegue/firestore.rules."
  exit 0
fi
if [[ $APLICAR -eq 0 ]]; then
  echo "Hay diferencias. Nada se desplegó; use --aplicar para desplegar." >&2
  exit 1
fi
cd "$RAIZ"
firebase deploy --only firestore:rules --project "$PROYECTO"
