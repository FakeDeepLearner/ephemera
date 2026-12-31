"""
What messages and transfers have in common for their sender: which state they are in, the
input of the list, details and bulk endpoints, and the activity of one item.

Not imported in utils/__init__.py, because this needs Django REST framework to be set up.
"""
import uuid
import zoneinfo
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, tzinfo

from django.db.models import Case, Count, Exists, IntegerField, Q, QuerySet, Value, When
from django.db.models.functions import TruncDate
from django.utils import timezone
from rest_framework import serializers
from rest_framework_dataclasses.serializers import DataclassSerializer

# What the overview calls "expiring soon" and "opened recently".
EXPIRING_SOON = timedelta(hours=48)
OPENED_RECENTLY = timedelta(days=7)

# The numbers above the list. Each has a filter of the same name, so that choosing a number
# shows exactly the items it counted.
OVERVIEW_FILTERS = ('active', 'expiring_soon', 'never_opened', 'opened_recently')
FILTERS = (*OVERVIEW_FILTERS, 'revoked', 'expired')

# The same as the largest page of a list, because a selection is made on one page.
MAX_BULK_ITEMS = 100
# An item can be opened any number of times, so its details show only the latest events.
MAX_ACTIVITY_EVENTS = 100
CHART_DAYS = 30


# Lists


def get_filter_conditions(*, recipients: QuerySet, opens: QuerySet, opened_at: str,
                          is_sent: Q | None = None) -> dict[str, Q]:
    """
    The condition of each filter. `recipients` and `opens` are the rows that belong to the
    item in OuterRef('pk'), and `opened_at` is the date field of the opens. Without
    `is_sent`, items count as sent from the moment they are created.

    The states are the ones the frontend shows (frontend/src/lib/access/access-state.ts), so change
    both together. An item is expired, revoked, not sent or active, checked in that order. If
    all of its recipients are revoked, so is the item. If only some are, it's still active.
    """
    now = timezone.now()
    expired = Q(expires_at__lte=now)
    revoked = Q(revoked=True) | (
        Q(Exists(recipients)) & ~Q(Exists(recipients.filter(revoked=False)))
    )
    available = ~expired & ~revoked
    active = available if is_sent is None else available & is_sent
    conditions = {
        'active': active,
        'expiring_soon': active & Q(expires_at__lte=now + EXPIRING_SOON),
        # Only what can still be opened. For anything else, there is nothing left to wait for.
        'never_opened': active & ~Q(Exists(opens)),
        # In any state, because it's about what happened and not about what is possible now.
        'opened_recently': Q(Exists(opens.filter(**{f'{opened_at}__gte': now - OPENED_RECENTLY}))),
        'revoked': ~expired & revoked,
        'expired': expired,
    }
    if is_sent is not None:
        conditions['unsent'] = available & ~is_sent
    return conditions


def get_overview(items: QuerySet, conditions: dict[str, Q]) -> dict[str, int]:
    return {name: items.filter(conditions[name]).count() for name in OVERVIEW_FILTERS}


def sort_items(items: QuerySet, sort: str) -> QuerySet:
    # The ID decides between equal dates. Without it, an item could appear on two pages.
    if sort == 'oldest':
        return items.order_by('created_at', 'pk')
    if sort == 'expires_first':
        # What has already expired comes last, because nothing can be done about it any more.
        is_expired = Case(
            When(expires_at__lte=timezone.now(), then=Value(1)),
            default=Value(0),
            output_field=IntegerField(),
        )
        return items.order_by(is_expired, 'expires_at', 'pk')
    return items.order_by('-created_at', 'pk')


class ListQuerySerializer(serializers.Serializer):
    search = serializers.CharField(required=False, allow_blank=True, max_length=200)
    filter = serializers.ChoiceField(choices=FILTERS, required=False)
    sort = serializers.ChoiceField(
        choices=('newest', 'oldest', 'expires_first'), default='newest',
    )


class OverviewSerializer(serializers.Serializer):
    active = serializers.IntegerField()
    expiring_soon = serializers.IntegerField()
    never_opened = serializers.IntegerField()
    opened_recently = serializers.IntegerField()


# Several items at once


class BulkSerializer(serializers.Serializer):
    ids = serializers.ListField(
        child=serializers.UUIDField(), allow_empty=False, max_length=MAX_BULK_ITEMS,
    )

    def validate_ids(self, value: list[uuid.UUID]) -> set[uuid.UUID]:
        # A set, so that an ID sent twice isn't mistaken for a missing item.
        return set(value)


class BulkRevokeSerializer(BulkSerializer):
    # The state to end up in. Flipping each item would restore those already revoked. Required,
    # because a missing value must not be taken for "restore".
    revoked = serializers.BooleanField(required=True)


# The details of one item


class DetailQuerySerializer(serializers.Serializer):
    # Decides where one day ends and the next begins, so it has to be the sender's own.
    time_zone = serializers.CharField(default='UTC', max_length=64)

    def validate_time_zone(self, value: str) -> tzinfo:
        try:
            return zoneinfo.ZoneInfo(value)
        # A ValueError if it isn't even shaped like a name, such as '../etc'.
        except (zoneinfo.ZoneInfoNotFoundError, ValueError, OSError):
            raise serializers.ValidationError('This time zone does not exist.')


@dataclass(frozen=True)
class ActivityEvent:
    # 'sent', 'password_requested' or 'opened'
    kind: str
    at: datetime
    # Empty for 'sent', which is about all recipients.
    recipient_id: uuid.UUID | None = None
    # Only for downloads. Empty as well if the sender has removed the file since.
    file_name: str | None = None


class ActivityEventSerializer(DataclassSerializer):
    class Meta:
        dataclass = ActivityEvent


def get_password_events(recipients: Iterable) -> list[ActivityEvent]:
    return [
        ActivityEvent('password_requested', recipient.password_created_at, recipient.pk)
        for recipient in recipients if recipient.password_created_at is not None
    ]


class DailyOpensSerializer(serializers.Serializer):
    date = serializers.DateField()
    recipient_id = serializers.UUIDField()
    count = serializers.IntegerField()


class ItemActivitySerializer(serializers.Serializer):
    # Newest first.
    activity = ActivityEventSerializer(many=True)
    has_more_activity = serializers.BooleanField()
    # The first day of the chart. The last one is today, in the same time zone.
    opens_since = serializers.DateField()
    # Days and recipients without any are left out.
    opens_per_day = DailyOpensSerializer(many=True)


def get_item_activity(opens: QuerySet, opened_at: str, events: list[ActivityEvent],
                      zone: tzinfo) -> dict:
    """
    The input for ItemActivitySerializer. `opens` are the item's own, and `events` has to
    include the latest MAX_ACTIVITY_EVENTS + 1 of them, to tell whether there are more.
    """
    events = sorted(events, key=lambda event: event.at, reverse=True)
    first_day: date = timezone.now().astimezone(zone).date() - timedelta(days=CHART_DAYS - 1)
    starts_at = datetime.combine(first_day, time.min, tzinfo=zone)
    return {
        'activity': events[:MAX_ACTIVITY_EVENTS],
        'has_more_activity': len(events) > MAX_ACTIVITY_EVENTS,
        'opens_since': first_day,
        'opens_per_day': (
            opens.filter(**{f'{opened_at}__gte': starts_at})
            .annotate(date=TruncDate(opened_at, tzinfo=zone))
            .values('date', 'recipient_id')
            .annotate(count=Count('pk'))
            .order_by('date', 'recipient_id')
        ),
    }
