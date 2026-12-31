"""levenshtein, for finding mistyped references"""

import sqlalchemy as sa
from alembic import op

revision = "s002"
down_revision = "s001"
branch_labels = None
depends_on = None


# The small Postgres that the public demo brings along has no extensions.
IN_PLAIN_SQL = """
CREATE FUNCTION levenshtein(a text, b text) RETURNS integer
LANGUAGE plpgsql IMMUTABLE STRICT AS $$
DECLARE
    before integer[] := ARRAY(SELECT generate_series(0, length(b)));
    this integer[];
BEGIN
    FOR i IN 1..length(a) LOOP
        this := ARRAY[i];
        FOR j IN 1..length(b) LOOP
            this := this || LEAST(
                before[j + 1] + 1,
                this[j] + 1,
                before[j] + (substr(a, i, 1) <> substr(b, j, 1))::integer
            );
        END LOOP;
        before := this;
    END LOOP;
    RETURN before[length(b) + 1];
END $$
"""


def upgrade() -> None:
    known = sa.text(
        "SELECT 1 FROM pg_available_extensions WHERE name = 'fuzzystrmatch'"
    )
    if op.get_bind().scalar(known):
        op.execute("CREATE EXTENSION fuzzystrmatch")
    else:
        op.execute(IN_PLAIN_SQL)


def downgrade() -> None:
    op.execute("DROP EXTENSION IF EXISTS fuzzystrmatch")
    op.execute("DROP FUNCTION IF EXISTS levenshtein(text, text)")
