import pytest
from auditlog.models import LogEntry
from django.utils import timezone
from voting.enums import ChoiceEnum, MajorityEnum
from voting.models import Assembly, Attendance, Ballot, ClubVotes, Voting
from voting.services import (
    Tally,
    VotingError,
    cast_ballot,
    close_assembly,
    close_voting,
    confirm_attendance,
    get_assembly_overview,
    get_votes_for_member_count,
    has_quorum,
    open_assembly,
    open_voting,
    save_club_votes,
)

from tests.factories import AgentAtClubFactory, ClubFactory, SeasonFactory


@pytest.fixture
def season():
    return SeasonFactory()


@pytest.fixture
def agents(season):
    """Agents of three clubs with 4, 2 and 1 votes."""
    result = []
    for name, votes in (("A", 4), ("B", 2), ("C", 1)):
        agent_at_club = AgentAtClubFactory(
            club=ClubFactory(name=name), agent__user__username=f"agent-{name}"
        )
        ClubVotes.objects.create(
            season=season, club=agent_at_club.club, member_count=1, votes=votes
        )
        result.append(agent_at_club)
    return result


@pytest.fixture
def assembly(season, agents):
    assembly = Assembly.objects.create(name="VH", starts_at=timezone.now(), season=season)
    open_assembly(assembly.pk)
    assembly.refresh_from_db()
    return assembly


@pytest.fixture
def voting(assembly):
    voting = Voting.objects.create(assembly=assembly, title="Budget")
    open_voting(assembly.pk, voting.pk)
    voting.refresh_from_db()
    return voting


def attend(assembly, *agents):
    for a in agents:
        confirm_attendance(assembly.pk, a.club_id, a.agent)


def vote(voting, agent_at_club, choice):
    cast_ballot(voting.pk, agent_at_club.club_id, agent_at_club.agent, choice)


@pytest.mark.parametrize(
    ("member_count", "votes"),
    [(0, 0), (1, 1), (10, 1), (11, 2), (25, 2), (26, 3), (40, 3), (41, 4), (75, 4), (76, 5)],
)
def test_votes_follow_the_statutes(member_count, votes):
    assert get_votes_for_member_count(member_count) == votes


@pytest.mark.parametrize(
    ("present", "total", "expected"), [(0, 0, False), (2, 7, False), (3, 9, True), (3, 7, True)]
)
def test_quorum_is_a_third_of_all_votes(present, total, expected):
    assert has_quorum(present, total) is expected


@pytest.mark.parametrize(
    ("votes_for", "present", "total", "majority", "expected"),
    [
        (5, 10, 10, MajorityEnum.SIMPLE, False),
        (6, 10, 10, MajorityEnum.SIMPLE, True),
        (5, 9, 10, MajorityEnum.TWO_THIRDS, False),
        (6, 9, 10, MajorityEnum.TWO_THIRDS, True),
        (3, 3, 10, MajorityEnum.SIMPLE, False),
    ],
)
def test_result_is_based_on_present_votes(votes_for, present, total, majority, expected):
    assert Tally(votes_for, 0, 0, present, total, majority).is_accepted is expected


def test_save_club_votes_keeps_manual_corrections(season):
    club = ClubFactory()
    save_club_votes(season, [club.pk] * 11)
    club_votes = ClubVotes.objects.get(season=season, club=club)
    assert (club_votes.member_count, club_votes.votes) == (11, 2)

    club_votes.votes = 3
    club_votes.save()
    save_club_votes(season, [club.pk] * 50)
    club_votes.refresh_from_db()
    assert (club_votes.member_count, club_votes.votes) == (11, 3)


def test_present_clubs_vote_with_their_weight(assembly, voting, agents):
    a, b, c = agents
    attend(assembly, a, b, c)
    vote(voting, a, ChoiceEnum.FOR)
    vote(voting, b, ChoiceEnum.AGAINST)

    overview = get_assembly_overview(assembly, my_club_id=a.club_id)

    tally = overview.votings[0].tally
    assert (tally.votes_for, tally.votes_against, tally.votes_abstained) == (4, 2, 0)
    assert (tally.present, tally.total, tally.is_accepted) == (7, 7, True)
    assert overview.votings[0].my_ballot.choice == ChoiceEnum.FOR
    assert [row.club.name for row in overview.clubs] == ["A", "B", "C"]


def test_choice_can_be_changed_and_history_is_kept(assembly, voting, agents):
    a = agents[0]
    attend(assembly, a)
    vote(voting, a, ChoiceEnum.FOR)
    vote(voting, a, ChoiceEnum.AGAINST)

    ballot = Ballot.objects.get()
    assert ballot.choice == ChoiceEnum.AGAINST
    assert ballot.voted_by == a.agent
    assert LogEntry.objects.get_for_object(ballot).count() == 2


def test_absent_club_cannot_vote(voting, agents):
    with pytest.raises(VotingError, match="Confirm the attendance"):
        vote(voting, agents[0], ChoiceEnum.FOR)


def test_only_active_agent_of_the_club_can_act(assembly, voting, agents):
    a, b, _ = agents
    attend(assembly, a)
    with pytest.raises(VotingError, match="Only agents"):
        cast_ballot(voting.pk, a.club_id, b.agent, ChoiceEnum.FOR)

    b.is_active = False
    b.save()
    with pytest.raises(VotingError, match="Only agents"):
        attend(assembly, b)


def test_club_without_votes_cannot_attend(assembly):
    with pytest.raises(VotingError, match="no votes"):
        attend(assembly, AgentAtClubFactory())
    assert not Attendance.objects.exists()


def test_correction_applies_to_open_voting_but_not_to_closed_one(assembly, voting, agents):
    a = agents[0]
    club_votes = ClubVotes.objects.get(club=a.club)
    attend(assembly, a)
    vote(voting, a, ChoiceEnum.FOR)

    club_votes.votes = 5
    club_votes.save()
    assert get_assembly_overview(assembly).votings[0].tally.votes_for == 5

    close_voting(assembly.pk, voting.pk)
    close_assembly(assembly.pk)
    club_votes.votes = 1
    club_votes.save()
    assembly.refresh_from_db()
    overview = get_assembly_overview(assembly)
    tally = overview.votings[0].tally
    assert (tally.votes_for, tally.present, tally.total) == (5, 5, 8)
    assert (overview.clubs[0].votes, overview.present, overview.total) == (5, 5, 8)


def test_late_attendance_does_not_change_closed_voting(assembly, voting, agents):
    a, b, _ = agents
    attend(assembly, a)
    close_voting(assembly.pk, voting.pk)
    attend(assembly, b)

    overview = get_assembly_overview(assembly)
    assert overview.votings[0].tally.present == 4
    assert overview.present == 6


def test_closed_voting_rejects_ballots(assembly, voting, agents):
    attend(assembly, agents[0])
    close_voting(assembly.pk, voting.pk)
    with pytest.raises(VotingError, match="not open"):
        vote(voting, agents[0], ChoiceEnum.FOR)
    with pytest.raises(VotingError, match="already been opened"):
        open_voting(assembly.pk, voting.pk)


def test_assembly_with_open_voting_cannot_be_closed(assembly, voting):
    with pytest.raises(VotingError, match="Close all open votings"):
        close_assembly(assembly.pk)


def test_assembly_without_club_votes_cannot_be_opened():
    assembly = Assembly.objects.create(
        name="VH", starts_at=timezone.now(), season=SeasonFactory(name="2030")
    )
    with pytest.raises(VotingError, match="no club votes"):
        open_assembly(assembly.pk)
