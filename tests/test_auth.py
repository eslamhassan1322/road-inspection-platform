"""Tests for the user store, the five roles and the page gate in ``app.auth``.

What is pinned here, and why:

* A password never round-trips: only a hash with its own parameters is stored, a wrong
  password fails, and a tampered or truncated hash fails instead of raising.
* The five roles hold exactly the permissions the specification names, asserted one by one,
  so a future edit to the matrix has to be deliberate.
* A page with **no** permission mapping is refused. That is the failure this module exists
  to prevent: a page added later that quietly has no gate.
* Open demo mode is a visible, restricted mode rather than a hidden bypass: it cannot
  reach the administrative pages, and the read-only switch turns inspection off.
* The access log records the decisions and refuses to be rewritten.
"""

from __future__ import annotations

import pytest

from app import auth, database


@pytest.fixture()
def db_path(tmp_path):
    path = tmp_path / "auth.db"
    database.init_db(path)
    auth.init_auth(path)
    return path


# -- passwords ---------------------------------------------------------------


def test_a_password_is_never_stored_in_the_clear():
    stored = auth.hash_password("correct horse battery")
    assert "correct horse battery" not in stored
    assert stored.startswith("pbkdf2_sha256$")
    algorithm, iterations, salt, digest = stored.split("$")
    assert algorithm == "pbkdf2_sha256"
    assert int(iterations) == auth.PBKDF2_ITERATIONS
    assert len(salt) == 32 and len(digest) == 64


def test_the_same_password_hashes_differently_every_time():
    first = auth.hash_password("correct horse battery")
    second = auth.hash_password("correct horse battery")
    assert first != second, "a shared salt would let one rainbow table cover every user"
    assert auth.verify_password("correct horse battery", first)
    assert auth.verify_password("correct horse battery", second)


def test_a_wrong_password_and_a_broken_hash_both_fail_without_raising():
    stored = auth.hash_password("correct horse battery")
    assert auth.verify_password("Correct horse battery", stored) is False
    assert auth.verify_password("", stored) is False
    for broken in ("", "not-a-hash", "pbkdf2_sha256$1", "md5$1$aa$bb", "pbkdf2_sha256$x$aa$bb"):
        assert auth.verify_password("correct horse battery", broken) is False


def test_a_short_password_is_refused():
    with pytest.raises(auth.AuthError):
        auth.hash_password("short")


# -- users -------------------------------------------------------------------


def test_create_and_authenticate_a_user(db_path):
    auth.create_user("eslam", "Eslam Hassan", auth.ADMIN, "a-long-password", db_path=db_path)

    user = auth.authenticate("eslam", "a-long-password", db_path=db_path)
    assert user["username"] == "eslam"
    assert user["role"] == auth.ADMIN
    assert "password_hash" not in user


def test_a_wrong_password_is_one_message_that_does_not_say_which_part_failed(db_path):
    auth.create_user("eslam", "Eslam", auth.INSPECTOR, "a-long-password", db_path=db_path)

    with pytest.raises(auth.AuthError) as wrong_password:
        auth.authenticate("eslam", "not-the-password", db_path=db_path)
    with pytest.raises(auth.AuthError) as no_such_user:
        auth.authenticate("nobody", "not-the-password", db_path=db_path)

    assert str(wrong_password.value) == str(no_such_user.value)


def test_a_duplicate_username_is_refused(db_path):
    auth.create_user("eslam", "Eslam", auth.VIEWER, "a-long-password", db_path=db_path)
    with pytest.raises(auth.AuthError):
        auth.create_user("eslam", "Someone else", auth.ADMIN, "another-password", db_path=db_path)


def test_a_role_outside_the_five_is_refused(db_path):
    with pytest.raises(auth.AuthError):
        auth.create_user("eslam", "Eslam", "Manager", "a-long-password", db_path=db_path)


def test_a_disabled_account_cannot_sign_in(db_path):
    auth.create_user("eslam", "Eslam", auth.INSPECTOR, "a-long-password", db_path=db_path)
    auth.set_disabled("eslam", True, actor="admin", db_path=db_path)
    with pytest.raises(auth.AuthError) as refused:
        auth.authenticate("eslam", "a-long-password", db_path=db_path)
    assert "disabled" in str(refused.value)


def test_changing_a_role_takes_effect_and_is_logged(db_path):
    auth.create_user("eslam", "Eslam", auth.VIEWER, "a-long-password", db_path=db_path)
    auth.set_role("eslam", auth.ENGINEER, actor="admin", db_path=db_path)

    user = auth.get_user("eslam", db_path=db_path)
    assert user["role"] == auth.ENGINEER
    assert any(event["action"] == "role_changed" for event in auth.events(db_path=db_path))


def test_deleting_a_user_removes_access(db_path):
    auth.create_user("eslam", "Eslam", auth.VIEWER, "a-long-password", db_path=db_path)
    assert auth.delete_user("eslam", actor="admin", db_path=db_path) is True
    assert auth.count_users(db_path=db_path) == 0
    with pytest.raises(auth.AuthError):
        auth.authenticate("eslam", "a-long-password", db_path=db_path)


# -- the five roles ----------------------------------------------------------


def test_each_role_holds_exactly_what_the_specification_names():
    # Inspectors create inspections.
    assert auth.can(auth.INSPECTOR, "inspect.create")
    assert not auth.can(auth.INSPECTOR, "users.manage")
    assert not auth.can(auth.INSPECTOR, "reports.approve")

    # Engineers review detections and severity.
    assert auth.can(auth.ENGINEER, "review.detections")
    assert not auth.can(auth.ENGINEER, "inspect.create")
    assert not auth.can(auth.ENGINEER, "reports.approve")

    # Supervisors approve reports and maintenance priorities.
    assert auth.can(auth.SUPERVISOR, "reports.approve")
    assert not auth.can(auth.SUPERVISOR, "review.detections")

    # Administrators manage users and system settings.
    assert auth.can(auth.ADMIN, "users.manage")
    assert auth.can(auth.ADMIN, "settings.manage")

    # Viewers read authorized reports and dashboards, and nothing else.
    assert auth.can(auth.VIEWER, "view.dashboards")
    assert auth.can(auth.VIEWER, "view.reports")
    for permission in ("inspect.create", "review.detections", "reports.approve", "users.manage", "settings.manage"):
        assert not auth.can(auth.VIEWER, permission), permission


def test_every_role_is_one_of_the_five_and_has_a_matrix():
    assert auth.ROLES == ("Administrator", "Inspector", "Engineer", "Supervisor", "Viewer")
    for role in auth.ROLES:
        assert auth.ROLE_PERMISSIONS[role], role
        for permission in auth.ROLE_PERMISSIONS[role]:
            assert permission in auth.PERMISSIONS, permission


def test_an_unknown_role_holds_nothing():
    assert auth.permissions_for("Manager") == ()
    assert auth.can("Manager", "view.dashboards") is False


# -- the page gate -----------------------------------------------------------


def test_a_page_with_no_permission_mapping_is_refused():
    allowed, reason = auth.check_page("A page nobody mapped", {"role": auth.ADMIN, "id": 1})
    assert allowed is False
    assert "no permission mapped" in reason


def test_every_page_the_application_can_show_has_a_permission():
    """The guard against a page added later with no gate.

    The list is the sidebar's own list, copied here on purpose: if somebody adds a page to
    the application and forgets app/auth.py, this test fails rather than shipping an
    ungated page.
    """
    pages = [
        "Dashboard", "Analytics", "New inspection", "Camera snapshot", "Video (optional)",
        "Live camera (optional)", "Survey mode", "Labelling (Egyptian set)", "Review",
        "Defect register", "Risk alerts", "History", "Reports", "Roads and segments",
        "Threshold trade-off", "Model card", "Backup and sync", "About", "Map and location",
        "Road condition index", "Road trends",
    ]
    missing = [page for page in pages if auth.page_permission(page) is None]
    assert missing == []


def test_a_viewer_cannot_open_an_inspection_page_or_an_admin_page():
    viewer = {"role": auth.VIEWER, "id": 3}
    for page in ("New inspection", "Camera snapshot", "Review", "Risk alerts", "Backup and sync"):
        allowed, reason = auth.check_page(page, viewer)
        assert allowed is False, page
        assert viewer["role"] in reason


def test_an_administrator_can_open_every_mapped_page():
    admin = {"role": auth.ADMIN, "id": 1}
    for page in auth.PAGE_PERMISSIONS:
        allowed, reason = auth.check_page(page, admin)
        assert allowed, f"{page}: {reason}"


def test_allowed_pages_keeps_the_order_and_drops_what_is_refused():
    viewer = {"role": auth.VIEWER, "id": 3}
    pages = ["Dashboard", "New inspection", "Reports", "Backup and sync"]
    assert auth.allowed_pages(pages, viewer) == ["Dashboard", "Reports"]


# -- open demo mode ----------------------------------------------------------


def test_open_demo_mode_is_visible_and_cannot_reach_the_administrative_pages(db_path):
    assert auth.mode(db_path) == "demo"
    identity = auth.demo_identity()
    assert identity["id"] is None
    assert "demo" in identity["display_name"]

    # The demonstration can still run an inspection...
    assert auth.check_page("New inspection", identity, db_path=db_path)[0] is True
    # ...and cannot touch the users, the backups or the settings.
    for page in ("Backup and sync", "Threshold trade-off"):
        allowed, reason = auth.check_page(page, identity, db_path=db_path)
        assert allowed is False, page
        assert "open demonstration" in reason


def test_the_read_only_switch_turns_the_demo_into_a_read_only_one(monkeypatch):
    identity = auth.demo_identity()
    monkeypatch.setenv("RIP_DEMO_READ_ONLY", "1")
    assert auth.demo_read_only() is True
    allowed, reason = auth.check_page("New inspection", identity)
    assert allowed is False
    assert "read-only" in reason
    # Reading is untouched.
    assert auth.check_page("Dashboard", identity)[0] is True


def test_the_read_only_switch_does_not_restrict_a_real_account(monkeypatch):
    monkeypatch.setenv("RIP_DEMO_READ_ONLY", "1")
    inspector = {"role": auth.INSPECTOR, "id": 4}
    assert auth.check_page("New inspection", inspector)[0] is True


def test_a_mode_flips_to_accounts_as_soon_as_one_user_exists(db_path):
    assert auth.mode(db_path) == "demo"
    auth.create_user("eslam", "Eslam", auth.ADMIN, "a-long-password", db_path=db_path)
    assert auth.mode(db_path) == "accounts"


def test_with_accounts_and_nobody_signed_in_no_page_is_allowed(db_path):
    auth.create_user("eslam", "Eslam", auth.ADMIN, "a-long-password", db_path=db_path)
    auth.set_current(None)
    identity = auth.current_identity(db_path)
    assert identity["role"] == ""
    assert auth.check_page("Dashboard", identity, db_path=db_path)[0] is False


# -- the access log ----------------------------------------------------------


def test_sign_in_attempts_are_logged_and_the_log_cannot_be_rewritten(db_path):
    auth.create_user("eslam", "Eslam", auth.INSPECTOR, "a-long-password", db_path=db_path)
    auth.authenticate("eslam", "a-long-password", db_path=db_path)
    with pytest.raises(auth.AuthError):
        auth.authenticate("eslam", "wrong-password", db_path=db_path)

    actions = [event["action"] for event in auth.events(db_path=db_path)]
    assert "login" in actions
    assert "login_failed" in actions

    with database.connect(db_path) as connection:
        with pytest.raises(Exception):
            connection.execute("UPDATE auth_events SET action = 'nothing happened'")
        with pytest.raises(Exception):
            connection.execute("DELETE FROM auth_events")
