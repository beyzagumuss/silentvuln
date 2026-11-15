"""Notification delivery worker.

Polls the outbox, delivers due notifications and retries failures with backoff.
Run a single instance: there is no row locking between workers yet.
"""

import argparse
import logging
import sys
import time
from collections.abc import Callable
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from ticketing.config import Settings, get_settings
from ticketing.db import make_engine
from ticketing.models import Notification, NotificationStatus, User

logger = logging.getLogger("ticketing.worker")

Sender = Callable[[Notification, User], None]


def log_sender(notification: Notification, recipient: User) -> None:
    logger.info(
        "delivered notification id=%s kind=%s recipient_id=%s",
        notification.id,
        notification.kind,
        recipient.id,
    )


def retry_delay(attempts: int) -> timedelta:
    """1, 2, 4, ... minutes, capped at an hour."""
    return timedelta(minutes=min(2 ** (attempts - 1), 60))


def _deliver(notification: Notification, sender: Sender, now: datetime, max_attempts: int) -> None:
    notification.attempts += 1
    recipient = notification.recipient
    if not recipient.is_active:
        notification.status = NotificationStatus.FAILED
        notification.last_error = "recipient is inactive"
        return
    try:
        sender(notification, recipient)
    except Exception as exc:
        notification.last_error = f"{type(exc).__name__}: {exc}"[:500]
        if notification.attempts >= max_attempts:
            notification.status = NotificationStatus.FAILED
            logger.error("giving up on notification id=%s", notification.id)
        else:
            notification.available_at = now + retry_delay(notification.attempts)
            logger.warning(
                "notification id=%s failed (attempt %s), retrying",
                notification.id,
                notification.attempts,
            )
    else:
        notification.status = NotificationStatus.SENT
        notification.sent_at = now
        notification.last_error = None


def process_due(
    session_factory: Callable[[], Session],
    sender: Sender,
    *,
    batch_size: int,
    max_attempts: int,
    now: datetime | None = None,
) -> int:
    """Deliver up to ``batch_size`` due notifications.

    Commits after each one so a single failure doesn't roll back the rest.
    """
    now = now or datetime.now(timezone.utc)
    with session_factory() as db:
        # TODO: claim rows (FOR UPDATE SKIP LOCKED on Postgres) before running a second worker.
        ids = db.scalars(
            select(Notification.id)
            .where(
                Notification.status == NotificationStatus.PENDING,
                Notification.available_at <= now,
            )
            .order_by(Notification.available_at, Notification.id)
            .limit(batch_size)
        ).all()
        for notification_id in ids:
            notification = db.get(Notification, notification_id)
            _deliver(notification, sender, now, max_attempts)
            db.commit()
    return len(ids)


def run(settings: Settings, sender: Sender = log_sender, *, once: bool = False) -> int:
    engine = make_engine(settings.database_url)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    total = 0
    try:
        while True:
            processed = process_due(
                factory,
                sender,
                batch_size=settings.notification_batch_size,
                max_attempts=settings.notification_max_attempts,
            )
            total += processed
            if once:
                return total
            if processed < settings.notification_batch_size:
                time.sleep(settings.notification_poll_seconds)
    finally:
        engine.dispose()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m ticketing.worker")
    parser.add_argument("--once", action="store_true", help="process one batch and exit")
    args = parser.parse_args(argv)

    settings = get_settings()
    logging.basicConfig(
        level=settings.log_level, format="%(asctime)s %(levelname)s %(name)s %(message)s"
    )
    try:
        processed = run(settings, once=args.once)
    except KeyboardInterrupt:
        return 0
    if args.once:
        logger.info("processed %s notifications", processed)
    return 0


if __name__ == "__main__":
    sys.exit(main())
