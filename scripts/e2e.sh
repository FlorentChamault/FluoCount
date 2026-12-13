#!/bin/sh
# Teste une installation neuve dans un vrai navigateur, sur une pile jetable : la vôtre n'est pas touchée.
set -eu
cd "$(dirname "$0")/.."

port=${E2E_PORT:-8096}
export BASE_URL="http://127.0.0.1:$port" LISTEN="127.0.0.1:$port" COOKIE_SECURE=false
export POSTGRES_PASSWORD=e2e ADMIN_EMAIL= ADMIN_PASSWORD=
# Docker refuse une limite supérieure au nombre de cœurs : les petits runners GitLab n'en ont que 2.
coeurs=$(nproc)
export WORKER_CPUS=$((coeurs < 4 ? coeurs : 4))
pile() { docker compose --project-name fluocount-e2e --env-file /dev/null -f docker-compose.yml "$@"; }
nettoie() { pile down --volumes --remove-orphans >/dev/null 2>&1; }
trap nettoie EXIT

nettoie # le reste d'un essai interrompu fausserait le premier lancement
pile up --detach --build --wait --quiet-pull
SETUP_CODE=$(pile logs api | sed -n "s/.*Code d'installation : //p" | tail -n 1)
export SETUP_CODE
(cd web && npx playwright test "$@")
