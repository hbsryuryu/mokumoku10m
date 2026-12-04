"""${message}

Revision ID: ${up_revision}
Revises: ${down_revision | comma,n}
Create Date: ${create_date}
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
${imports if imports else ""}

revision: str = ${repr(up_revision)}
down_revision: Union[str, None] = ${repr(down_revision)}
branch_labels: Union[str, Sequence[str], None] = ${repr(branch_labels)}
depends_on: Union[str, Sequence[str], None] = ${repr(depends_on)}


def upgrade() -> None:
    """このリビジョンのスキーマ変更を適用する。生成後に対象テーブルとデータへの影響を具体化する。"""
    ${upgrades if upgrades else "pass"}


def downgrade() -> None:
    """このリビジョンの変更を戻す。生成後に削除対象とデータ損失の有無を具体化する。"""
    ${downgrades if downgrades else "pass"}
