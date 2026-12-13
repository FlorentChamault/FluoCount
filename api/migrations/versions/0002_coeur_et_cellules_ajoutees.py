"""Intensité au cœur des cellules, et cellules ajoutées à la main"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("cells", sa.Column("added", sa.Boolean(), server_default=sa.false(), nullable=False))
    op.add_column("cells", sa.Column("core_fluo", sa.Double(), nullable=True))
    op.execute("UPDATE cells SET core_fluo = mean_fluo")
    op.alter_column("cells", "core_fluo", nullable=False)
    # La mesure a changé : les paires sont à analyser de nouveau. Les corrections seront reportées.
    op.execute("UPDATE pairs SET status = 'new', analyzed_params = NULL WHERE status = 'done'")


def downgrade() -> None:
    op.drop_column("cells", "core_fluo")
    op.drop_column("cells", "added")
