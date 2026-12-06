from datetime import timedelta

import pytest
from django.urls import reverse
from django.utils import timezone

from bookings.models import SessionRequest
from bookings.services import approve_session_request, create_session_request

pytestmark = pytest.mark.django_db


def make_request(user, place, start_at, end_at, title="Past session"):
    return create_session_request(
        user=user,
        place=place,
        start_at=start_at,
        end_at=end_at,
        title=title,
        purpose="Historical record.",
    )


def test_admin_can_approve_past_pending_request(admin_user, board_user, place, start_at, end_at):
    session_request = make_request(board_user, place, start_at, end_at)
    SessionRequest.objects.filter(pk=session_request.pk).update(
        start_at=start_at - timedelta(days=5),
        end_at=end_at - timedelta(days=5),
    )

    approved = approve_session_request(request_id=session_request.pk, reviewer=admin_user)

    assert approved.status == SessionRequest.Status.APPROVED
    assert approved.reviewer == admin_user


def test_officer_cannot_approve_past_pending_request(officer, board_user, place, start_at, end_at):
    session_request = make_request(board_user, place, start_at, end_at)
    SessionRequest.objects.filter(pk=session_request.pk).update(
        start_at=start_at - timedelta(days=5),
        end_at=end_at - timedelta(days=5),
    )

    with pytest.raises(Exception) as exc:
        approve_session_request(request_id=session_request.pk, reviewer=officer)
    assert "past" in str(exc.value).lower()


def test_admin_can_register_past_approved_session_via_form(client, admin_user, board, place, tomorrow):
    client.force_login(admin_user)
    past_day = (timezone.localdate() - timedelta(days=10)).isoformat()

    response = client.post(
        reverse("request_create"),
        {
            "requesting_unit": board.pk,
            "place": place.pk,
            "title": "Old workshop",
            "purpose": "Backfilled record.",
            "date": past_day,
            "start_time": "10:00",
            "duration_minutes": "60",
            "mark_approved": "on",
        },
    )

    assert response.status_code == 302
    session_request = SessionRequest.objects.get(title="Old workshop")
    assert session_request.status == SessionRequest.Status.APPROVED
    assert session_request.reviewer == admin_user
    assert session_request.start_at.date().isoformat() == past_day


def test_non_admin_cannot_register_past_session_via_form(client, board_user, place):
    client.force_login(board_user)
    past_day = (timezone.localdate() - timedelta(days=10)).isoformat()

    response = client.post(
        reverse("request_create"),
        {
            "place": place.pk,
            "title": "Old workshop",
            "purpose": "Should fail.",
            "date": past_day,
            "start_time": "10:00",
            "duration_minutes": "60",
        },
    )

    assert response.status_code == 200
    assert not SessionRequest.objects.filter(title="Old workshop").exists()
