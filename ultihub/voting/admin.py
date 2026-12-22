from collections.abc import Callable
from typing import Any

from competitions.models import Season
from core.admin import AuditlogMixin, ReadOnlyModelAdmin
from django import forms
from django.contrib import admin, messages
from django.contrib.contenttypes.models import ContentType
from django.db.models import OuterRef, QuerySet, Subquery
from django.http import HttpRequest, HttpResponse, HttpResponseRedirect
from finance.models import Invoice, InvoiceStateEnum, InvoiceTypeEnum

from voting.models import Assembly, Attendance, Ballot, ClubVotes, Voting
from voting.services import (
    VotingError,
    close_assembly,
    close_voting,
    get_votes_for_member_count,
    open_assembly,
    open_voting,
)


class ClubVotesForm(forms.ModelForm):
    class Meta:
        model = ClubVotes
        fields = ("season", "club", "member_count", "votes")

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        if "votes" in self.fields:
            self.fields["votes"].required = False
            self.fields["votes"].help_text = "Leave empty to compute it from the member count"

    def clean_votes(self) -> int:
        votes = self.cleaned_data["votes"]
        if votes is None:
            # An invalid member count has its own error
            return get_votes_for_member_count(self.cleaned_data.get("member_count") or 0)
        return votes


@admin.register(ClubVotes)
class ClubVotesAdmin(AuditlogMixin, admin.ModelAdmin):
    form = ClubVotesForm
    list_display = ("club", "season", "member_count", "votes", "season_invoice")
    list_editable = ("votes",)
    list_filter = ("season",)
    list_select_related = ("club", "season")
    list_per_page = 200
    search_fields = ("club__name", "club__short_name")
    ordering = ("-season__name", "club__name")

    def get_queryset(self, request: HttpRequest) -> QuerySet[ClubVotes]:
        season_invoices = Invoice.objects.filter(
            club=OuterRef("club"),
            type=InvoiceTypeEnum.SEASON_PLAYER_FEES,
            related_objects__content_type=ContentType.objects.get_for_model(Season),
            related_objects__object_id=OuterRef("season"),
        ).order_by("-pk")
        return (
            super()
            .get_queryset(request)
            .annotate(invoice_state=Subquery(season_invoices.values("state")[:1]))
        )

    @admin.display(description="Season invoice", ordering="invoice_state")
    def season_invoice(self, obj: ClubVotes) -> str:
        state = getattr(obj, "invoice_state", None)
        if state is None:
            return "⚠️ None"
        label = InvoiceStateEnum(state).label
        return label if state == InvoiceStateEnum.PAID else f"⚠️ {label}"


class VotingInlineForm(forms.ModelForm):
    class Meta:
        model = Voting
        fields = ("position", "title", "description", "majority")
        widgets = {
            "description": forms.Textarea(attrs={"rows": 2, "cols": 30}),
            "title": forms.TextInput(attrs={"size": 25}),
        }

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        if self.instance.pk and not self.instance.is_prepared:
            for name in ("title", "description", "majority"):
                self.fields[name].disabled = True


class VotingInline(admin.TabularInline):
    model = Voting
    form = VotingInlineForm
    extra = 1
    fields = ("position", "title", "description", "majority", "state")
    readonly_fields = ("state",)


class AttendanceInline(admin.TabularInline):
    """Attendance is confirmed by the clubs; admins can only remove a club that left."""

    model = Attendance
    extra = 0
    fields = ("club", "confirmed_by", "confirmed_at")
    readonly_fields = fields

    def has_add_permission(self, request: HttpRequest, obj: Assembly | None = None) -> bool:
        return False

    def has_delete_permission(self, request: HttpRequest, obj: Assembly | None = None) -> bool:
        return super().has_delete_permission(request, obj) and not (obj and obj.is_closed)


@admin.register(Assembly)
class AssemblyAdmin(AuditlogMixin, admin.ModelAdmin):
    list_display = ("name", "starts_at", "season", "state")
    list_filter = ("season",)
    fields = ("name", "starts_at", "season", "description", "state")
    inlines = (VotingInline, AttendanceInline)
    change_form_template = "admin/assembly_change_form.html"

    def get_readonly_fields(
        self, request: HttpRequest, obj: Assembly | None = None
    ) -> tuple[str, ...]:
        # Another season would change the votes of an assembly that is already under way
        return ("state", "season") if obj and (obj.is_open or obj.is_closed) else ("state",)

    def response_change(self, request: HttpRequest, obj: Assembly) -> HttpResponse:
        actions: dict[str, tuple[Callable[..., None], str]] = {
            "_open-assembly": (open_assembly, "The assembly is open."),
            "_close-assembly": (close_assembly, "The assembly is closed."),
            "_open-voting": (open_voting, "The voting is open."),
            "_close-voting": (close_voting, "The voting is closed."),
        }
        for name, (action, success_message) in actions.items():
            if name not in request.POST:
                continue
            args = [int(request.POST[name])] if name.endswith("-voting") else []
            try:
                action(obj.pk, *args)
                self.message_user(request, success_message, messages.SUCCESS)
            except VotingError as ex:
                self.message_user(request, str(ex), messages.ERROR)
            return HttpResponseRedirect(".")
        return super().response_change(request, obj)


@admin.register(Ballot)
class BallotAdmin(AuditlogMixin, ReadOnlyModelAdmin):
    list_display = ("voting", "club", "choice", "votes", "voted_by", "voted_at")
    list_filter = ("voting__assembly", "choice")
    list_select_related = ("voting", "club", "voted_by__user")
    search_fields = ("club__name", "voting__title")
    ordering = ("-voted_at",)
