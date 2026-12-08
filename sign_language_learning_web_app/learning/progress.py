from datetime import timedelta

from django.db.models import Count, F
from django.utils import timezone

from .models import LearnerLevelProgress, LearnerReviewItem, LessonActivity, LessonLevel


SESSION_POSITION_PREFIX = "lesson_position_"
SESSION_COMPLETED = "completed_levels"
REVIEW_AGAIN_AFTER = timedelta(days=7)


def review_items(learner):
    return LearnerReviewItem.objects.filter(learner=learner, activity__level__published_at__isnull=False)


def schedule_level_review(learner, activities, now):
    eligible = [activity for activity in activities if activity.kind != LessonActivity.Kind.IMITATE][:2]
    LearnerReviewItem.objects.bulk_create([
        LearnerReviewItem(learner=learner, activity=activity, due_at=now + timedelta(days=1))
        for activity in eligible
    ], ignore_conflicts=True)


def import_session_progress(request):
    """Carry existing learner-session progress into the account once."""
    completed = {pk for pk in request.session.get(SESSION_COMPLETED, []) if type(pk) is int and pk > 0}
    positions = {}
    for key in request.session.keys():
        if key.startswith(SESSION_POSITION_PREFIX):
            pk = key.removeprefix(SESSION_POSITION_PREFIX)
            position = request.session[key]
            if pk.isascii() and pk.isdecimal() and len(pk) <= 18 and type(position) is int and position >= 0:
                positions[int(pk)] = position
    if not completed and not positions:
        return

    levels = LessonLevel.objects.filter(
        pk__in=completed | positions.keys(), published_at__isnull=False,
    ).prefetch_related("activities")
    now = timezone.now()
    for level in levels:
        activities = list(level.activities.all())
        if not activities:
            continue
        position = min(positions.get(level.pk, len(activities)), len(activities))
        finished = level.pk in completed or position == len(activities)
        progress, _ = LearnerLevelProgress.objects.get_or_create(
            learner=request.user, level=level,
            defaults={"position": position, "completed_at": now if finished else None},
        )
        if finished and progress.completed_at:
            schedule_level_review(request.user, activities, now)
    request.session.pop(SESSION_COMPLETED, None)
    for pk in positions:
        request.session.pop(f"{SESSION_POSITION_PREFIX}{pk}", None)


def resume_level(request):
    if not request.user.is_authenticated:
        return None
    import_session_progress(request)
    return (
        request.user.lesson_progress.filter(level__published_at__isnull=False)
        .annotate(activity_count=Count("level__activities"))
        .filter(position__lt=F("activity_count"))
        .order_by("-updated_at", "-pk")
        .values_list("level_id", flat=True)
        .first()
    )
