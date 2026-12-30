"""levenshtein, for finding mistyped references"""

from alembic import op

revision = "s002"
down_revision = "s001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION fuzzystrmatch")


def downgrade() -> None:
    op.execute("DROP EXTENSION fuzzystrmatch")
