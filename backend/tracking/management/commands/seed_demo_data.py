from dataclasses import dataclass
from datetime import datetime, time, timedelta
from ipaddress import ip_address
from itertools import product
import os
import random
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction
from django.utils import timezone
from faker import Faker

from projects.models import Project, ProjectMembership, ProjectRole
from projects.services import create_project
from tracking.analytics import REPORTING_TIMEZONE
from tracking.models import AuditAction, AuditEvent, Bug, BugPriority, BugSeverity, BugStatus, Comment
from tracking import services


USER_COUNT = 20
LOCK_ID = 44307801365071
MARKER = "BugNova synthetic demo dataset v1"
EMAIL_DOMAIN = "bugnova-demo.example"


@dataclass(frozen=True)
class Profile:
    name: str
    description: str
    features: tuple[str, ...]


PROFILES = (
    Profile(
        "Harbor Commerce",
        "Storefront, fulfillment and payment operations for a fictional retailer.",
        ("checkout", "basket", "promotion engine", "fulfillment", "refunds", "product search", "order history"),
    ),
    Profile(
        "Relay Support",
        "Customer support queues, live triage and service-level reporting.",
        ("ticket intake", "saved replies", "SLA clock", "assignment rules", "email channel", "agent inbox"),
    ),
    Profile(
        "Orbit Sync",
        "Incremental document sync, version history and offline collaboration.",
        ("offline queue", "document search", "conflict resolution", "file previews", "permissions", "share links"),
    ),
    Profile(
        "Signal Monitor",
        "Incident tracking, on-call schedules and alert routing for a fictional platform.",
        ("alert routing", "incident timeline", "on-call calendar", "escalation rules", "health checks", "webhooks"),
    ),
    Profile(
        "Aster Ledger",
        "Synthetic accounting, reconciliation and financial reporting workflows.",
        ("invoice export", "reconciliation", "monthly reports", "currency conversion", "ledger search", "billing"),
    ),
)

SCENARIOS = (
    ("returns stale results after refresh", "Refresh the page after saving a change", "The updated values appear", "The previous values still appear"),
    ("drops changes during reconnect", "Go offline, edit a record and reconnect", "Queued changes synchronize once", "The edited values disappear after reconnect"),
    ("shows duplicate entries on retry", "Simulate a slow response and retry the action", "Each record appears once", "The same record appears twice"),
    ("ignores the selected date range", "Set a custom date range and submit the filter", "Only records in the range appear", "Results outside the range are included"),
    ("leaves a spinner after a failed request", "Trigger a network failure before submitting the form", "The form displays a retry message", "A spinner remains and the form cannot be used"),
    ("resets preferences after sign-in", "Set preferences, sign out, then sign back in", "Saved preferences are restored", "The default preferences replace the saved values"),
    ("mislabels an empty result set", "Clear the inputs and select a filter with no matches", "An empty state describes the active filter", "The interface shows an unrelated permission warning"),
    ("loses selection on the second page", "Select an entry, navigate to page two and return", "The original selection remains", "The first entry is selected instead"),
    ("sorts accessible records out of order", "Sort the displayed records, then switch tabs twice", "The selected ordering stays stable", "The newest item is placed at the bottom"),
    ("rejects a valid decimal value", "Enter a decimal value in an editable field and save", "The field accepts a valid decimal value", "A validation error clears the field"),
)

RUNTIME_CONTEXTS = (
    "with a restored session", "after reopening a saved view", "under slow network conditions",
    "with a filtered workspace", "when editing an older record", "on a compact viewport",
)


class OfficeCalendar:
    def __init__(self, days, now):
        today = timezone.localdate(now, REPORTING_TIMEZONE)
        self.start = today - timedelta(days=days - 1)
        self.slots = {}
        for offset in range(days):
            if offset and offset % 13 == 6:
                continue
            morning = self.at(offset, 9)
            slots = [
                morning + timedelta(minutes=20 * step)
                for step in range(27)
                if morning + timedelta(minutes=20 * step) <= now - timedelta(minutes=35)
            ]
            if len(slots) >= 13:
                self.slots[offset] = slots

    def at(self, offset, hour, minute=0):
        day = self.start + timedelta(days=offset)
        return datetime.combine(day, time(hour, minute), tzinfo=REPORTING_TIMEZONE)

    def timeline(self, first, last, actions, rng):
        slots = [stamp for day, values in self.slots.items() if first <= day <= last for stamp in values]
        first_stamp = rng.choice(slots[:3])
        if not actions:
            return first_stamp, []
        final_stamp = slots[-1]
        middle = sorted(rng.sample(slots[3:-1], len(actions) - 1))
        return first_stamp, [*middle, final_stamp]


class Command(BaseCommand):
    help = "Seed guarded PostgreSQL development data with complete synthetic bug histories."

    def add_arguments(self, parser):
        parser.add_argument("--days", type=int, default=90)
        parser.add_argument("--projects", type=int, default=5)
        parser.add_argument("--bugs", type=int, default=750)
        parser.add_argument("--seed", type=int, default=42)

    def handle(self, *args, **options):
        days, projects, bugs, seed = (options[name] for name in ("days", "projects", "bugs", "seed"))
        self._check_database()
        if not 7 <= days <= 365:
            raise CommandError("--days must be between 7 and 365.")
        if not 1 <= projects <= 20 or not projects * 10 <= bugs <= 3000:
            raise CommandError("Choose 1–20 projects and at least 10 bugs per project, up to 3000 total.")
        if not -(2**31) <= seed < 2**31:
            raise CommandError("--seed must fit in a signed 32-bit integer.")

        password = os.environ.get("BUGNOVA_DEMO_PASSWORD")
        if password and len(password) < 12:
            raise CommandError("BUGNOVA_DEMO_PASSWORD needs at least 12 characters.")
        signature = f"{MARKER} | days={days} projects={projects} bugs={bugs} seed={seed}"
        now = timezone.now()
        with transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_advisory_xact_lock(%s)", [LOCK_ID])
            existing = list(Project.objects.filter(description__startswith=MARKER).order_by("key"))
            if existing:
                if len(existing) != projects or any(
                    project.description.splitlines()[0] != signature for project in existing
                ):
                    raise CommandError("A different demo batch already exists. Existing projects were left intact.")
                self.stdout.write("This demo batch already exists. No records changed.")
                return

            if Project.objects.filter(key__in=[f"DEMO{i}" for i in range(1, projects + 1)]).exists():
                raise CommandError("A demo project key is already in use. Existing projects were left intact.")
            User = get_user_model()
            if any(User.objects.filter(username__iexact=f"demo_{index:02d}").exists() for index in range(1, USER_COUNT + 1)):
                raise CommandError("A demo username is already in use. Existing accounts were left intact.")

            self._generate(days, projects, bugs, seed, signature, now, password)

        self.stdout.write(self.style.SUCCESS(
            f"Created {projects} [DEMO] projects, {USER_COUNT} synthetic users and {bugs} bugs."
        ))
        if not password:
            self.stdout.write("Demo accounts have unusable passwords. Set one locally with changepassword if needed.")

    def _check_database(self):
        if connection.vendor != "postgresql":
            raise CommandError("Demo generation requires PostgreSQL.")
        config = connection.settings_dict
        host = config["HOST"]
        try:
            loopback = ip_address(host).is_loopback
        except ValueError:
            loopback = host in {"", "localhost"}
        local_dev = settings.BUGNOVA_ENV == "development" and loopback
        target = f"{host or 'localhost'}:{config['PORT'] or '5432'}/{config['NAME']}"
        explicitly_authorized = os.environ.get("BUGNOVA_AUTHORIZED_DEMO_DB") == target
        if not (local_dev or explicitly_authorized):
            raise CommandError("Use a local development database or explicitly authorize a dedicated demo database.")

    def _generate(self, days, projects, bugs, seed, signature, now, password):
        calendar = OfficeCalendar(days, now)
        faker = Faker("en_US")
        faker.seed_instance(seed)
        User = get_user_model()
        with historical_clock(calendar.at(0, 7)):
            users = [
                User.objects.create_user(
                    username=f"demo_{index:02d}",
                    first_name=faker.first_name(),
                    last_name=faker.last_name(),
                    email=f"demo_{index:02d}@{EMAIL_DOMAIN}",
                    date_joined=calendar.at(0, 7),
                    password=password,
                )
                for index in range(1, USER_COUNT + 1)
            ]

        for offset in range(projects):
            bug_count = bugs // projects + (offset < bugs % projects)
            rng = random.Random(seed * 131 + offset)
            self._seed_project(offset, bug_count, users, calendar, rng, signature)

    def _seed_project(self, number, bug_count, users, calendar, rng, signature):
        profile = PROFILES[number % len(PROFILES)]
        title = profile.name if number < len(PROFILES) else f"{profile.name} Workspace {number + 1}"
        lead = users[0]
        developers, qa, reporters = [], [], [lead]
        with historical_clock(calendar.at(0, 8)):
            project = create_project(
                creator=lead, name=f"[DEMO] {title}", key=f"DEMO{number + 1}",
                description=f"{signature}\n{profile.description}",
            ).project
            inactive = {15 + number % 3, 19}
            memberships = []
            for index, user in enumerate(users[1:], 1):
                role = ProjectRole.QA if (index + number) % 4 == 2 else ProjectRole.DEVELOPER
                is_active = index not in inactive
                memberships.append(ProjectMembership(project=project, user=user, role=role, is_active=is_active))
                if is_active:
                    (qa if role == ProjectRole.QA else developers).append(user)
                    reporters.append(user)
            ProjectMembership.objects.bulk_create(memberships)

        active_days = list(calendar.slots)
        releases = {}
        release_times = {}
        for label, version, index in (
            ("shipped", "1.7.0", 0),
            ("ready", "1.8.0", len(active_days) // 3),
            ("blocked", "1.9.0", len(active_days) // 2),
            ("empty", "1.10.0", len(active_days) - 1),
        ):
            at = calendar.at(active_days[index], 8, 45)
            with historical_clock(at):
                releases[label] = services.create_release(
                    actor=lead, project_id=project.pk, version=version,
                    description=f"[DEMO] {title} release train {version}.",
                )
            release_times[label] = at

        fixed = (
            (BugStatus.CLOSED, "shipped"), (BugStatus.CLOSED, "shipped"),
            (BugStatus.CLOSED, "ready"), (BugStatus.CLOSED, "ready"),
            (BugStatus.CLOSED, "blocked"), (BugStatus.READY_FOR_QA, "blocked"),
            (BugStatus.IN_PROGRESS, "blocked"), (BugStatus.NEW, "blocked"),
            (BugStatus.TRIAGED, None), (BugStatus.IN_PROGRESS, None),
        )
        last_shipped_event = release_times["shipped"]
        demo_bugs, events, comments = [], [], []
        topics = list(product(profile.features, SCENARIOS, RUNTIME_CONTEXTS))
        rng.shuffle(topics)
        for index in range(bug_count):
            if index < len(fixed):
                status, scope = fixed[index]
            else:
                status = rng.choices(BugStatus.values, weights=(11, 9, 17, 14, 49), k=1)[0]
                scope = "blocked" if (index + number) % 8 == 0 else None

            developer, verifier = rng.choice(developers), rng.choice(qa)
            actions = workflow(status, index, rng)
            first, last = choose_days(active_days, number, status, scope == "shipped", rng)
            reported_at, times = calendar.timeline(first, last, actions, rng)
            fields = issue_fields(topics[index % len(topics)], index, index // len(topics))
            reporter = rng.choice(reporters)
            bug = Bug(project=project, reporter=reporter, created_at=reported_at, updated_at=reported_at, **fields)
            demo_bugs.append(bug)
            events.append(AuditEvent(
                project=project, bug=bug, actor=reporter, action=AuditAction.BUG_REPORTED,
                new_values={"title": bug.title, "status": bug.status}, created_at=reported_at,
            ))
            for action, at in zip(actions, times, strict=True):
                events.append(apply_transition(bug, lead, developer, verifier, action, at, rng))
            if bug.status != status:
                raise CommandError("The generated bug history does not match its final state.")

            last_event = bug.updated_at
            if scope:
                scope_at = max(last_event, release_times[scope]) + timedelta(minutes=3)
                release = releases[scope]
                events.append(record_change(
                    bug, lead, AuditAction.RELEASE_SCOPE_CHANGED, scope_at,
                    {"target_release_id": release.pk}, release=release,
                    reason="Selected during the release planning review.",
                ))
                last_event = scope_at
            if scope == "shipped":
                last_shipped_event = max(last_shipped_event, last_event)

            if rng.random() < 0.36:
                comments.append(Comment(
                    bug=bug, author=reporter, created_at=reported_at + timedelta(minutes=4),
                    body=rng.choice((
                        "Reproduced this with a fresh test account. The same steps work in an incognito window.",
                        "Included the exact reproduction steps above. Please confirm when the test build is available.",
                        "This also happens in the staging workspace. It does not require production data.",
                    )),
                ))
                if times:
                    comments.append(Comment(
                        bug=bug, author=developer, created_at=last_event + timedelta(minutes=8),
                        body="I added a regression check for this path. The reproduction steps are ready for the next review.",
                    ))

        insert_historical(Bug, demo_bugs, ("created_at", "updated_at"))
        insert_historical(AuditEvent, events, ("created_at",))
        insert_historical(Comment, comments, ("created_at",))
        with historical_clock(last_shipped_event + timedelta(minutes=20)):
            services.approve_release(actor=lead, project_id=project.pk, release_id=releases["shipped"].pk)


def historical_clock(at):
    # The command runs in its own process. The context supplies Django's auto timestamps
    # and the service timestamps from the same clock without changing runtime services.
    return patch("django.utils.timezone.now", return_value=at)


def choose_days(days, project_number, status, shipped, rng):
    last = max(1, len(days) // 2) if shipped else len(days) - 1
    latest_report = max(0, last - 2) if status == BugStatus.CLOSED else last
    candidates = days[: latest_report + 1]
    weights = [
        (10 if (day + 3 * project_number) % 14 < 3 else 2)
        * (1 if status == BugStatus.CLOSED or index >= len(candidates) // 2 else 0.3)
        for index, day in enumerate(candidates)
    ]
    first = rng.choices(candidates, weights=weights, k=1)[0]
    if status == BugStatus.CLOSED:
        waves = [day for day in days[: last + 1] if day >= first + 2 and (day + 3 * project_number) % 14 in {7, 8}]
        end = waves[0] if waves else days[min(days.index(first) + rng.randint(1, 4), last)]
    else:
        end = days[min(days.index(first) + rng.randint(0, 4), last)]
    return first, end


def issue_fields(topic, index, repetition):
    feature, (symptom, steps, expected, actual), context = topic
    suffix = f" (follow-up {repetition + 1})" if repetition else ""
    return {
        "title": f"{feature.capitalize()} {symptom} {context}{suffix}",
        "description": f"[DEMO] Synthetic report {index + 1}. The {feature} {symptom} {context}.",
        "steps_to_reproduce": f"1. Open {feature} in the demo workspace.\n2. {steps}.\n3. Inspect the displayed values and feedback.",
        "expected_result": f"{expected}.",
        "actual_result": f"{actual}.",
    }


def workflow(status, index, rng):
    if status == BugStatus.NEW:
        return []
    if status == BugStatus.TRIAGED:
        return ["triage"]
    actions = ["triage", "start"]
    if status == BugStatus.IN_PROGRESS:
        if index % 2:
            actions.extend(("submit", "fail"))
        elif index % 3 == 0:
            actions.extend(("submit", "pass", "reopen"))
        return actions
    if index == 0 or rng.random() < 0.22:
        actions.extend(("submit", "fail"))
    if index == 1 or rng.random() < 0.16:
        actions.extend(("submit", "pass", "reopen"))
    actions.append("submit")
    if status == BugStatus.CLOSED:
        actions.append("pass")
    return actions


def apply_transition(bug, lead, developer, verifier, action, at, rng):
    if action == "triage":
        return record_change(bug, lead, AuditAction.BUG_TRIAGED, at, {
            "status": BugStatus.TRIAGED,
            "severity": rng.choices(BugSeverity.values, weights=(8, 25, 45, 22), k=1)[0],
            "priority": rng.choices(BugPriority.values, weights=(9, 24, 46, 21), k=1)[0],
            "assignee_id": developer.pk,
        }, empty_to_none=True)
    if action == "start":
        return record_change(bug, developer, AuditAction.WORK_STARTED, at, {
            "status": BugStatus.IN_PROGRESS,
            "started_at": at,
        }, context=("assignee_id",))
    if action == "submit":
        return record_change(bug, developer, AuditAction.FIX_SUBMITTED, at, {
            "status": BugStatus.READY_FOR_QA,
            "fix_attempt": bug.fix_attempt + 1,
            "fix_summary": rng.choice((
                "Preserve the active selection when the request completes asynchronously.",
                "Invalidate the workspace cache on mutation and preserve pending input on retries.",
                "Normalize the response before updating interface state and add a regression test.",
            )),
            "verification_instructions": "Repeat the original steps in the demo workspace and verify a fresh session as well.",
            "fix_submitted_by_id": developer.pk,
            "fix_submitted_at": at,
        })
    if action == "reopen":
        return record_change(bug, verifier, AuditAction.BUG_REOPENED, at, {
            "status": BugStatus.IN_PROGRESS,
            "verified_by_id": None,
            "verified_at": None,
            "verified_attempt": None,
            "verification_notes": "",
        }, context=("fix_attempt",), reason="A second supported workflow still reproduces the issue.")
    if action == "fail":
        return record_change(bug, verifier, AuditAction.QA_FAILED, at, {
            "status": BugStatus.IN_PROGRESS,
        }, context=("fix_attempt",), reason="Retrying after reconnecting still reproduces the problem.")
    notes = "Retested the original scenario and alternate inputs. No regression observed."
    return record_change(bug, verifier, AuditAction.QA_PASSED, at, {
        "status": BugStatus.CLOSED,
        "verified_by_id": verifier.pk,
        "verified_at": at,
        "verified_attempt": bug.fix_attempt,
        "verification_notes": notes,
    }, context=("fix_attempt",), reason=notes)


def record_change(bug, actor, action, at, changes, *, context=(), reason="", release=None, empty_to_none=False):
    fields = (*changes, *context)
    previous = services._audit_values(bug, fields)
    if empty_to_none:
        previous = {field: value if value != "" else None for field, value in previous.items()}
    for field, value in changes.items():
        setattr(bug, field, value)
    bug.updated_at = at
    return AuditEvent(
        project=bug.project, bug=bug, actor=actor, action=action, release=release,
        previous_values=previous, new_values=services._audit_values(bug, fields),
        reason=reason, created_at=at,
    )


def insert_historical(model, rows, timestamp_fields):
    # auto_now and auto_now_add run on bulk_create as well. Restore the simulated times
    # in batches before committing the seed transaction.
    timestamps = [tuple(getattr(row, field) for field in timestamp_fields) for row in rows]
    model.objects.bulk_create(rows, batch_size=500)
    for row, values in zip(rows, timestamps, strict=True):
        for field, value in zip(timestamp_fields, values, strict=True):
            setattr(row, field, value)
    model.objects.bulk_update(rows, timestamp_fields, batch_size=500)
