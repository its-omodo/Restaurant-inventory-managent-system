import os
from io import StringIO
from unittest.mock import patch

from django.core import mail
from django.core.management import call_command, CommandError
from django.test import TestCase, override_settings

from accounts.admin import AccountUserCreationForm
from accounts.models import Role, User
from branches.models import Branch


@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class BootstrapAdminCommandTests(TestCase):
    @patch.dict(
        os.environ,
        {
            "BOOTSTRAP_ADMIN_USERNAME": "initial-admin",
            "BOOTSTRAP_ADMIN_PASSWORD": "A-long-unique-password-8492!",
        },
    )
    def test_creates_global_admin(self):
        call_command("bootstrap_admin", stdout=StringIO())

        user = User.objects.get(username="initial-admin")
        self.assertTrue(user.is_staff)
        self.assertTrue(user.is_superuser)
        self.assertEqual(user.role, Role.ADMIN)
        self.assertTrue(user.check_password("A-long-unique-password-8492!"))

    @patch.dict(
        os.environ,
        {
            "BOOTSTRAP_ADMIN_USERNAME": "existing-user",
            "BOOTSTRAP_ADMIN_PASSWORD": "short",
        },
    )
    def test_does_not_change_existing_user(self):
        existing = User.objects.create_user(
            username="existing-user",
            password="An-old-unique-password-8492!",
        )

        call_command("bootstrap_admin", stdout=StringIO())

        existing.refresh_from_db()
        self.assertTrue(existing.check_password("An-old-unique-password-8492!"))
        self.assertFalse(existing.is_superuser)

    @patch.dict(os.environ, {}, clear=True)
    def test_requires_both_environment_variables(self):
        with self.assertRaises(CommandError):
            call_command("bootstrap_admin", stdout=StringIO())

    @patch.dict(
        os.environ,
        {
            "BOOTSTRAP_ADMIN_USERNAME": "initial-admin",
            "BOOTSTRAP_ADMIN_PASSWORD": "A-long-unique-password-8492!",
            "BOOTSTRAP_ADMIN_EMAIL": "admin@example.com",
        },
    )
    def test_sets_bootstrap_admin_email(self):
        call_command("bootstrap_admin", stdout=StringIO())

        user = User.objects.get(username="initial-admin")
        self.assertEqual(user.email, "admin@example.com")


@override_settings(
    PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"],
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
)
class AccountRecoveryTests(TestCase):
    def setUp(self):
        mail.outbox.clear()
        self.user = User.objects.create_user(
            username="restaurant-admin",
            email="admin@example.com",
            password="Original-password-8492!",
        )

    def test_login_links_to_recovery_form(self):
        response = self.client.get("/login/")

        self.assertContains(response, "Forgot your username or password?")
        self.assertEqual(self.client.get("/password-reset/").status_code, 200)

    def test_reset_email_contains_username_and_single_use_reset_link(self):
        response = self.client.post(
            "/password-reset/",
            {"email": "admin@example.com"},
        )

        self.assertRedirects(response, "/password-reset/done/")
        self.assertEqual(len(mail.outbox), 1)
        message = mail.outbox[0].body
        self.assertIn("restaurant-admin", message)
        self.assertIn("http://testserver/reset/", message)

    def test_reset_changes_password_and_unknown_email_is_not_revealed(self):
        self.client.post("/password-reset/", {"email": "admin@example.com"})
        reset_url = next(
            line for line in mail.outbox[0].body.splitlines()
            if "http://testserver/reset/" in line
        )
        response = self.client.get(
            reset_url.removeprefix("http://testserver"),
            follow=True,
        )
        self.assertEqual(response.status_code, 200)

        response = self.client.post(
            response.request["PATH_INFO"],
            {
                "new_password1": "A-new-unique-password-8492!",
                "new_password2": "A-new-unique-password-8492!",
            },
        )
        self.assertRedirects(response, "/reset/complete/")
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password("A-new-unique-password-8492!"))
        response = self.client.get(
            reset_url.removeprefix("http://testserver"),
            follow=True,
        )
        self.assertContains(response, "This link is invalid or has expired.")

        mail.outbox.clear()
        response = self.client.post(
            "/password-reset/",
            {"email": "not-registered@example.com"},
        )
        self.assertRedirects(response, "/password-reset/done/")
        self.assertEqual(mail.outbox, [])


class AccountUserAssignmentTests(TestCase):
    def setUp(self):
        self.branch = Branch.objects.create(code="NORTH", name="North")

    @override_settings(
        STORAGES={
            "default": {
                "BACKEND": "django.core.files.storage.FileSystemStorage",
            },
            "staticfiles": {
                "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage",
            },
        }
    )
    def test_admin_add_user_form_includes_role_and_branch_assignment(self):
        admin_user = User.objects.create_superuser(
            username="site-admin",
            password="A-unique-password-8492!",
        )
        self.client.force_login(admin_user)

        response = self.client.get("/admin/accounts/user/add/")

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'id="id_role"')
        self.assertContains(response, 'id="id_branches"')
        self.assertContains(response, "accounts/user_branch_assignment.js")
        self.assertContains(response, "SS (Shift Supervisor)")

    def test_creation_form_requires_branch_for_rgm_and_ss(self):
        for role in (Role.RGM, Role.SS):
            with self.subTest(role=role):
                form = AccountUserCreationForm(
                    data={
                        "username": f"user-{role.lower()}",
                        "password1": "A-unique-password-8492!",
                        "password2": "A-unique-password-8492!",
                        "role": role,
                    }
                )

                self.assertFalse(form.is_valid())
                self.assertIn("branches", form.errors)

    def test_creation_form_saves_branch_assignment(self):
        form = AccountUserCreationForm(
            data={
                "username": "branch-manager",
                "password1": "A-unique-password-8492!",
                "password2": "A-unique-password-8492!",
                "role": Role.RGM,
                "branches": [self.branch.pk],
            }
        )

        self.assertTrue(form.is_valid(), form.errors)
        user = form.save()
        self.assertEqual(user.role, Role.RGM)
        self.assertEqual(list(user.branches.all()), [self.branch])

    def test_above_store_can_be_created_without_branch_assignment(self):
        form = AccountUserCreationForm(
            data={
                "username": "above-store",
                "password1": "A-unique-password-8492!",
                "password2": "A-unique-password-8492!",
                "role": Role.ABOVE_STORE,
            }
        )

        self.assertTrue(form.is_valid(), form.errors)
        user = form.save()
        self.assertTrue(user.has_global_access())
        self.assertFalse(user.branches.exists())
