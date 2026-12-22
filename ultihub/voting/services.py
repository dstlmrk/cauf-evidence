import logging
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass

from clubs.models import Club
from competitions.models import Season
from django.db import transaction
from django.utils import timezone
from users.models import Agent, AgentAtClub

from voting.enums import AssemblyStateEnum, ChoiceEnum, MajorityEnum, VotingStateEnum
from voting.models import Assembly, Attendance, Ballot, ClubVotes, Voting

logger = logging.getLogger(__name__)


class VotingError(Exception):
    """The requested step is not allowed; the message is shown to the user."""


@dataclass
class Tally:
    votes_for: int
    votes_against: int
    votes_abstained: int
    present: int
    total: int
    majority: int

    @property
    def has_quorum(self) -> bool:
        return has_quorum(self.present, self.total)

    @property
    def is_accepted(self) -> bool:
        if not self.has_quorum:
            return False
        if self.majority == MajorityEnum.TWO_THIRDS:
            return self.votes_for * 3 >= self.present * 2
        return self.votes_for * 2 > self.present


@dataclass
class VotingOverview:
    voting: Voting
    tally: Tally
    my_ballot: Ballot | None


@dataclass
class ClubOverview:
    club: Club
    votes: int
    attendance: Attendance | None
    # One item per voting, in the order of AssemblyOverview.votings
    ballots: list[Ballot | None]


@dataclass
class AssemblyOverview:
    votings: list[VotingOverview]
    clubs: list[ClubOverview]
    present: int
    total: int

    @property
    def has_quorum(self) -> bool:
        return has_quorum(self.present, self.total)


def has_quorum(present: int, total: int) -> bool:
    return total > 0 and present * 3 >= total


def get_votes_for_member_count(member_count: int) -> int:
    """Voting key from the ČAUF statutes, article VI, paragraph 5."""
    if member_count <= 0:
        return 0
    for votes, max_members in enumerate((10, 25, 40, 75), start=1):
        if member_count <= max_members:
            return votes
    return 5


def save_club_votes(season: Season, billable_club_ids: Iterable[int]) -> None:
    """
    Store the votes of every club, given one club ID per billable member. Existing records
    are kept, so a re-run never overwrites a manual correction.
    """
    member_counts: dict[int, int] = defaultdict(int)
    for club_id in billable_club_ids:
        member_counts[club_id] += 1

    for club_id, member_count in member_counts.items():
        ClubVotes.objects.get_or_create(
            season=season,
            club_id=club_id,
            defaults={
                "member_count": member_count,
                "votes": get_votes_for_member_count(member_count),
            },
        )


def is_active_agent(agent: Agent, club_id: int) -> bool:
    return AgentAtClub.objects.filter(agent=agent, club_id=club_id, is_active=True).exists()


def _get_current_votes(assembly: Assembly) -> dict[int, int]:
    if assembly.closed_votes is not None:
        return {int(club_id): votes for club_id, votes in assembly.closed_votes.items()}
    return dict(
        ClubVotes.objects.filter(season=assembly.season_id, votes__gt=0).values_list(
            "club_id", "votes"
        )
    )


@transaction.atomic
def open_assembly(assembly_id: int) -> None:
    assembly = Assembly.objects.select_for_update().get(pk=assembly_id)
    if assembly.is_open:
        raise VotingError("The assembly is already open.")
    if not ClubVotes.objects.filter(season=assembly.season_id, votes__gt=0).exists():
        raise VotingError(f"There are no club votes for season {assembly.season}.")
    assembly.state = AssemblyStateEnum.OPEN
    assembly.closed_votes = None
    assembly.save()


@transaction.atomic
def close_assembly(assembly_id: int) -> None:
    assembly = Assembly.objects.select_for_update().get(pk=assembly_id)
    if not assembly.is_open:
        raise VotingError("The assembly is not open.")
    if assembly.votings.filter(state=VotingStateEnum.OPEN).exists():
        raise VotingError("Close all open votings first.")
    assembly.closed_votes = _get_current_votes(assembly)
    assembly.state = AssemblyStateEnum.CLOSED
    assembly.save()


@transaction.atomic
def open_voting(assembly_id: int, voting_id: int) -> None:
    assembly = Assembly.objects.select_for_update().get(pk=assembly_id)
    voting = assembly.votings.select_for_update().get(pk=voting_id)
    if not assembly.is_open:
        raise VotingError("Open the assembly first.")
    if not voting.is_prepared:
        raise VotingError("The voting has already been opened.")
    voting.state = VotingStateEnum.OPEN
    voting.opened_at = timezone.now()
    voting.save()


@transaction.atomic
def close_voting(assembly_id: int, voting_id: int) -> None:
    """Close the voting and freeze all numbers its result is based on."""
    assembly = Assembly.objects.select_for_update().get(pk=assembly_id)
    voting = assembly.votings.select_for_update().get(pk=voting_id)
    if not voting.is_open:
        raise VotingError("The voting is not open.")

    votes = _get_current_votes(assembly)
    present_club_ids = set(assembly.attendances.values_list("club_id", flat=True))
    for ballot in voting.ballots.all():
        ballot.votes = votes.get(ballot.club_id, 0) if ballot.club_id in present_club_ids else 0
        ballot.save()

    voting.present_votes = sum(votes.get(club_id, 0) for club_id in present_club_ids)
    voting.total_votes = sum(votes.values())
    voting.state = VotingStateEnum.CLOSED
    voting.closed_at = timezone.now()
    voting.save()


@transaction.atomic
def confirm_attendance(assembly_id: int, club_id: int, agent: Agent) -> None:
    assembly = Assembly.objects.select_for_update().get(pk=assembly_id)
    if not assembly.is_open:
        raise VotingError("The assembly is not open.")
    if not is_active_agent(agent, club_id):
        raise VotingError("Only agents of the club can confirm its attendance.")
    if club_id not in _get_current_votes(assembly):
        raise VotingError("Your club has no votes in this assembly.")
    Attendance.objects.get_or_create(
        assembly=assembly,
        club_id=club_id,
        defaults={"confirmed_by": agent, "confirmed_at": timezone.now()},
    )


@transaction.atomic
def cast_ballot(voting_id: int, club_id: int, agent: Agent, choice: ChoiceEnum) -> None:
    # The lock makes sure no ballot slips in while the voting is being closed
    voting = Voting.objects.select_for_update().get(pk=voting_id)
    if not voting.is_open:
        raise VotingError("The voting is not open.")
    if not is_active_agent(agent, club_id):
        raise VotingError("Only agents of the club can vote for it.")
    if not Attendance.objects.filter(assembly=voting.assembly_id, club_id=club_id).exists():
        raise VotingError("Confirm the attendance of your club first.")
    Ballot.objects.update_or_create(
        voting=voting,
        club_id=club_id,
        defaults={"choice": choice, "voted_by": agent, "voted_at": timezone.now()},
    )


def get_assembly_overview(assembly: Assembly, my_club_id: int | None = None) -> AssemblyOverview:
    votes = _get_current_votes(assembly)
    attendances = {
        attendance.club_id: attendance
        for attendance in assembly.attendances.select_related("confirmed_by__user")
    }
    present = sum(votes.get(club_id, 0) for club_id in attendances)
    total = sum(votes.values())

    votings = list(assembly.votings.all())
    ballots: dict[int, dict[int, Ballot]] = defaultdict(dict)
    for ballot in Ballot.objects.filter(voting__assembly=assembly).select_related("voted_by__user"):
        ballots[ballot.voting_id][ballot.club_id] = ballot

    voting_overviews = []
    for voting in votings:
        sums: dict[int, int] = defaultdict(int)
        for club_id, ballot in ballots[voting.pk].items():
            if voting.is_closed:
                sums[ballot.choice] += ballot.votes or 0
            elif club_id in attendances:
                sums[ballot.choice] += votes.get(club_id, 0)
        voting_overviews.append(
            VotingOverview(
                voting=voting,
                tally=Tally(
                    votes_for=sums[ChoiceEnum.FOR],
                    votes_against=sums[ChoiceEnum.AGAINST],
                    votes_abstained=sums[ChoiceEnum.ABSTAINED],
                    present=(voting.present_votes or 0) if voting.is_closed else present,
                    total=(voting.total_votes or 0) if voting.is_closed else total,
                    majority=voting.majority,
                ),
                my_ballot=ballots[voting.pk].get(my_club_id) if my_club_id else None,
            )
        )

    # Clubs that lost their votes after voting still have to be listed
    club_ids = set(votes) | set(attendances)
    clubs = sorted(Club.objects.filter(pk__in=club_ids), key=lambda club: club.name.casefold())
    return AssemblyOverview(
        votings=voting_overviews,
        clubs=[
            ClubOverview(
                club=club,
                votes=votes.get(club.pk, 0),
                attendance=attendances.get(club.pk),
                ballots=[ballots[voting.pk].get(club.pk) for voting in votings],
            )
            for club in clubs
        ],
        present=present,
        total=total,
    )
