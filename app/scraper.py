import logging
import os
import time
from datetime import date, timedelta
from urllib.parse import quote_plus

import requests
from dotenv import load_dotenv

from app.config import NON_COMPETITIVE_NOTICE_TYPES, SAM_MIN_FETCH_INTERVAL_HOURS
from app.database import get_connection, release_connection

load_dotenv()

logger = logging.getLogger("tendersentinel.scraper")

SAM_API_URL = "https://api.sam.gov/opportunities/v2/search"


PAGE_SIZE = 1000
# Safety valve so a bad date range can't spin through the whole API and burn
# the daily key quota. At PAGE_SIZE this covers 50k notices in one run.
MAX_PAGES = 50


def _hide_key(text, api_key):
    """Removes the API key from text that ends up in logs and admin emails."""
    for form in (api_key, quote_plus(api_key)):
        text = text.replace(form, "***")
    return text


def _fetch_page(params):
    """Fetch a single page, retrying timeouts. Returns the parsed JSON body.

    The key travels in the URL, and `requests` puts the URL in its error
    messages. Errors are re-raised with the key hidden, and with `from None`
    because a traceback would otherwise print the original error too.
    """
    api_key = params["api_key"]
    for attempt in range(3):
        try:
            response = requests.get(SAM_API_URL, params=params, timeout=30)

            if response.status_code == 200:
                return response.json()

            # Raise instead of returning [] — an empty list looks
            # identical to "no new opportunities today" to every caller,
            # so an expired key / exhausted quota / API change would
            # silently save 0 results forever instead of surfacing as
            # the failure it is (see fetch_and_alert's admin email,
            # which only fires on a raised exception).
            raise RuntimeError(
                f"SAM.gov returned status {response.status_code}: "
                f"{_hide_key(response.text, api_key)[:500]}"
            )

        except requests.exceptions.Timeout:
            logger.warning(f"SAM.gov timeout (attempt {attempt + 1}/3)")
            if attempt < 2:
                time.sleep(3)
            else:
                raise RuntimeError("SAM.gov did not respond after 3 attempts") from None

        except requests.exceptions.RequestException as e:
            raise RuntimeError(
                f"SAM.gov request failed ({type(e).__name__}): {_hide_key(str(e), api_key)}"
            ) from None

    return {}


def fetch_opportunities(date_from=None, date_to=None):
    """
    Fetch opportunities from SAM.gov public API, following pagination.

    SAM.gov caps a response at PAGE_SIZE records and reports the full match
    count in `totalRecords`. Busy days exceed that cap, so this walks `offset`
    until every page has been read — otherwise everything past the first page
    is silently dropped and the database holds a truncated sample.
    """
    if not date_from:
        date_from = (date.today() - timedelta(days=1)).strftime("%m/%d/%Y")
    if not date_to:
        date_to = date.today().strftime("%m/%d/%Y")

    api_key = os.getenv("SAM_API_KEY")
    if not api_key:
        # Raise, don't return []: that looks like "no new opportunities today"
        # and the daily job would report success without ever searching.
        raise RuntimeError("SAM_API_KEY not set")

    results = []
    total_records = None

    for page in range(MAX_PAGES):
        offset = page * PAGE_SIZE
        data = _fetch_page({
            "api_key": api_key,
            "postedFrom": date_from,
            "postedTo": date_to,
            "limit": PAGE_SIZE,
            "offset": offset,
        })

        page_results = data.get("opportunitiesData") or []
        results.extend(page_results)

        if total_records is None:
            total_records = data.get("totalRecords")
            if total_records is not None:
                logger.info(f"SAM.gov reports {total_records} matching opportunities")

        # Stop on a short page (the last one) or once we've read everything.
        if len(page_results) < PAGE_SIZE:
            break
        if total_records is not None and len(results) >= total_records:
            break

        # Be gentle with the API between pages.
        time.sleep(1)
    else:
        logger.warning(
            f"Stopped paginating at MAX_PAGES ({MAX_PAGES}); "
            f"{len(results)} fetched, API reported {total_records}"
        )

    logger.info(f"Fetched {len(results)} opportunities from SAM.gov")
    return results


def _update_fetch_state(sql, params=()):
    """Run one statement on sam_fetch_state in its own transaction. Returns the row, if any."""
    conn = get_connection()
    try:
        with conn, conn.cursor() as cur:
            cur.execute(sql, params)
            return cur.fetchone() if cur.description else None
    finally:
        release_connection(conn)


def claim_sam_fetch():
    """
    Ask to fetch from SAM.gov now. Returns a claim (truthy) if the last fetch
    by anyone is old enough, or None if this caller must not fetch.

    A single statement, so two web workers can't both get a claim. If the
    fetch then fails, pass the claim to release_sam_fetch().
    """
    try:
        row = _update_fetch_state("""
            INSERT INTO sam_fetch_state AS s (id, last_fetch_at) VALUES (1, NOW())
            ON CONFLICT (id) DO UPDATE
                SET previous_fetch_at = s.last_fetch_at, last_fetch_at = NOW()
                WHERE s.last_fetch_at IS NULL
                   OR s.last_fetch_at <= NOW() - make_interval(hours => %s)
            RETURNING last_fetch_at
        """, (SAM_MIN_FETCH_INTERVAL_HOURS,))
    except Exception as e:
        logger.error(f"Could not check the last SAM.gov fetch time, not fetching: {e}")
        return None
    return row[0] if row else None


def release_sam_fetch(claim):
    """Undo a claim whose fetch failed, unless a newer fetch was recorded since."""
    try:
        _update_fetch_state(
            "UPDATE sam_fetch_state SET last_fetch_at = previous_fetch_at WHERE last_fetch_at = %s",
            (claim,),
        )
    except Exception as e:
        logger.error(f"Could not release the SAM.gov fetch claim: {e}")


def record_sam_fetch():
    """
    Record that SAM.gov was fetched just now, whatever the previous time. For
    the daily job. Errors are only logged, so they can't stop the alerts.
    """
    try:
        _update_fetch_state("""
            INSERT INTO sam_fetch_state (id, last_fetch_at) VALUES (1, NOW())
            ON CONFLICT (id) DO UPDATE SET last_fetch_at = NOW()
        """)
    except Exception as e:
        logger.error(f"Could not record the SAM.gov fetch time: {e}")


def save_opportunities(opportunities):
    """
    Save opportunities to the database. Returns count of new records.

    SAM.gov gives an amendment to an existing solicitation a brand new
    `noticeId`, so keying only on that (the old behavior) turned every
    amendment into a duplicate row. When `solicitationNumber` is present, this
    updates the matching existing row in place instead — the opportunity's
    row `id` stays stable, so alerts already sent, scores, and go/consider/skip
    decisions stay attached to it across amendments. Notices without a
    solicitation number (some early postings lack one) fall back to the
    original sam_id-keyed insert.
    """
    if not opportunities:
        logger.info("No opportunities to save")
        return 0

    conn = get_connection()
    cur = conn.cursor()
    saved = 0
    new_ids = []  # rows that just became relevant to score/alert on

    for item in opportunities:
        try:
            pop = item.get("placeOfPerformance") or {}
            state = (pop.get("state") or {}).get("code")

            deadline_raw = item.get("responseDeadLine")
            deadline = deadline_raw[:10] if deadline_raw else None

            posted_raw = item.get("postedDate")
            posted = posted_raw[:10] if posted_raw else None

            notice_type = item.get("type") or None
            solicitation_number = item.get("solicitationNumber") or None

            fields = (
                item.get("noticeId"),
                item.get("fullParentPathName"),
                item.get("title"),
                posted,
                item.get("uiLink"),
                state,
                item.get("naicsCode"),
                item.get("typeOfSetAside") or None,
                deadline,
                notice_type,
                solicitation_number,
            )

            existing_id, previous_notice_type = None, None
            if solicitation_number:
                cur.execute(
                    "SELECT id, notice_type FROM licitacoes WHERE solicitation_number = %s",
                    (solicitation_number,),
                )
                row = cur.fetchone()
                if row:
                    existing_id, previous_notice_type = row

            if existing_id:
                cur.execute("""
                    UPDATE licitacoes SET
                        sam_id = %s, orgao = %s, objeto = %s, data_publicacao = %s,
                        link = %s, uf = %s, naics_code = %s, set_aside = %s,
                        deadline = %s, notice_type = %s
                    WHERE id = %s
                """, fields[:9] + (fields[9], existing_id))

                # An amendment that turns a forecast/sources-sought notice into
                # an actual open solicitation should now be scored and alerted
                # on — it wasn't eligible before. A previously-NULL notice_type
                # was already being treated as open (see NON_COMPETITIVE_NOTICE_TYPES'
                # default-include policy), so that transition doesn't count as
                # "newly opened", and a plain re-posting of the same type
                # shouldn't re-trigger either.
                was_non_competitive = previous_notice_type in NON_COMPETITIVE_NOTICE_TYPES
                is_now_competitive = notice_type not in NON_COMPETITIVE_NOTICE_TYPES
                if was_non_competitive and is_now_competitive:
                    new_ids.append(existing_id)
                continue

            cur.execute("""
                INSERT INTO licitacoes
                    (sam_id, orgao, objeto, data_publicacao, link, uf, naics_code,
                     set_aside, deadline, notice_type, solicitation_number)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (sam_id) DO NOTHING
                RETURNING id
            """, fields)
            row = cur.fetchone()
            if row:
                saved += 1
                # Score/estimate only what's actually biddable — no point
                # running the pipeline on an award notice or a sole-source
                # justification.
                if notice_type not in NON_COMPETITIVE_NOTICE_TYPES:
                    new_ids.append(row[0])
        except Exception as e:
            logger.error(f"Error saving opportunity: {e}")
            conn.rollback()
            continue

    conn.commit()
    cur.close()
    release_connection(conn)
    logger.info(f"{saved} new opportunities saved")

    # Trigger scoring & value estimation for new opportunities
    if new_ids:
        try:
            from app.services.scoring_pipeline import (
                score_opportunity_for_all_users,
                estimate_opportunity_value,
            )
            for opp_id in new_ids:
                estimate_opportunity_value(opp_id)
                score_opportunity_for_all_users(opp_id)
        except Exception as e:
            logger.warning(f"Scoring pipeline error (non-blocking): {e}")

    return saved


def filter_by_keywords(keywords):
    """Filter opportunities by keyword match."""
    conn = get_connection()
    cur = conn.cursor()
    results = []

    for keyword in keywords:
        cur.execute("""
            SELECT sam_id, orgao, objeto, deadline, data_publicacao, link, naics_code, set_aside
            FROM licitacoes
            WHERE LOWER(objeto) LIKE %s
        """, (f"%{keyword.lower()}%",))
        results.extend(cur.fetchall())

    cur.close()
    release_connection(conn)
    return results


# Legacy aliases for backwards compat
buscar_licitacoes = fetch_opportunities
salvar_licitacoes = save_opportunities
filtrar_por_palavra_chave = filter_by_keywords
