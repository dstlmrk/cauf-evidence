import pytest
from clubs.admin import ClubLogoAdmin
from clubs.models import ClubLogo
from competitions.admin import CompetitionApplicationAdmin
from competitions.models import CompetitionApplication
from django.contrib.admin.sites import AdminSite
from django.contrib.auth.models import Permission, User
from django.test import Client, RequestFactory
from django.urls import reverse
from members.admin import TransferAdmin
from members.models import Transfer

from tests.factories import UserFactory

WRITE_ACTIONS = [
    (ClubLogoAdmin, ClubLogo, {"approve_logos", "reject_logos"}),
    (
        CompetitionApplicationAdmin,
        CompetitionApplication,
        {"approve", "decline", "add_teams_to_tournament"},
    ),
    (TransferAdmin, Transfer, {"approve_transfers"}),
]


def _user_with_permissions(*codenames: str, **user_fields: bool) -> User:
    user = UserFactory(is_staff=True, **user_fields)
    user.user_permissions.set(Permission.objects.filter(codename__in=codenames))
    # Fresh instance, has_perm caches permissions on the object
    return User.objects.get(pk=user.pk)


def _actions(admin_class: type, model: type, user: User) -> set[str]:
    request = RequestFactory().get("/admin/")
    request.user = user
    return set(admin_class(model, AdminSite()).get_actions(request))


@pytest.mark.parametrize(("admin_class", "model", "write_actions"), WRITE_ACTIONS)
def test_view_only_user_has_no_write_actions(admin_class, model, write_actions):
    user = _user_with_permissions(f"view_{model._meta.model_name}")

    assert not _actions(admin_class, model, user) & write_actions


@pytest.mark.parametrize(("admin_class", "model", "write_actions"), WRITE_ACTIONS)
def test_superuser_has_write_actions(admin_class, model, write_actions):
    user = _user_with_permissions(is_superuser=True)

    assert write_actions <= _actions(admin_class, model, user)


def test_user_with_change_permission_can_approve_transfers():
    user = _user_with_permissions("view_transfer", "change_transfer")

    assert "approve_transfers" in _actions(TransferAdmin, Transfer, user)


def test_view_only_user_cannot_add_teams_to_tournament():
    client = Client()
    client.force_login(_user_with_permissions("view_competitionapplication"))

    response = client.get(reverse("admin:add_teams_to_tournament"), {"ids": "1"}, follow=False)

    assert response.status_code == 403
