import logging
import os
import sys
import traceback

from dotenv import load_dotenv

from app.scraper import fetch_opportunities, record_sam_fetch, save_opportunities
from app.alertas import dispatch_alerts, send_email
from app.relatorio import generate_weekly_report
from app.utils import new_york_today

load_dotenv(override=False)

logger = logging.getLogger("tendersentinel.main")


def fetch_and_alert():
    logger.info("1. Fetching opportunities from SAM.gov...")
    opportunities = fetch_opportunities()
    record_sam_fetch()
    saved = save_opportunities(opportunities)
    logger.info(f"{saved} new opportunities saved to database")

    logger.info("2. Dispatching alerts to active clients...")
    dispatch_alerts()


def weekly_report():
    if new_york_today().weekday() != 0:
        return
    logger.info("3. Sending weekly report...")
    generate_weekly_report()


def run_step(step, failure_subject):
    """Runs one step; on failure logs it, emails ADMIN_EMAIL and returns False."""
    try:
        step()
        return True
    except Exception:
        msg = f"TenderSentinel job error:\n\n{traceback.format_exc()}"
        logger.error(msg)

        admin_email = os.getenv("ADMIN_EMAIL")
        if admin_email:
            try:
                send_email(admin_email, failure_subject, f"<pre>{msg}</pre>")
            except Exception:
                pass
        return False


def main():
    """Runs every step even if an earlier one failed. Returns the exit code."""
    logger.info("=== TenderSentinel — single execution (production) ===")

    daily_ok = run_step(fetch_and_alert, "TenderSentinel — Daily job failure")
    report_ok = run_step(weekly_report, "TenderSentinel — Weekly report failure")

    if not (daily_ok and report_ok):
        return 1
    logger.info("Execution completed successfully")
    return 0


if __name__ == "__main__":
    sys.exit(main())
