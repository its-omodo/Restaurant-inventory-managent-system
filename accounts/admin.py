from django import forms
from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from django.contrib.auth.forms import UserChangeForm, UserCreationForm

from branches.models import Branch

from .models import User
from .models import Role


BRANCH_ASSIGNMENT_ROLES = {Role.RGM, Role.SS}
USER_CREATION_ROLES = (
    (Role.ADMIN, Role.ADMIN.label),
    (Role.RGM, Role.RGM.label),
    (Role.SS, Role.SS.label),
    (Role.ABOVE_STORE, Role.ABOVE_STORE.label),
)


class BranchAssignmentFormMixin:
    role = forms.ChoiceField(choices=USER_CREATION_ROLES)
    branches = forms.ModelMultipleChoiceField(
        queryset=Branch.objects.none(),
        required=False,
        widget=forms.SelectMultiple(attrs={"data-branch-assignment": "true", "size": 1}),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["branches"].queryset = Branch.objects.order_by("name")
        role_widget = self.fields["role"].widget
        role_widget.attrs["data-branch-role"] = "true"

        if self.instance.pk and self.instance.role not in dict(USER_CREATION_ROLES):
            self.fields["role"].choices = [
                *USER_CREATION_ROLES,
                (self.instance.role, self.instance.get_role_display()),
            ]

    def clean(self):
        cleaned_data = super().clean()
        role = cleaned_data.get("role")
        branches = cleaned_data.get("branches")
        if role in BRANCH_ASSIGNMENT_ROLES and not branches:
            self.add_error("branches", "Assign at least one branch to this position.")
        elif role in {Role.ADMIN, Role.ABOVE_STORE}:
            cleaned_data["branches"] = Branch.objects.none()
        return cleaned_data


class AccountUserCreationForm(BranchAssignmentFormMixin, UserCreationForm):
    class Meta(UserCreationForm.Meta):
        model = User
        fields = ("username", "role", "branches")


class AccountUserChangeForm(BranchAssignmentFormMixin, UserChangeForm):
    class Meta(UserChangeForm.Meta):
        model = User
        fields = "__all__"

@admin.register(User)
class CustomUserAdmin(UserAdmin):
    add_form = AccountUserCreationForm
    form = AccountUserChangeForm
    list_display = ("username", "email", "role", "is_staff", "is_active")
    list_filter = ("role", "is_staff", "is_active")
    search_fields = ("username", "first_name", "last_name", "email")
    ordering = ("username",)
    filter_horizontal = ("groups", "user_permissions", "sections")
    add_fieldsets = (
        (None, {"classes": ("wide",), "fields": ("username", "password1", "password2")}),
        ("Restaurant Access", {"fields": ("role", "branches")}),
    )
    fieldsets = (
        (None, {"fields": ("username", "password")}),
        ("Personal info", {"fields": ("first_name", "last_name", "email")}),
        ("Restaurant Access", {"fields": ("role", "branches", "sections")}),
        ("Permissions", {"fields": ("is_active", "is_staff", "is_superuser", "groups", "user_permissions")}),
        ("Important dates", {"fields": ("last_login", "date_joined")}),
    )
    readonly_fields = ("last_login", "date_joined")

    class Media:
        js = ("accounts/user_branch_assignment.js",)

    def save_model(self, request, obj, form, change):
        if obj.role == Role.ADMIN:
            obj.is_staff = True
        elif not obj.is_superuser:
            obj.is_staff = False
        super().save_model(request, obj, form, change)
