"""Tests for the forced bootstrap password change policy."""
from app.services.password_policy import SHIPPED_DEFAULT_PASSWORD, is_bootstrap_password, must_change_password


def test_bootstrap_admin_must_change_password(monkeypatch):
    monkeypatch.delenv("FORCE_PASSWORD_CHANGE", raising=False)
    assert must_change_password("admin", "generated-secret", "admin", "generated-secret")
    assert must_change_password("Admin", SHIPPED_DEFAULT_PASSWORD, "admin", "generated-secret")


def test_changed_password_and_other_users_are_not_forced(monkeypatch):
    monkeypatch.delenv("FORCE_PASSWORD_CHANGE", raising=False)
    assert not must_change_password("admin", "my-own-password", "admin", "generated-secret")
    assert not must_change_password("operator", "generated-secret", "admin", "generated-secret")


def test_policy_can_be_disabled(monkeypatch):
    monkeypatch.setenv("FORCE_PASSWORD_CHANGE", "false")
    assert not must_change_password("admin", "generated-secret", "admin", "generated-secret")
    assert is_bootstrap_password("generated-secret", "generated-secret")
