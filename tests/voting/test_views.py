import pytest
from django.test import Client
from django.urls import reverse
from django.utils import timezone
from voting.enums import AssemblyStateEnum, ChoiceEnum, VotingStateEnum
from voting.models import Assembly, Ballot, ClubVotes, Voting
from voting.services import close_assembly, close_voting, open_assembly, open_voting

from tests.factories import AgentAtClubFactory, SeasonFactory


@pytest.fixture
def agent_at_club():
    return AgentAtClubFactory(agent__user__first_name="Jana", agent__user__last_name="Nova")


@pytest.fixture
def assembly(agent_at_club):
    season = SeasonFactory()
    ClubVotes.objects.create(season=season, club=agent_at_club.club, member_count=30, votes=3)
    return Assembly.objects.create(name="VH 2027", starts_at=timezone.now(), season=season)


@pytest.fixture
def voting(assembly):
    return Voting.objects.create(assembly=assembly, title="Budget")


@pytest.fixture
def agent_client(logged_in_client, agent_at_club):
    return logged_in_client(agent_at_club.agent.user, agent_at_club.club)


def test_anyone_sees_who_voted(agent_client, assembly, voting):
    open_assembly(assembly.pk)
    open_voting(assembly.pk, voting.pk)
    agent_client.post(reverse("voting:confirm_attendance", args=[assembly.pk]))
    response = agent_client.post(
        reverse("voting:cast_ballot", args=[voting.pk]), {"choice": ChoiceEnum.FOR}
    )
    assert response.status_code == 200
    assert Ballot.objects.get().choice == ChoiceEnum.FOR

    public = Client()
    assert "VH 2027" in public.get(reverse("voting:assemblies")).content.decode()
    detail = public.get(reverse("voting:assembly_detail", args=[assembly.pk])).content.decode()
    assert "Jana Nova" in detail
    assert reverse("voting:cast_ballot", args=[voting.pk]) not in detail


def test_anonymous_cannot_vote(assembly, voting):
    for url in (
        reverse("voting:confirm_attendance", args=[assembly.pk]),
        reverse("voting:cast_ballot", args=[voting.pk]),
    ):
        assert Client().post(url, {"choice": 1}).status_code == 302
    assert not Ballot.objects.exists()


def test_user_who_is_not_agent_of_selected_club_cannot_vote(
    logged_in_client, superuser, agent_at_club, assembly, voting
):
    open_assembly(assembly.pk)
    open_voting(assembly.pk, voting.pk)
    client = logged_in_client(superuser, agent_at_club.club)
    client.post(reverse("voting:confirm_attendance", args=[assembly.pk]))
    client.post(reverse("voting:cast_ballot", args=[voting.pk]), {"choice": 1})
    assert not assembly.attendances.exists()
    assert not Ballot.objects.exists()


@pytest.mark.parametrize("choice", ["", "x", "9"])
def test_invalid_choice_is_rejected(agent_client, voting, choice):
    url = reverse("voting:cast_ballot", args=[voting.pk])
    assert agent_client.post(url, {"choice": choice}).status_code == 400


def test_polling_sends_only_changes_and_stops_when_closed(assembly, voting):
    open_assembly(assembly.pk)
    client = Client()
    version = client.get(reverse("voting:assembly_detail", args=[assembly.pk])).context["version"]
    url = reverse("voting:assembly_content", args=[assembly.pk])
    assert client.get(url, {"version": version}).status_code == 204

    open_voting(assembly.pk, voting.pk)
    assert client.get(url, {"version": version}).status_code == 200

    close_voting(assembly.pk, voting.pk)
    close_assembly(assembly.pk)
    assert client.get(url, {"version": version}).status_code == 286


class TestAdmin:
    @pytest.fixture
    def admin_client(self, user_factory):
        client = Client()
        client.force_login(user_factory(is_staff=True, is_superuser=True))
        return client

    def _post(self, client, assembly, **action):
        votings = list(assembly.votings.all())
        data = {
            "name": assembly.name,
            "starts_at_0": "2027-02-01",
            "starts_at_1": "20:00",
            "season": assembly.season_id,
            "votings-TOTAL_FORMS": len(votings),
            "votings-INITIAL_FORMS": len(votings),
            "attendances-TOTAL_FORMS": 0,
            "attendances-INITIAL_FORMS": 0,
        }
        for i, voting in enumerate(votings):
            data |= {
                f"votings-{i}-id": voting.pk,
                f"votings-{i}-assembly": assembly.pk,
                f"votings-{i}-position": 1,
                f"votings-{i}-title": voting.title,
                f"votings-{i}-majority": voting.majority,
            }
        url = reverse("admin:voting_assembly_change", args=[assembly.pk])
        response = client.post(url, data | action, follow=True)
        assert response.status_code == 200
        assembly.refresh_from_db()

    def test_whole_flow(self, admin_client, assembly, voting):
        self._post(admin_client, assembly, **{"_open-assembly": "1"})
        assert assembly.state == AssemblyStateEnum.OPEN
        self._post(admin_client, assembly, **{"_open-voting": voting.pk})
        voting.refresh_from_db()
        assert voting.state == VotingStateEnum.OPEN
        self._post(admin_client, assembly, **{"_close-assembly": "1"})
        assert assembly.state == AssemblyStateEnum.OPEN
        self._post(admin_client, assembly, **{"_close-voting": voting.pk})
        self._post(admin_client, assembly, **{"_close-assembly": "1"})
        assert assembly.state == AssemblyStateEnum.CLOSED

    def test_votes_are_computed_when_left_empty(self, admin_client, assembly):
        club = AgentAtClubFactory(agent__user__username="other").club
        admin_client.post(
            reverse("admin:voting_clubvotes_add"),
            {"season": assembly.season_id, "club": club.pk, "member_count": 41, "votes": ""},
        )
        assert ClubVotes.objects.get(club=club).votes == 4

    def test_votes_can_be_corrected_in_the_list(self, admin_client, assembly):
        club_votes = ClubVotes.objects.get()
        url = reverse("admin:voting_clubvotes_changelist")
        assert "None" in admin_client.get(url).content.decode()
        admin_client.post(
            url,
            {
                "form-TOTAL_FORMS": 1,
                "form-INITIAL_FORMS": 1,
                "form-0-id": club_votes.pk,
                "form-0-votes": 5,
                "_save": "Save",
            },
        )
        club_votes.refresh_from_db()
        assert club_votes.votes == 5
