from django.db.models import Q

from apps.accounts.models import Role, User

from .models import Notification


def notify(users, *, kind, title, body="", payload=None) -> int:
    rows = [Notification(institution_id=u.institution_id, recipient=u, kind=kind, title=title[:200], body=body,
                         payload=payload or {}) for u in {u.pk: u for u in users if u.institution_id}.values()]
    Notification.objects.bulk_create(rows, batch_size=500)
    return len(rows)


def students_of(batch_ids) -> list[User]:
    """Students linked to the batches, their sub-groups or their parent batch."""
    from apps.academics.models import Batch

    ids = set(batch_ids)
    related = Batch.objects.filter(Q(pk__in=ids) | Q(parent_id__in=ids)).values_list("pk", "parent_id")
    all_ids = ids | {pk for pk, _ in related} | {p for _, p in related if p}
    return list(User.objects.filter(role=Role.STUDENT, is_active=True, batch_id__in=all_ids))


def faculty_users(faculty_ids) -> list[User]:
    return list(User.objects.filter(faculty_profile__in=list(faculty_ids), is_active=True))


def notify_publication(publication) -> int:
    from apps.timetables.models import EntryBatch, EntryFaculty

    version = publication.version
    batch_ids = set(EntryBatch.objects.filter(version=version).values_list("batch_id", flat=True))
    faculty_ids = set(EntryFaculty.objects.filter(version=version).values_list("faculty_id", flat=True))
    users = students_of(batch_ids) + faculty_users(faculty_ids)
    return notify(users, kind=Notification.Kind.PUBLISHED,
                  title=f"New timetable in effect from {publication.effective_from:%d %b %Y}",
                  body=publication.note, payload={"version": str(version.id), "effective_from": str(publication.effective_from)})
