"""tenant isolation: restricted role, row-level security, append-only history

The table lists are frozen here on purpose: a migration must not change when the models do.
A new tenant table needs its own policy in its own migration; a test checks that none is missed.
"""
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

ROLE = "supportiq_app"
TENANT = """
ai_ticket_analyses api_tokens audit_logs automation_rules automation_runs business_holidays
business_hour_intervals business_hours csat_surveys customer_contacts customers incident_tickets
incident_updates incidents knowledge_article_versions knowledge_articles knowledge_chunks notifications
organization_memberships sla_policies tags team_memberships teams ticket_attachments ticket_categories
ticket_comments ticket_events ticket_links ticket_sla_clocks ticket_tags tickets
""".split()
APPEND_ONLY = ["ticket_events", "audit_logs", "incident_updates"]


def upgrade() -> None:
    op.execute(f"""DO $$ BEGIN
        IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = '{ROLE}') THEN CREATE ROLE {ROLE} NOLOGIN; END IF;
        EXECUTE format('GRANT {ROLE} TO %I', current_user);
    EXCEPTION WHEN insufficient_privilege THEN
        IF NOT pg_has_role(current_user, '{ROLE}', 'MEMBER') THEN RAISE; END IF;
    END $$""")
    op.execute(f"GRANT USAGE ON SCHEMA public TO {ROLE}")
    op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {', '.join(TENANT)} TO {ROLE}")
    op.execute(f"GRANT SELECT, UPDATE ON organizations TO {ROLE}")
    op.execute(f"GRANT SELECT ON users TO {ROLE}")
    # Password hashes are readable only by the sign-in path, which does not use this role.
    op.execute(f"REVOKE SELECT ON users FROM {ROLE}")
    op.execute(f"GRANT SELECT (id, full_name, email, avatar_url, is_active, is_platform_admin, email_verified_at, "
               f"last_login_at, created_at, updated_at) ON users TO {ROLE}")
    for t in APPEND_ONLY:
        op.execute(f"REVOKE UPDATE, DELETE ON {t} FROM {ROLE}")
    current = "nullif(current_setting('app.org', true), '')::uuid"
    for t in TENANT:
        op.execute(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY tenant ON {t} TO {ROLE} USING (organization_id = {current}) "
                   f"WITH CHECK (organization_id = {current})")
    op.execute("ALTER TABLE organizations ENABLE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY tenant ON organizations TO {ROLE} USING (id = {current}) WITH CHECK (id = {current})")
    op.execute("ALTER TABLE users ENABLE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY tenant ON users TO {ROLE} USING (id IN "
               f"(SELECT user_id FROM organization_memberships WHERE organization_id = {current}))")


def downgrade() -> None:
    for t in [*TENANT, "organizations", "users"]:
        op.execute(f"DROP POLICY tenant ON {t}")
        op.execute(f"ALTER TABLE {t} DISABLE ROW LEVEL SECURITY")
    op.execute(f"DROP OWNED BY {ROLE}")
