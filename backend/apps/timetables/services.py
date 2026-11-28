from __future__ import annotations

import logging
import threading

from django.conf import settings
from django.db import connection, transaction
from django.db.models import Max
from django.utils import timezone

from timetable_core import solver as core_solver
from timetable_core.domain import Weights
from timetable_core.preflight import preflight
from timetable_core.validator import Report, validate

from . import adapters
from .models import GenerationJob, Publication, Timetable, TimetableVersion

log = logging.getLogger(__name__)
STATUS_MAP = {
    core_solver.OPTIMAL: GenerationJob.Status.SUCCEEDED, core_solver.FEASIBLE: GenerationJob.Status.SUCCEEDED,
    core_solver.PREFLIGHT_FAILED: GenerationJob.Status.PREFLIGHT_FAILED, core_solver.INFEASIBLE: GenerationJob.Status.INFEASIBLE,
    core_solver.TIMEOUT: GenerationJob.Status.TIMEOUT, core_solver.CANCELLED: GenerationJob.Status.CANCELLED,
    core_solver.VERIFICATION_FAILED: GenerationJob.Status.FAILED,
}


def run_preflight(term, weights="balanced") -> dict:
    return preflight(adapters.build_problem(term, weights=Weights.preset(weights))).to_dict()


def validate_version(version: TimetableVersion) -> Report:
    problem, sessions = adapters.problem_for_version(version)
    return validate(problem, sessions)


def create_version(timetable: Timetable, sessions, problem, report: Report, *, source, user=None, parent=None,
                   notes="") -> TimetableVersion:
    with transaction.atomic():
        Timetable.objects.select_for_update().get(pk=timetable.pk)  # serialise version numbering
        number = (timetable.versions.aggregate(n=Max("number"))["n"] or 0) + 1
        version = TimetableVersion.objects.create(
            institution_id=timetable.institution_id, timetable=timetable, number=number, source=source, parent=parent,
            validation=report.to_dict(), content_hash=adapters.content_hash(sessions), created_by=user, notes=notes)
        adapters.write_sessions(version, sessions, problem)
    return version


def start_generation(*, term, user, timetable=None, base_version=None, params=None) -> GenerationJob:
    from .tasks import run_generation_task

    job = GenerationJob.objects.create(institution_id=term.institution_id, term=term, timetable=timetable,
                                       base_version=base_version, params=params or {}, requested_by=user)
    transaction.on_commit(lambda: run_generation_task.delay(str(job.id)))
    return job


def run_generation(job_id: str) -> GenerationJob:
    job = GenerationJob.objects.select_related("term", "timetable", "base_version").get(pk=job_id)
    if job.status != GenerationJob.Status.QUEUED:
        return job
    job.status, job.started_at = GenerationJob.Status.RUNNING, timezone.now()
    job.save(update_fields=["status", "started_at"])
    params = job.params or {}
    try:
        locks = adapters.locks_from(job.base_version) if job.base_version else []
        hints = [adapters.entry_to_session(e) for e in adapters.version_entries(job.base_version)] if job.base_version else None
        problem = adapters.build_problem(job.term, locks=locks, weights=Weights.preset(params.get("weights", "balanced")))
        opts = core_solver.SolveOptions(
            time_limit_s=max(5, min(int(params.get("time_limit_s", 60)), settings.SOLVER_MAX_SECONDS)),
            workers=settings.SOLVER_WORKERS, seed=int(params.get("seed", 0)), hints=hints)
        latest: dict = {}
        main_thread = threading.get_ident()

        def should_stop() -> bool:  # runs in the solver's watcher thread: persist progress, read cancel flag
            try:
                if latest:
                    GenerationJob.objects.filter(pk=job.pk).update(progress=dict(latest))
                return GenerationJob.objects.filter(pk=job.pk, cancel_requested=True).exists()
            finally:
                if threading.get_ident() != main_thread:
                    connection.close()

        result = core_solver.solve(problem, opts, progress=latest.update, should_stop=should_stop)
        job.status = STATUS_MAP[result.status]
        job.preflight = result.preflight.to_dict() if result.preflight else {}
        job.diagnosis = result.diagnosis
        job.result = {"solver_status": result.status, "stats": result.stats,
                      "metrics": result.report.metrics if result.report else {}}
        if result.status == core_solver.VERIFICATION_FAILED:
            job.error = "Solver output failed independent validation; nothing was saved."
            job.result["violations"] = [v.to_dict() for v in result.report.hard[:50]]
        if result.ok:
            timetable = job.timetable or Timetable.objects.get_or_create(
                institution_id=job.institution_id, term=job.term, defaults={"name": "Main timetable"})[0]
            job.timetable = timetable
            job.result_version = create_version(timetable, result.sessions, problem, result.report,
                                                 source=TimetableVersion.Source.GENERATED, user=job.requested_by,
                                                 parent=job.base_version, notes=f"Generated by job {job.id}")
    except Exception as exc:  # noqa: BLE001 - surfaced to the admin, logged with traceback
        log.exception("Generation job %s failed", job_id)
        job.status, job.error = GenerationJob.Status.FAILED, str(exc)[:2000]
    job.finished_at = timezone.now()
    if 'latest' in locals() and latest:
        job.progress = dict(latest)
    job.save()
    return job


class PublishError(Exception):
    def __init__(self, detail, report=None):
        super().__init__(detail)
        self.detail, self.report = detail, report


def publish(version: TimetableVersion, *, effective_from, user, note="") -> Publication:
    """Validate, freeze and activate a draft from `effective_from`. Published versions never change afterwards."""

    with transaction.atomic():
        version = TimetableVersion.objects.select_for_update().select_related("timetable__term").get(pk=version.pk)
        term = version.timetable.term
        if not term.start_date <= effective_from <= term.end_date:
            raise PublishError(f"The effective date must fall within {term.name} ({term.start_date} to {term.end_date}).")
        if version.status == TimetableVersion.Status.PUBLISHED:
            report = validate_version(version)
            if not report.is_valid:
                raise PublishError("This version no longer passes validation (master data changed).", report.to_dict())
        elif version.status == TimetableVersion.Status.DRAFT:
            problem, sessions = adapters.problem_for_version(version)
            report = validate(problem, sessions)
            if not report.is_publishable:
                raise PublishError("Resolve all clashes and unscheduled classes before publishing.", report.to_dict())
            TimetableVersion.objects.filter(pk=version.pk).update(
                status=TimetableVersion.Status.PUBLISHED, published_at=timezone.now(), published_by=user,
                validation=report.to_dict(), content_hash=adapters.content_hash(sessions))
        else:
            raise PublishError("Archived versions cannot be published. Clone it first.")
        pub = Publication.objects.create(institution_id=version.institution_id, timetable=version.timetable,
                                         version=version, effective_from=effective_from, published_by=user, note=note)
        from apps.notifications.services import notify_publication

        transaction.on_commit(lambda: notify_publication(pub))
        return pub


def clone(version: TimetableVersion, *, user, notes="") -> TimetableVersion:
    problem, sessions = adapters.problem_for_version(version)
    report = validate(problem, sessions)
    source = (TimetableVersion.Source.RESTORED if version.status != TimetableVersion.Status.DRAFT
              else TimetableVersion.Source.MANUAL)
    return create_version(version.timetable, sessions, problem, report, source=source, user=user, parent=version,
                          notes=notes or f"Copy of v{version.number}")


def active_publication(timetable, on_date):
    return timetable.publications.filter(effective_from__lte=on_date).select_related("version").order_by(
        "-effective_from", "-created_at").first()
