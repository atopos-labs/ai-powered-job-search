#!/usr/bin/env python3
"""Email Dispatch Module for Global Remote Reports.

Sends the verified high-paying remote job report to candidate@example.com
via connected Gmail account (SMTP / TLS) or exports an EML/HTML preview.
"""

from __future__ import annotations

from workspace_runtime import runtime_pipeline

import typer
try:
    from .cli_support import run_cli, cli_error, Seniority
except ImportError:
    from cli_support import run_cli, cli_error, Seniority

import datetime as dt
import email.message
import os
import smtplib
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent.parent
REPORTS_DIR = runtime_pipeline() / "reports" / "remote"


def send_report_email(
    text_content: str,
    recipient: str = "candidate@example.com",
    subject: str = "Weekly Global Remote Job Search — High-Paying Roles",
    smtp_user: str | None = None,
    smtp_password: str | None = None,
    smtp_host: str = "smtp.gmail.com",
    smtp_port: int = 587,
    save_preview: bool = True,
) -> bool:
    """Send report email to recipient or save preview if credentials missing."""
    today = dt.date.today().isoformat()
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)

    # Check environment variables or parameters
    user = smtp_user or os.environ.get("GMAIL_USER") or os.environ.get("SMTP_USER") or recipient
    password = smtp_password or os.environ.get("GMAIL_APP_PASSWORD") or os.environ.get("SMTP_PASSWORD")

    # Build MIME message
    msg = email.message.EmailMessage()
    msg["Subject"] = subject
    msg["From"] = f"Job Search Mission Control <{user}>"
    msg["To"] = recipient
    msg["Date"] = email.utils.formatdate(localtime=True)
    msg.set_content(text_content)

    # Save preview files (Markdown/EML only — no standalone HTML report)
    if save_preview:
        eml_path = REPORTS_DIR / f"{today}_jobs.eml"
        with eml_path.open("wb") as f:
            f.write(msg.as_bytes())
        print(f"[EMAIL] Saved local EML file: {eml_path}")

    # If no password configured, explain how to enable
    if not password:
        print("\n" + "="*80)
        print("ℹ️ [EMAIL DISPATCH NOTICE]")
        print(f"To enable direct automated delivery to {recipient}:")
        print("1. Generate a Gmail App Password at: https://myaccount.google.com/apppasswords")
        print("2. Set environment variable: $env:GMAIL_APP_PASSWORD = 'your-16-char-app-password'")
        print(f"3. Or pass --smtp-password to this script.")
        print(f"Local preview generated successfully at: {REPORTS_DIR / f'{today}_jobs.eml'}")
        print("="*80 + "\n")
        return False

    # Attempt SMTP dispatch
    try:
        print(f"[EMAIL] Connecting to {smtp_host}:{smtp_port} for {user}...")
        with smtplib.SMTP(smtp_host, smtp_port, timeout=20) as server:
            server.starttls()
            server.login(user, password)
            server.send_message(msg)
        print(f"✅ [EMAIL] Successfully sent report to {recipient}!")
        return True
    except Exception as e:
        print(f"❌ [EMAIL ERROR] Failed to send email: {e}")
        return False


def _command(
    recipient: str = typer.Option('candidate@example.com', '--recipient', help='Recipient email', show_default=False),
    password: str | None = typer.Option(None, '--password', help='Gmail App Password', show_default=False),
):

    sample_text = "Test Report\nTesting email delivery."
    send_report_email(sample_text, recipient=recipient, smtp_password=password)


def main():
    return run_cli(_command, 'Send global remote report email.')


if __name__ == "__main__":
    main()
