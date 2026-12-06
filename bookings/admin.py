from django import forms
from django.contrib import admin
from django.core.exceptions import PermissionDenied, ValidationError
from django.shortcuts import render

from .models import BookingSeries, RequestStatusHistory, SessionRequest
from .services import (
    approve_session_request,
    delete_session_request,
    reject_session_request,
    restore_session_request,
)


class DeletionFilter(admin.SimpleListFilter):
    title = "deletion state"
    parameter_name = "deleted"

    def lookups(self, request, model_admin):
        return (
            ("active", "Active"),
            ("deleted", "Deleted"),
        )

    def queryset(self, request, queryset):
        if self.value() == "active":
            return queryset.filter(deleted_at__isnull=True)
        if self.value() == "deleted":
            return queryset.filter(deleted_at__isnull=False)
        return queryset


class SoftDeleteForm(forms.Form):
    reason = forms.CharField(
        label="Deletion reason",
        widget=forms.Textarea(attrs={"rows": 3}),
    )


class RequestStatusHistoryInline(admin.TabularInline):
    model = RequestStatusHistory
    extra = 0
    readonly_fields = [
        "from_status",
        "to_status",
        "changed_by",
        "reason",
        "created_at",
    ]
    can_delete = False

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(SessionRequest)
class SessionRequestAdmin(admin.ModelAdmin):
    list_display = [
        "title",
        "requesting_unit",
        "place",
        "start_at",
        "end_at",
        "status",
        "submitted_by",
        "series",
        "deleted_at",
    ]
    list_filter = ["status", "requesting_unit", "place", DeletionFilter]
    search_fields = ["title", "purpose", "requesting_unit__name", "place__name"]
    date_hierarchy = "start_at"
    autocomplete_fields = [
        "requesting_unit",
        "reviewer_unit",
        "place",
        "submitted_by",
        "reviewer",
        "series",
    ]
    readonly_fields = [
        "id",
        "status",
        "reviewer",
        "reviewed_at",
        "decision_reason",
        "deleted_at",
        "deleted_by",
        "deletion_reason",
        "series",
        "series_index",
        "created_at",
        "updated_at",
    ]
    inlines = [RequestStatusHistoryInline]
    actions = [
        "approve_selected_requests",
        "reject_selected_requests",
        "soft_delete_selected",
        "restore_selected",
    ]

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def get_queryset(self, request):
        return (
            SessionRequest.all_objects.select_related(
                "requesting_unit",
                "reviewer_unit",
                "place",
                "submitted_by",
                "reviewer",
                "series",
            )
        )

    def get_actions(self, request):
        actions = super().get_actions(request)
        if not (request.user.is_superuser or getattr(request.user, "is_officer", False)):
            actions.pop("approve_selected_requests", None)
            actions.pop("reject_selected_requests", None)
        if not request.user.is_superuser:
            actions.pop("soft_delete_selected", None)
            actions.pop("restore_selected", None)
        return actions

    @admin.action(description="Soft delete selected requests")
    def soft_delete_selected(self, request, queryset):
        if "apply" in request.POST:
            form = SoftDeleteForm(request.POST)
            if form.is_valid():
                reason = form.cleaned_data["reason"]
                deleted = 0
                failed = 0
                for request_id in queryset.values_list("pk", flat=True):
                    try:
                        delete_session_request(
                            request_id=request_id,
                            actor=request.user,
                            reason=reason,
                        )
                    except ValidationError:
                        failed += 1
                    else:
                        deleted += 1
                self.message_user(
                    request,
                    f"{deleted} request(s) deleted."
                    + (f" {failed} request(s) could not be deleted." if failed else ""),
                )
                return None
        else:
            form = SoftDeleteForm()

        context = {
            **self.admin_site.each_context(request),
            "title": "Soft delete selected requests",
            "form": form,
            "queryset": queryset,
            "opts": self.model._meta,
            "action_checkbox_name": admin.helpers.ACTION_CHECKBOX_NAME,
        }
        return render(request, "admin/bookings/soft_delete.html", context)

    @admin.action(description="Approve selected pending requests")
    def approve_selected_requests(self, request, queryset):
        approved = 0
        failed = 0
        for request_id in queryset.filter(
            status=SessionRequest.Status.PENDING,
            deleted_at__isnull=True,
        ).values_list("pk", flat=True):
            try:
                approve_session_request(request_id=request_id, reviewer=request.user)
            except (PermissionDenied, ValidationError):
                failed += 1
            else:
                approved += 1
        self.message_user(
            request,
            f"{approved} request(s) approved."
            + (f" {failed} request(s) could not be approved." if failed else ""),
        )

    @admin.action(description="Reject selected pending requests")
    def reject_selected_requests(self, request, queryset):
        pending = queryset.filter(
            status=SessionRequest.Status.PENDING,
            deleted_at__isnull=True,
        )
        if "apply" in request.POST:
            form = SoftDeleteForm(request.POST)
            if form.is_valid():
                reason = form.cleaned_data["reason"]
                rejected = 0
                failed = 0
                for request_id in pending.values_list("pk", flat=True):
                    try:
                        reject_session_request(
                            request_id=request_id,
                            reviewer=request.user,
                            reason=reason,
                        )
                    except (PermissionDenied, ValidationError):
                        failed += 1
                    else:
                        rejected += 1
                self.message_user(
                    request,
                    f"{rejected} request(s) rejected."
                    + (f" {failed} request(s) could not be rejected." if failed else ""),
                )
                return None
        else:
            form = SoftDeleteForm()
            form.fields["reason"].label = "Rejection reason"

        context = {
            **self.admin_site.each_context(request),
            "title": "Reject selected pending requests",
            "form": form,
            "queryset": pending,
            "opts": self.model._meta,
            "action_checkbox_name": admin.helpers.ACTION_CHECKBOX_NAME,
            "action_name": "reject_selected_requests",
            "submit_label": "Reject selected requests",
            "reason_label": "Rejection reason",
        }
        return render(request, "admin/bookings/review_action.html", context)

    @admin.action(description="Restore selected requests")
    def restore_selected(self, request, queryset):
        restored = 0
        failed = 0
        for request_id in queryset.filter(deleted_at__isnull=False).values_list(
            "pk", flat=True
        ):
            try:
                restore_session_request(
                    request_id=request_id,
                    actor=request.user,
                )
            except (PermissionDenied, ValidationError):
                failed += 1
            else:
                restored += 1
        self.message_user(
            request,
            f"{restored} request(s) restored."
            + (f" {failed} request(s) could not be restored." if failed else ""),
        )


@admin.register(BookingSeries)
class BookingSeriesAdmin(admin.ModelAdmin):
    list_display = [
        "title",
        "requesting_unit",
        "place",
        "frequency",
        "start_date",
        "until_date",
        "submitted_by",
    ]
    list_filter = ["frequency", "requesting_unit", "place"]
    search_fields = ["title", "purpose", "requesting_unit__name", "place__name"]
    date_hierarchy = "start_date"
    autocomplete_fields = ["requesting_unit", "place", "submitted_by"]
    readonly_fields = ["created_at"]

    def has_add_permission(self, request):
        return False
