"""Store read cursors per chat participant."""

import sqlalchemy as sa
from alembic import op

revision = "7a1c9e4b2f10"
down_revision = "c4f1a8d27e93"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("chat_participants", sa.Column("last_read_message_id", sa.BigInteger()))
    op.add_column("chat_participants", sa.Column("last_read_at", sa.DateTime(timezone=True)))
    # Старую историю считаем прочитанной. В пустых чатах оба поля остаются NULL.
    op.execute(
        """
        UPDATE chat_participants AS cp
        SET last_read_message_id = m.max_id, last_read_at = now()
        FROM (SELECT chat_id, MAX(id) AS max_id FROM messages GROUP BY chat_id) AS m
        WHERE cp.chat_id = m.chat_id
        """
    )
    op.drop_column("messages", "is_read")


def downgrade() -> None:
    op.add_column(
        "messages",
        sa.Column("is_read", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.drop_column("chat_participants", "last_read_at")
    op.drop_column("chat_participants", "last_read_message_id")
