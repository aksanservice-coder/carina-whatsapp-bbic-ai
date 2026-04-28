"""initial mvp schema

Revision ID: 0001_initial_mvp
Revises:
Create Date: 2026-04-28
"""

from alembic import op
import sqlalchemy as sa


revision = "0001_initial_mvp"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "cases",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("case_code", sa.String(length=64), nullable=False),
        sa.Column("display_name", sa.String(length=255), nullable=False),
        sa.Column("sharepoint_site_id", sa.String(length=255), nullable=True),
        sa.Column("sharepoint_drive_id", sa.String(length=255), nullable=True),
        sa.Column("sharepoint_folder_path", sa.String(length=1024), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_cases_case_code", "cases", ["case_code"], unique=True)

    op.create_table(
        "phone_numbers",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("e164_number", sa.String(length=32), nullable=False),
        sa.Column("label", sa.String(length=255), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_phone_numbers_e164_number", "phone_numbers", ["e164_number"], unique=True)

    op.create_table(
        "case_phone_links",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("case_id", sa.Integer(), sa.ForeignKey("cases.id"), nullable=False),
        sa.Column("phone_number_id", sa.Integer(), sa.ForeignKey("phone_numbers.id"), nullable=False),
        sa.Column("is_primary", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("case_id", "phone_number_id", name="uq_case_phone"),
    )
    op.create_index("ix_case_phone_links_case_id", "case_phone_links", ["case_id"], unique=False)
    op.create_index("ix_case_phone_links_phone_number_id", "case_phone_links", ["phone_number_id"], unique=False)

    op.create_table(
        "incoming_messages",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("whatsapp_message_id", sa.String(length=255), nullable=False),
        sa.Column("phone_number_id", sa.Integer(), sa.ForeignKey("phone_numbers.id"), nullable=True),
        sa.Column("case_id", sa.Integer(), sa.ForeignKey("cases.id"), nullable=True),
        sa.Column("from_number", sa.String(length=32), nullable=False),
        sa.Column("received_at", sa.DateTime(), nullable=False),
        sa.Column("media_id", sa.String(length=255), nullable=True),
        sa.Column("media_mime_type", sa.String(length=128), nullable=True),
        sa.Column("media_duration_sec", sa.Integer(), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_incoming_messages_whatsapp_message_id", "incoming_messages", ["whatsapp_message_id"], unique=True)
    op.create_index("ix_incoming_messages_status", "incoming_messages", ["status"], unique=False)
    op.create_index("ix_incoming_messages_phone_number_id", "incoming_messages", ["phone_number_id"], unique=False)
    op.create_index("ix_incoming_messages_case_id", "incoming_messages", ["case_id"], unique=False)
    op.create_index("ix_incoming_messages_from_number", "incoming_messages", ["from_number"], unique=False)

    op.create_table(
        "audio_assets",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("incoming_message_id", sa.Integer(), sa.ForeignKey("incoming_messages.id"), nullable=False),
        sa.Column("local_encrypted_path", sa.String(length=1024), nullable=False),
        sa.Column("sha256", sa.String(length=128), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("retention_delete_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_audio_assets_incoming_message_id", "audio_assets", ["incoming_message_id"], unique=False)

    op.create_table(
        "transcriptions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("incoming_message_id", sa.Integer(), sa.ForeignKey("incoming_messages.id"), nullable=False),
        sa.Column("model_name", sa.String(length=128), nullable=False),
        sa.Column("language", sa.String(length=16), nullable=False),
        sa.Column("raw_text", sa.Text(), nullable=False),
        sa.Column("clean_text", sa.Text(), nullable=True),
        sa.Column("confidence_avg", sa.String(length=32), nullable=True),
        sa.Column("completed_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_transcriptions_incoming_message_id", "transcriptions", ["incoming_message_id"], unique=False)

    op.create_table(
        "bbic_summaries",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("incoming_message_id", sa.Integer(), sa.ForeignKey("incoming_messages.id"), nullable=False),
        sa.Column("summary_text", sa.Text(), nullable=False),
        sa.Column("prompt_version", sa.String(length=32), nullable=False),
        sa.Column("model_name", sa.String(length=128), nullable=False),
        sa.Column("completed_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_bbic_summaries_incoming_message_id", "bbic_summaries", ["incoming_message_id"], unique=False)

    op.create_table(
        "documents",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("incoming_message_id", sa.Integer(), sa.ForeignKey("incoming_messages.id"), nullable=False),
        sa.Column("file_name", sa.String(length=255), nullable=False),
        sa.Column("local_docx_path", sa.String(length=1024), nullable=False),
        sa.Column("graph_item_id", sa.String(length=255), nullable=True),
        sa.Column("graph_web_url", sa.String(length=1024), nullable=True),
        sa.Column("uploaded_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_documents_incoming_message_id", "documents", ["incoming_message_id"], unique=False)

    op.create_table(
        "job_runs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("incoming_message_id", sa.Integer(), sa.ForeignKey("incoming_messages.id"), nullable=False),
        sa.Column("step", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("error_code", sa.String(length=64), nullable=True),
        sa.Column("error_message_redacted", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_job_runs_incoming_message_id", "job_runs", ["incoming_message_id"], unique=False)
    op.create_index("ix_job_runs_step", "job_runs", ["step"], unique=False)
    op.create_index("ix_job_runs_status", "job_runs", ["status"], unique=False)

    op.create_table(
        "audit_events",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("event_type", sa.String(length=64), nullable=False),
        sa.Column("entity_type", sa.String(length=64), nullable=False),
        sa.Column("entity_id", sa.String(length=128), nullable=False),
        sa.Column("actor", sa.String(length=64), nullable=False),
        sa.Column("payload_redacted", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_audit_events_event_type", "audit_events", ["event_type"], unique=False)
    op.create_index("ix_audit_events_entity_type", "audit_events", ["entity_type"], unique=False)
    op.create_index("ix_audit_events_entity_id", "audit_events", ["entity_id"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_audit_events_entity_id", table_name="audit_events")
    op.drop_index("ix_audit_events_entity_type", table_name="audit_events")
    op.drop_index("ix_audit_events_event_type", table_name="audit_events")
    op.drop_table("audit_events")
    op.drop_index("ix_job_runs_status", table_name="job_runs")
    op.drop_index("ix_job_runs_step", table_name="job_runs")
    op.drop_index("ix_job_runs_incoming_message_id", table_name="job_runs")
    op.drop_table("job_runs")
    op.drop_index("ix_documents_incoming_message_id", table_name="documents")
    op.drop_table("documents")
    op.drop_index("ix_bbic_summaries_incoming_message_id", table_name="bbic_summaries")
    op.drop_table("bbic_summaries")
    op.drop_index("ix_transcriptions_incoming_message_id", table_name="transcriptions")
    op.drop_table("transcriptions")
    op.drop_index("ix_audio_assets_incoming_message_id", table_name="audio_assets")
    op.drop_table("audio_assets")
    op.drop_index("ix_incoming_messages_from_number", table_name="incoming_messages")
    op.drop_index("ix_incoming_messages_case_id", table_name="incoming_messages")
    op.drop_index("ix_incoming_messages_phone_number_id", table_name="incoming_messages")
    op.drop_index("ix_incoming_messages_status", table_name="incoming_messages")
    op.drop_index("ix_incoming_messages_whatsapp_message_id", table_name="incoming_messages")
    op.drop_table("incoming_messages")
    op.drop_index("ix_case_phone_links_phone_number_id", table_name="case_phone_links")
    op.drop_index("ix_case_phone_links_case_id", table_name="case_phone_links")
    op.drop_table("case_phone_links")
    op.drop_index("ix_phone_numbers_e164_number", table_name="phone_numbers")
    op.drop_table("phone_numbers")
    op.drop_index("ix_cases_case_code", table_name="cases")
    op.drop_table("cases")
