from hashlib import sha256

from core.helpers import get_current_club_or_none, get_pagination_context
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import HttpRequest, HttpResponse, HttpResponseBadRequest
from django.shortcuts import get_object_or_404, render
from django.template.loader import render_to_string
from django.views.decorators.http import require_GET, require_POST
from users.models import Agent

from voting.enums import ChoiceEnum
from voting.models import Assembly, Voting
from voting.services import (
    VotingError,
    cast_ballot,
    confirm_attendance,
    get_assembly_overview,
    is_active_agent,
)

# Tells HTMX to swap the content and stop polling
HTTP_STOP_POLLING = 286


def _get_agent_and_club_id(request: HttpRequest) -> tuple[Agent, int] | None:
    club = get_current_club_or_none(request)
    agent = Agent.objects.filter(user=request.user.pk).first()
    return (agent, club.id) if agent and club else None


def _render_content(request: HttpRequest, assembly: Assembly) -> tuple[str, str]:
    """Return the live part of the assembly page and its version."""
    agent_and_club_id = _get_agent_and_club_id(request)
    my_club_id = (
        agent_and_club_id[1] if agent_and_club_id and is_active_agent(*agent_and_club_id) else None
    )
    overview = get_assembly_overview(assembly, my_club_id)
    content = render_to_string(
        "voting/partials/assembly_content.html",
        {
            "assembly": assembly,
            "overview": overview,
            "my_club": next((row for row in overview.clubs if row.club.pk == my_club_id), None),
            "is_agent": my_club_id is not None,
            "choices": ChoiceEnum,
        },
    )
    return content, sha256(content.encode()).hexdigest()[:16]


def _content_response(
    request: HttpRequest, assembly_id: int, known_version: str | None = None
) -> HttpResponse:
    assembly = get_object_or_404(Assembly.objects.select_related("season"), pk=assembly_id)
    content, version = _render_content(request, assembly)
    if version == known_version and not assembly.is_closed:
        return HttpResponse(status=204)
    return render(
        request,
        "voting/partials/assembly_versioned_content.html",
        {"content": content, "version": version},
        status=HTTP_STOP_POLLING if assembly.is_closed else 200,
    )


@require_GET
def assemblies_view(request: HttpRequest) -> HttpResponse:
    assemblies = Assembly.objects.prefetch_related("votings").order_by("-starts_at")
    pagination_context = get_pagination_context(request, assemblies)
    return render(
        request,
        "voting/assemblies.html",
        {"assemblies": pagination_context["page_obj"], **pagination_context},
    )


@require_GET
def assembly_detail_view(request: HttpRequest, assembly_id: int) -> HttpResponse:
    assembly = get_object_or_404(Assembly.objects.select_related("season"), pk=assembly_id)
    content, version = _render_content(request, assembly)
    return render(
        request,
        "voting/assembly_detail.html",
        {"assembly": assembly, "content": content, "version": version},
    )


@require_GET
def assembly_content_view(request: HttpRequest, assembly_id: int) -> HttpResponse:
    return _content_response(request, assembly_id, known_version=request.GET.get("version"))


@login_required
@require_POST
def confirm_attendance_view(request: HttpRequest, assembly_id: int) -> HttpResponse:
    get_object_or_404(Assembly, pk=assembly_id)
    if not (agent_and_club_id := _get_agent_and_club_id(request)):
        raise PermissionDenied
    agent, club_id = agent_and_club_id
    try:
        confirm_attendance(assembly_id, club_id, agent)
    except VotingError as ex:
        messages.error(request, str(ex))
    return _content_response(request, assembly_id)


@login_required
@require_POST
def cast_ballot_view(request: HttpRequest, voting_id: int) -> HttpResponse:
    voting = get_object_or_404(Voting, pk=voting_id)
    if not (agent_and_club_id := _get_agent_and_club_id(request)):
        raise PermissionDenied
    agent, club_id = agent_and_club_id
    try:
        choice = ChoiceEnum(int(request.POST.get("choice", "")))
    except ValueError:
        return HttpResponseBadRequest("Invalid choice")
    try:
        cast_ballot(voting_id, club_id, agent, choice)
    except VotingError as ex:
        messages.error(request, str(ex))
    return _content_response(request, voting.assembly_id)
