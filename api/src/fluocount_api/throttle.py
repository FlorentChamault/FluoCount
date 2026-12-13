"""Limite les essais de mot de passe et de code d'installation, par adresse IP.

En mémoire : l'API tourne dans un seul processus, et un redémarrage qui remet les compteurs à zéro ne
donne que quelques essais de plus. On ne bloque pas par compte, sinon n'importe qui pourrait en
interdire l'accès à son propriétaire.
"""

from __future__ import annotations

import time

from fastapi import HTTPException, Request

MAX_FAILURES = 10
WINDOW_S = 15 * 60
_failures: dict[str, list[float]] = {}


def _recent(ip: str) -> list[float]:
    limit = time.monotonic() - WINDOW_S
    return [t for t in _failures.get(ip, []) if t > limit]


def check(request: Request) -> str:
    """Retourne l'adresse du visiteur, ou refuse s'il a trop essayé."""
    ip = request.client.host if request.client else "inconnue"
    if len(_recent(ip)) >= MAX_FAILURES:
        raise HTTPException(429, "Trop d'essais. Attendez un quart d'heure, puis réessayez.")
    return ip


def record_failure(ip: str) -> None:
    limit = time.monotonic() - WINDOW_S
    for key in [k for k, times in _failures.items() if times[-1] <= limit]:
        del _failures[key]
    _failures[ip] = [*_recent(ip), time.monotonic()]


def reset(ip: str) -> None:
    _failures.pop(ip, None)
