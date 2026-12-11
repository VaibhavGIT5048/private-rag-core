"""A person's request to stop a whole-document run.

The request is a signal, not a copy of the run's state: a key in the shared state store (REDIS_STATE_URL, as the rate limits), read
between the run's steps. The run's ledger entry stays the one owner of what was charged: a stopped run is charged for the work done
and the rest of its reservation is released (the same settling as any run that ends early). The key is scoped to the account and
hashed, so another account cannot stop the run and the store never holds the question id; it forgets itself after EXPIRY seconds.
"""
import structlog

from APP.ops import throttle

logger = structlog.get_logger("run_cancel")
EXPIRY = 900


def _key(user_id: str, question_id: str) -> str:
    return throttle.private(f"cancel|{user_id}|{question_id}")


def request(user_id: str, question_id: str) -> None:
    """Asks the run to stop. A store error is raised: the person is told the stop did not go through."""
    throttle.count("cancel", _key(user_id, question_id), EXPIRY)


def requested(user_id: str, question_id: str) -> bool:
    """Whether a stop was asked for. A store that cannot be read lets the run go on (and is logged): the stop is the person's
    request, and a run they did not stop must not fail because of it."""
    try:
        return throttle.peek("cancel", _key(user_id, question_id)) > 0
    except Exception:
        logger.warning("run_cancel_unreadable", exc_info=True)
        return False


def clear(user_id: str, question_id: str) -> None:
    """Forgets a stop that has been carried out, so asking the same question again starts a run that is not stopped."""
    try:
        throttle.forget("cancel", _key(user_id, question_id))
    except Exception:
        logger.warning("run_cancel_not_cleared", exc_info=True)
