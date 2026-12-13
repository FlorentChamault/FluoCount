"""Erreurs et avertissements destinés à l'utilisatrice (messages en français clair)."""

from __future__ import annotations

from dataclasses import dataclass


class FluoCountError(Exception):
    """Erreur attendue, dont le message peut être affiché tel quel."""


@dataclass(frozen=True)
class Warn:
    """Avertissement : `code` stable pour le logiciel, `message` pour l'humain."""

    code: str
    message: str
