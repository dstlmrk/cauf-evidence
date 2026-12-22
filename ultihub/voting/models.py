from clubs.models import Club
from competitions.models import Season
from core.models import AuditModel
from django.db import models
from users.models import Agent

from voting.enums import AssemblyStateEnum, ChoiceEnum, MajorityEnum, VotingStateEnum


class ClubVotes(AuditModel):
    """Voting weight of a club, based on the members it paid season fees for."""

    season = models.ForeignKey(Season, on_delete=models.PROTECT, related_name="club_votes")
    club = models.ForeignKey(Club, on_delete=models.PROTECT, related_name="season_votes")
    member_count = models.PositiveIntegerField(
        help_text="Number of members the club pays season fees for",
    )
    votes = models.PositiveSmallIntegerField()

    class Meta:
        verbose_name_plural = "club votes"
        constraints = [
            models.UniqueConstraint(fields=["season", "club"], name="unique_club_votes_per_season"),
        ]

    def __str__(self) -> str:
        return f"{self.club.name} ({self.season}): {self.votes}"


class Assembly(AuditModel):
    name = models.CharField(max_length=128)
    starts_at = models.DateTimeField()
    season = models.ForeignKey(
        Season,
        on_delete=models.PROTECT,
        help_text="Season whose club votes are used",
    )
    description = models.TextField(blank=True)
    state = models.IntegerField(
        choices=AssemblyStateEnum.choices,
        default=AssemblyStateEnum.PREPARED,
        editable=False,
    )
    # Votes by club ID, frozen on closing so later corrections do not rewrite the past
    closed_votes = models.JSONField(null=True, blank=True, editable=False)

    class Meta:
        verbose_name_plural = "assemblies"

    def __str__(self) -> str:
        return self.name

    @property
    def is_open(self) -> bool:
        return self.state == AssemblyStateEnum.OPEN

    @property
    def is_closed(self) -> bool:
        return self.state == AssemblyStateEnum.CLOSED


class Attendance(AuditModel):
    assembly = models.ForeignKey(Assembly, on_delete=models.CASCADE, related_name="attendances")
    club = models.ForeignKey(Club, on_delete=models.PROTECT)
    confirmed_by = models.ForeignKey(Agent, on_delete=models.PROTECT)
    confirmed_at = models.DateTimeField()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["assembly", "club"], name="unique_attendance_per_assembly"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.club.name} at {self.assembly}"


class Voting(AuditModel):
    assembly = models.ForeignKey(Assembly, on_delete=models.CASCADE, related_name="votings")
    position = models.PositiveSmallIntegerField(default=1)
    title = models.CharField(max_length=128)
    description = models.TextField(blank=True)
    majority = models.IntegerField(
        choices=MajorityEnum.choices,
        default=MajorityEnum.SIMPLE,
        help_text="Required share of the votes present",
    )
    state = models.IntegerField(
        choices=VotingStateEnum.choices,
        default=VotingStateEnum.PREPARED,
        editable=False,
    )
    opened_at = models.DateTimeField(null=True, blank=True, editable=False)
    closed_at = models.DateTimeField(null=True, blank=True, editable=False)
    # Frozen on closing together with Ballot.votes
    present_votes = models.PositiveIntegerField(null=True, blank=True, editable=False)
    total_votes = models.PositiveIntegerField(null=True, blank=True, editable=False)

    class Meta:
        ordering = ("position", "pk")

    def __str__(self) -> str:
        return self.title

    @property
    def is_prepared(self) -> bool:
        return self.state == VotingStateEnum.PREPARED

    @property
    def is_open(self) -> bool:
        return self.state == VotingStateEnum.OPEN

    @property
    def is_closed(self) -> bool:
        return self.state == VotingStateEnum.CLOSED


class Ballot(AuditModel):
    voting = models.ForeignKey(Voting, on_delete=models.PROTECT, related_name="ballots")
    club = models.ForeignKey(Club, on_delete=models.PROTECT)
    choice = models.IntegerField(choices=ChoiceEnum.choices)
    voted_by = models.ForeignKey(Agent, on_delete=models.PROTECT)
    voted_at = models.DateTimeField()
    votes = models.PositiveSmallIntegerField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["voting", "club"], name="unique_ballot_per_voting"),
        ]

    def __str__(self) -> str:
        return f"{self.club.name}: {self.get_choice_display()}"
