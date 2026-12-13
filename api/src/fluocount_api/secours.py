"""Accès perdu à tous les comptes administrateurs.

docker compose exec api python -m fluocount_api.secours adresse@exemple.fr
"""

import sys

from sqlalchemy import select

from .db import session_factory
from .models import User
from .security import create_link, normalise


def main() -> int:
    with session_factory()() as db:
        email = normalise(sys.argv[1]) if len(sys.argv) == 2 else ""
        user = db.scalar(select(User).where(User.email == email))
        if user is None:
            print("Indiquez l'adresse d'un compte existant :", file=sys.stderr)
            for known in db.scalars(select(User).order_by(User.created_at)):
                print(f"  {known.email}{' (administrateur)' if known.is_admin else ''}", file=sys.stderr)
            return 1
        user.active = True
        token, expires = create_link(db, user)
        db.commit()
    print("Ouvrez cette page de votre site pour choisir un nouveau mot de passe :")
    print(f"  /compte/lien#{token}")
    print(f"Le lien sert une seule fois, jusqu'au {expires:%d/%m/%Y}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
