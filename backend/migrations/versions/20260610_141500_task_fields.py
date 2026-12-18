"""task fields

Revision ID: 20260610_141500
Revises: 20260610_140000
Create Date: 2026-06-10 14:15:00.000000
"""
from alembic import op
import sqlalchemy as sa

revision = "20260610_141500"
down_revision = "20260610_140000"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("tasks", sa.Column("description", sa.Text(), nullable=True))
    op.add_column("tasks", sa.Column("start_date", sa.Date(), nullable=True))
    op.add_column("tasks", sa.Column("end_date", sa.Date(), nullable=True))
    op.add_column("tasks", sa.Column("requester_user_id", sa.String(), nullable=True))
    op.add_column("tasks", sa.Column("assignee_user_id", sa.String(), nullable=True))
    op.add_column("tasks", sa.Column("assignee_agent_id", sa.String(), nullable=True))

    op.execute("UPDATE tasks SET description = '' WHERE description IS NULL")
    op.execute("UPDATE tasks SET start_date = DATE(created_at) WHERE start_date IS NULL")
    op.execute("UPDATE tasks SET end_date = DATE(created_at) WHERE end_date IS NULL")

    op.alter_column("tasks", "description", existing_type=sa.Text(), nullable=False)
    op.alter_column("tasks", "start_date", existing_type=sa.Date(), nullable=False)
    op.alter_column("tasks", "end_date", existing_type=sa.Date(), nullable=False)
    op.create_foreign_key("fk_tasks_requester_user_id_users", "tasks", "users", ["requester_user_id"], ["id"], ondelete="SET NULL")
    op.create_foreign_key("fk_tasks_assignee_user_id_users", "tasks", "users", ["assignee_user_id"], ["id"], ondelete="SET NULL")
    op.create_foreign_key("fk_tasks_assignee_agent_id_agents", "tasks", "agents", ["assignee_agent_id"], ["id"], ondelete="SET NULL")


def downgrade() -> None:
    op.drop_constraint("fk_tasks_assignee_agent_id_agents", "tasks", type_="foreignkey")
    op.drop_constraint("fk_tasks_assignee_user_id_users", "tasks", type_="foreignkey")
    op.drop_constraint("fk_tasks_requester_user_id_users", "tasks", type_="foreignkey")
    op.drop_column("tasks", "assignee_agent_id")
    op.drop_column("tasks", "assignee_user_id")
    op.drop_column("tasks", "requester_user_id")
    op.drop_column("tasks", "end_date")
    op.drop_column("tasks", "start_date")
    op.drop_column("tasks", "description")
