from APP import db


def force_status(user_id, status):
    """Puts an account in a state directly, for setting up a test (for example
    a session that predates a status change). App code never does this: every
    status change goes through db.transition_account."""
    with db._connect() as conn:
        conn.execute("UPDATE users SET status = ? WHERE id = ?", (status, user_id))
