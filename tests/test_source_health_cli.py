"""Tests for the manual source-health CLI without live HTTP requests."""

from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timezone
from io import StringIO
import unittest
from unittest.mock import patch

from sqlalchemy import select, create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.collectors.website import WebsiteHealthProbe
from app.db.base import Base
from app.models import Company, IntelligenceRecord, IntelligenceSource, SourceHealthAudit
from app.services.source_health_audit import audit_company_sources as run_audit
from scripts import audit_source_health as cli


class SourceHealthCliTests(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(self.engine)
        self.factory = sessionmaker(bind=self.engine, expire_on_commit=False)
        with self.factory() as session:
            company = Company(name="CLI Audit Company")
            session.add(company)
            session.flush()
            session.add(IntelligenceSource(
                company_id=company.id,
                name="Approved source",
                url="https://cli-source.example/",
                category="market",
                status="approved",
                is_active=True,
            ))
            session.commit()
            self.company_id = company.id

    def tearDown(self) -> None:
        self.engine.dispose()

    def test_cli_audits_one_company_commits_and_displays_readable_summary(self) -> None:
        session = self.factory()
        commit = patch.object(session, "commit", wraps=session.commit)
        close = patch.object(session, "close", wraps=session.close)
        commit_mock = commit.start()
        close_mock = close.start()
        stdout, stderr = StringIO(), StringIO()
        with (
            patch.object(cli, "initialize_database"),
            patch.object(cli, "SessionLocal", return_value=session),
            patch(
                "app.services.source_health_audit.probe_website_health",
                return_value=WebsiteHealthProbe("available", 200, "allowed"),
            ),
            redirect_stdout(stdout),
            redirect_stderr(stderr),
        ):
            exit_code = cli.main([str(self.company_id)])

        self.assertEqual(exit_code, 0)
        commit_mock.assert_called_once()
        close_mock.assert_called_once()
        self.assertIn("Sources checked: 1 | available: 1 | failed: 0", stdout.getvalue())
        self.assertIn("Approved source | available | HTTP 200", stdout.getvalue())
        self.assertIn("robots: allowed", stdout.getvalue())
        self.assertEqual(stderr.getvalue(), "")
        with self.factory() as verify_session:
            audits = verify_session.scalars(select(SourceHealthAudit)).all()
            self.assertEqual(len(audits), 1)
            self.assertEqual(audits[0].company_id, self.company_id)
            self.assertEqual(
                verify_session.scalars(select(IntelligenceRecord)).all(), []
            )
        commit.stop()
        close.stop()

    def test_unexpected_error_rolls_back_and_closes_session(self) -> None:
        session = self.factory()
        rollback = patch.object(session, "rollback", wraps=session.rollback)
        close = patch.object(session, "close", wraps=session.close)
        rollback_mock = rollback.start()
        close_mock = close.start()

        def add_then_fail(db_session, company_id):
            source_id = db_session.scalar(select(IntelligenceSource.id))
            db_session.add(SourceHealthAudit(
                company_id=company_id,
                source_id=source_id,
                audited_at=datetime.now(timezone.utc),
                availability_status="available",
                http_status_code=200,
                robots_access_status="allowed",
                error_details=None,
                consecutive_failure_count=0,
                last_successful_check_at=datetime.now(timezone.utc),
            ))
            db_session.flush()
            raise RuntimeError("simulated failure")

        stderr = StringIO()
        with (
            patch.object(cli, "initialize_database"),
            patch.object(cli, "SessionLocal", return_value=session),
            patch.object(cli, "audit_company_sources", side_effect=add_then_fail),
            redirect_stderr(stderr),
        ):
            exit_code = cli.main([str(self.company_id)])

        self.assertEqual(exit_code, 1)
        rollback_mock.assert_called_once()
        close_mock.assert_called_once()
        self.assertIn("transaction was rolled back", stderr.getvalue())
        with self.factory() as verify_session:
            self.assertEqual(
                verify_session.scalars(select(SourceHealthAudit)).all(), []
            )
        rollback.stop()
        close.stop()

    def test_company_id_is_required_and_must_be_positive(self) -> None:
        stderr = StringIO()
        with patch.object(cli, "SessionLocal") as session_factory:
            with redirect_stderr(stderr):
                with self.assertRaises(SystemExit):
                    cli.main([])
                with self.assertRaises(SystemExit):
                    cli.main(["0"])
        session_factory.assert_not_called()


if __name__ == "__main__":
    unittest.main()
