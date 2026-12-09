from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from django.db.models import Case, Count, DateField, Q, When
from django.db.models.functions import TruncDate
from django.utils import timezone

from .models import AuditAction, AuditEvent, Bug, BugSeverity, BugStatus, Release, ReleaseStatus
from .selectors import current_verification_filter, release_progress


REPORTING_TIMEZONE = ZoneInfo("Asia/Karachi")
TREND_ACTIONS = {
    "reported": AuditAction.BUG_REPORTED,
    "reopened": AuditAction.BUG_REOPENED,
    "qa_passes": AuditAction.QA_PASSED,
}


def get_project_summary(project_id):
    severity_values = {severity: severity for severity in BugSeverity.values}
    severity_values["UNTRIAGED"] = ""
    open_bug = ~Q(status=BugStatus.CLOSED)

    # Keep totals and distributions in the same database snapshot.
    counts = Bug.objects.filter(project_id=project_id).aggregate(
        total_bugs=Count("pk"),
        **{
            f"status_{status}": Count("pk", filter=Q(status=status))
            for status in BugStatus.values
        },
        **{
            f"open_severity_{label}": Count("pk", filter=open_bug & Q(severity=value))
            for label, value in severity_values.items()
        },
    )
    status_counts = {status: counts[f"status_{status}"] for status in BugStatus.values}
    total = counts["total_bugs"]
    closed = status_counts[BugStatus.CLOSED]

    return {
        "project_id": project_id,
        "summary": {
            "total_bugs": total,
            "open_bugs": total - closed,
            "closed_bugs": closed,
            "awaiting_qa": status_counts[BugStatus.READY_FOR_QA],
        },
        "status_counts": status_counts,
        "open_severity_counts": {
            label: counts[f"open_severity_{label}"] for label in severity_values
        },
    }



def get_bug_trends(project_id, *, days=30, as_of=None):
    as_of = as_of if as_of is not None else timezone.now()
    start_date = timezone.localdate(as_of, REPORTING_TIMEZONE) - timedelta(days=days - 1)
    start = datetime.combine(start_date, time.min, tzinfo=REPORTING_TIMEZONE)

    # Group all pre-range events into a single null-date row for the opening balance.
    # The opening balance and each day then come from the same query snapshot.
    buckets = {
        row.pop("day"): row
        for row in AuditEvent.objects.filter(
            project_id=project_id,
            created_at__lte=as_of,
            action__in=TREND_ACTIONS.values(),
        ).annotate(
            day=Case(
                When(created_at__lt=start, then=None),
                default=TruncDate("created_at", tzinfo=REPORTING_TIMEZONE),
                output_field=DateField(),
            ),
        ).values("day").annotate(
            **{label: Count("pk", filter=Q(action=action)) for label, action in TREND_ACTIONS.items()},
        )
    }
    zero_counts = dict.fromkeys(TREND_ACTIONS, 0)
    earlier = buckets.get(None, zero_counts)
    opening = earlier["reported"] + earlier["reopened"] - earlier["qa_passes"]
    open_bugs = opening
    series = []
    for offset in range(days):
        day = start_date + timedelta(days=offset)
        counts = buckets.get(day, zero_counts)
        open_bugs += counts["reported"] + counts["reopened"] - counts["qa_passes"]
        series.append({"date": day.isoformat(), **counts, "open_bugs": open_bugs})
    return {
        "project_id": project_id,
        "days": days,
        "timezone": REPORTING_TIMEZONE.key,
        "as_of": as_of,
        "opening_open_bugs": opening,
        "series": series,
    }


def get_release_statistics(project_id):
    scoped_bugs = Q(bugs__project_id=project_id)
    releases = Release.objects.filter(project_id=project_id).annotate(
        total_bugs=Count("bugs", filter=scoped_bugs),
        verified_bugs=Count("bugs", filter=scoped_bugs & current_verification_filter("bugs__")),
    ).order_by("-created_at", "-id")

    results = [
        {
            "release_id": release.pk,
            "version": release.version,
            "status": release.status,
            **release_progress(release.status, release.total_bugs, release.verified_bugs),
        }
        for release in releases
    ]
    released = sum(item["status"] == ReleaseStatus.RELEASED for item in results)
    return {
        "total_releases": len(results),
        "planned_releases": len(results) - released,
        "released_releases": released,
        "results": results,
    }
