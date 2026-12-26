"""Rename the external auth identity column for Firebase.

Revision ID: 0013
Revises: 0012
"""
from __future__ import annotations
from typing import Sequence, Union
from alembic import op

revision: str = "0013"
down_revision: Union[str, None] = "0012"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.alter_column("users", "clerk_user_id", new_column_name="firebase_uid")
    op.drop_constraint("uq_users_clerk_user_id", "users", type_="unique")
    op.create_unique_constraint("uq_users_firebase_uid", "users", ["firebase_uid"])


def downgrade() -> None:
    op.drop_constraint("uq_users_firebase_uid", "users", type_="unique")
    op.alter_column("users", "firebase_uid", new_column_name="clerk_user_id")
    op.create_unique_constraint("uq_users_clerk_user_id", "users", ["clerk_user_id"])
