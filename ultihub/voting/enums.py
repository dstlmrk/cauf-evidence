from django.db import models


class AssemblyStateEnum(models.IntegerChoices):
    PREPARED = 1
    OPEN = 2
    CLOSED = 3


class VotingStateEnum(models.IntegerChoices):
    PREPARED = 1
    OPEN = 2
    CLOSED = 3


class MajorityEnum(models.IntegerChoices):
    SIMPLE = 1, "Simple majority"
    TWO_THIRDS = 2, "Two thirds"


class ChoiceEnum(models.IntegerChoices):
    FOR = 1
    AGAINST = 2
    ABSTAINED = 3
