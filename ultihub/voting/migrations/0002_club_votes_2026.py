from typing import Any

from django.db import migrations

# Official list of clubs for the extraordinary general assembly held on 8 December 2026.
# Invoices for the season had been generated before club votes started to be stored.
MEMBER_COUNTS_AND_VOTES = {
    "3SB": (41, 4),
    "Atletico Maják Vsetín": (26, 3),
    "Atrofované Ruce": (38, 3),
    "Björn": (15, 2),
    "Brno Ultimate Frisbee Underground": (43, 4),
    "Budflies": (13, 2),
    "Chlupatá Žába": (24, 2),
    "Chupacabras": (37, 3),
    "Dream Team Béčko": (28, 3),
    "Duranga": (1, 1),
    "Eagles Bystré": (1, 1),
    "Flying Ultimate Junta": (41, 4),
    "Hammers Havířov": (14, 2),
    "Kachny Příbram": (32, 3),
    "Kapři Ultimate": (32, 3),
    "Kulatá šachovnice": (1, 1),
    "Left Overs": (38, 3),
    "Micropachycephalosauři": (15, 2),
    "PeaceEgg": (43, 4),
    "Poletíme": (32, 3),
    "Prague Devils": (54, 4),
    "Přístav": (17, 2),
    "Rainbow Banana": (32, 3),
    "Rakety Žižkoff": (41, 4),
    "Skydivers": (2, 1),
    "Sokol Křemže": (8, 1),
    "Sunset": (18, 2),
    "Terrible Monkeys": (64, 4),
    "Trinity Třinec": (21, 2),
    "Trubky": (14, 2),
    "Ubiquitous Frisbee Ordinands": (3, 1),
    "Východní Blok": (5, 1),
    "YOLO": (10, 1),
}


def create_club_votes(apps: Any, schema_editor: Any) -> None:
    Season = apps.get_model("competitions", "Season")
    Club = apps.get_model("clubs", "Club")
    ClubVotes = apps.get_model("voting", "ClubVotes")

    season = Season.objects.filter(name="2026", invoices_generated_at__isnull=False).first()
    if season is None:
        return
    for club in Club.objects.filter(name__in=MEMBER_COUNTS_AND_VOTES):
        member_count, votes = MEMBER_COUNTS_AND_VOTES[club.name]
        ClubVotes.objects.get_or_create(
            season=season, club=club, defaults={"member_count": member_count, "votes": votes}
        )


class Migration(migrations.Migration):
    dependencies = [("voting", "0001_initial")]

    operations = [migrations.RunPython(create_club_votes, migrations.RunPython.noop)]
