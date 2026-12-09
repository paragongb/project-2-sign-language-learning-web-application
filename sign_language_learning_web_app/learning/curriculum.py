import json
import random

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Count
from django.db.models.functions import Coalesce
from django.http import Http404, HttpResponseBadRequest, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_http_methods, require_POST

from .models import ActivityPicture, HandSignSample, HandSignVideo, LearnerLevelProgress, LearnerReviewItem, LessonActivity, LessonLevel
from .progress import (
    REVIEW_AGAIN_AFTER, SESSION_COMPLETED, SESSION_POSITION_PREFIX, import_session_progress,
    review_items, schedule_level_review,
)
from .recognition import InvalidSequence, MAX_SEQUENCE_BYTES, has_video_for, recognize_sign


Kind = LessonActivity.Kind
RULES = {
    Kind.IMITATE: (1, 1, "Choose one sign picture and describe how to copy the pose."),
    Kind.SIGN: (1, 1, "Choose a reference with a motion clip in Appendix."),
    Kind.MATCH: (2, 6, "Choose pictures with different sign names."),
    Kind.SENTENCE: (2, 8, "Enter a phrase and choose its sign pictures in the correct order."),
    Kind.VARIATION: (3, 6, "Choose the reference first, another picture of the same sign second, and different signs for the remaining choices."),
}


def _activity_input(rows, *, publish):
    if not isinstance(rows, list) or len(rows) > 20:
        raise ValueError("A level can have up to 20 activities.")
    for number, row in enumerate(rows, 1):
        if not isinstance(row, dict) or not isinstance(row.get("kind"), str) or row["kind"] not in RULES:
            raise ValueError(f"Choose a valid type for activity {number}.")
        ids = row.get("sample_ids")
        _, maximum, _ = RULES[row["kind"]]
        if not isinstance(ids, list) or len(ids) > maximum or any(
            pk is not None and (type(pk) is not int or not 1 <= pk <= 2**63 - 1)
            for pk in ids
        ):
            raise ValueError(f"Activity {number} has invalid picture selections.")
        selected_ids = [pk for pk in ids if pk is not None]
        samples = HandSignSample.objects.only("id", "label").in_bulk(selected_ids)
        if any(pk not in samples for pk in selected_ids):
            raise ValueError(f"One of the pictures in activity {number} is no longer available.")
        prompt = row.get("prompt", "")
        if not isinstance(prompt, str) or len(prompt.strip()) > 240:
            raise ValueError(f"Activity {number} needs a prompt of 240 characters or fewer.")
        prompt = prompt.strip()
        if publish:
            _validate_publishable_activity(number, row["kind"], ids, samples, prompt)
        yield row["kind"], prompt, ids


def _validate_publishable_activity(number, kind, ids, samples, prompt):
    minimum, maximum, hint = RULES[kind]
    if len(ids) < minimum or None in ids:
        raise ValueError(f"Activity {number} needs {minimum}–{maximum} sign pictures. Fill or remove every empty picture slot.")
    labels = [samples[pk].label.strip().casefold() for pk in ids]
    if kind == Kind.MATCH and len(set(labels)) != len(labels):
        raise ValueError(f"Activity {number} needs a different sign name for each picture.")
    if kind == Kind.VARIATION and (
        len(set(ids)) != len(ids) or labels[0] != labels[1] or labels[0] in labels[2:]
    ):
        raise ValueError(f"Activity {number}. {hint}")
    if kind == Kind.SIGN and not has_video_for(samples[ids[0]].label):
        raise ValueError(f"Upload a video in Appendix for activity {number}'s sign before publishing.")
    if kind == Kind.SENTENCE and not prompt:
        raise ValueError(f"Enter the phrase for activity {number}.")
    if kind == Kind.IMITATE and not prompt:
        raise ValueError(f"Enter the sign description for activity {number}.")


@require_http_methods(["GET", "POST"])
def level_editor(request, pk=None):
    level = get_object_or_404(LessonLevel, pk=pk, published_at__isnull=True) if pk else None
    title = level.title if level else ""
    description = level.description if level else ""
    rows = [
        {"kind": activity.kind, "prompt": activity.prompt, "sample_ids": [picture.sample_id for picture in activity.pictures.all()]}
        for activity in level.activities.prefetch_related("pictures")
    ] if level else []
    error = ""
    if request.method == "POST":
        title = request.POST.get("title", "").strip()
        description = request.POST.get("description", "").strip()
        publish = request.POST.get("action") == "publish"
        try:
            rows = json.loads(request.POST.get("activities", "[]"))
            if not title or len(title) > 100 or len(description) > 240:
                raise ValueError("Enter a level title and keep the description within 240 characters.")
            activities = list(_activity_input(rows, publish=publish))
            if publish and not activities:
                raise ValueError("Add at least one activity before publishing.")
            with transaction.atomic():
                if level:
                    level = get_object_or_404(LessonLevel.objects.select_for_update(), pk=level.pk, published_at__isnull=True)
                else:
                    level = LessonLevel()
                level.title = title
                level.description = description
                if publish:
                    level.published_at = timezone.now()
                level.save()
                level.activities.all().delete()
                for position, (kind, prompt, ids) in enumerate(activities, 1):
                    activity = level.activities.create(kind=kind, prompt=prompt, position=position)
                    ActivityPicture.objects.bulk_create([
                        ActivityPicture(activity=activity, sample_id=sample_id, position=index)
                        for index, sample_id in enumerate(ids, 1)
                    ])
        except json.JSONDecodeError:
            error = "The activity list could not be read. Please add your activities again."
        except ValueError as exc:
            error = str(exc)
        else:
            if publish:
                return redirect("learning:admin_curriculum")
            return redirect("learning:edit_level", pk=level.pk)
    return render(request, "learning/admin/curriculum.html", {
        "title": "Curriculum", "portal": "admin", "active_page": "curriculum",
        "level": level, "levels": LessonLevel.objects.all(),
        "level_title": title, "description": description, "error": error,
        "activity_types": [
            {"kind": kind.value, "label": kind.label, "min": minimum, "max": maximum, "hint": hint}
            for kind, (minimum, maximum, hint) in RULES.items()
        ],
        "editor_state": rows,
        "sample_options": [
            {"id": pk, "label": label, "image": reverse("learning:hand_sign_image", args=[pk])}
            for pk, label in HandSignSample.objects.order_by("label", "pk").values_list("pk", "label")
        ],
    }, status=400 if error else 200)


@require_POST
def delete_level(request, pk):
    with transaction.atomic():
        level = get_object_or_404(LessonLevel.objects.select_for_update(), pk=pk)
        level.delete()
    messages.success(request, f'“{level.title}” was deleted.')
    return redirect("learning:admin_curriculum")


def lessons(request):
    context = {
        "title": "Lessons", "portal": "learner", "active_page": "lessons",
        "levels": LessonLevel.objects.filter(published_at__isnull=False).annotate(activity_count=Count("activities")),
        "completed": request.session.get(SESSION_COMPLETED, []),
    }
    if request.user.is_authenticated:
        import_session_progress(request)
        progress = list(request.user.lesson_progress.values_list("level_id", "position", "completed_at"))
        context["completed"] = {level_id for level_id, _, completed_at in progress if completed_at}
        context["started"] = {level_id for level_id, position, _ in progress if position}
        due = review_items(request.user).filter(due_at__lte=timezone.now()).select_related("activity__level")
        context["review_count"] = due.count()
        context["review_queue"] = due.order_by("due_at", "pk")[:5]
    return render(request, "learning/learner/lessons.html", context)


def _correct(activity, pictures, answer):
    if activity.kind == Kind.IMITATE:
        return answer is True
    if activity.kind == Kind.VARIATION:
        return type(answer) is int and answer == pictures[1].pk
    if activity.kind == Kind.MATCH:
        return isinstance(answer, dict) and all(type(pk) is int for pk in answer.values()) and answer == {
            str(picture.pk): picture.pk for picture in pictures
        }
    labels = {picture.pk: picture.sample.label.strip().casefold() for picture in pictures}
    return (
        isinstance(answer, list)
        and len(answer) == len(pictures)
        and all(type(pk) is int for pk in answer)
        and set(answer) == labels.keys()
        and [labels[pk] for pk in answer] == list(labels.values())
    )


def _activity_pictures(activity):
    pictures = list(activity.pictures.select_related("sample").defer("sample__image", "sample__landmarks"))
    if not pictures:
        raise Http404
    return pictures


def _check_submission(request, activity, pictures):
    try:
        raw = request.POST.get("answer", "")
        if len(raw) > MAX_SEQUENCE_BYTES:
            raise ValueError
        submitted = json.loads(raw)
        activity_id = int(request.POST.get("activity", ""))
    except (ValueError, RecursionError):
        return None, HttpResponseBadRequest("Invalid lesson answer.")
    if activity_id != activity.pk:
        return None, _stale_activity()
    try:
        if activity.kind == Kind.SIGN:
            target = pictures[0].sample.label.strip().casefold()
            label, match_percent = recognize_sign(submitted, target=target)
            correct = label is not None and label.strip().casefold() == target
            return {"correct": correct, "match_percent": match_percent}, None
        return {"correct": _correct(activity, pictures, submitted)}, None
    except InvalidSequence as error:
        return None, JsonResponse({"error": str(error)}, status=400)


def _stale_activity():
    return JsonResponse({"error": "This activity has already changed. Reload to continue."}, status=409)


def _render_activity(request, context, activity, pictures):
    options = pictures[1:] if activity.kind == Kind.VARIATION else pictures.copy()
    random.shuffle(options)
    words = pictures.copy()
    random.shuffle(words)
    context.update({
        "activity": activity, "options": options, "words": words, "reference": pictures[0],
    })
    if activity.kind == Kind.IMITATE:
        context["reference_has_video"] = HandSignVideo.objects.filter(sample_id=pictures[0].sample_id).exists()
    return render(request, "learning/learner/play_level.html", context)


def _record_lesson_answer(learner, level, activities, activity, position, result):
    correct = result["correct"]
    progress, _ = LearnerLevelProgress.objects.get_or_create(learner=learner, level=level)
    now = timezone.now()
    updates = {"position": position + int(correct), "updated_at": now}
    finished = correct and position + 1 == len(activities)
    if finished:
        updates["completed_at"] = Coalesce("completed_at", now)

    with transaction.atomic():
        if not LearnerLevelProgress.objects.filter(pk=progress.pk, position=position).update(**updates):
            return _stale_activity()
        if finished:
            schedule_level_review(learner, activities, now)
        elif not correct and activity.kind != Kind.IMITATE:
            LearnerReviewItem.objects.update_or_create(
                learner=learner, activity=activity, defaults={"due_at": now},
            )
    return JsonResponse(result)


@require_http_methods(["GET", "POST"])
def play_level(request, pk):
    level = get_object_or_404(LessonLevel, pk=pk, published_at__isnull=False)
    activities = list(level.activities.all())
    if not activities:
        raise Http404
    session_key = f"{SESSION_POSITION_PREFIX}{pk}"
    authenticated = request.user.is_authenticated
    if authenticated:
        import_session_progress(request)
        progress = request.user.lesson_progress.filter(level=level).first()
        position = progress.position if progress else 0
    else:
        position = request.session.get(session_key, 0)
    complete = position >= len(activities)
    context = {
        "title": level.title, "portal": "learner", "active_page": "lessons",
        "level": level, "total": len(activities), "complete": complete,
        "next_url": reverse("learning:play_level", args=[pk]),
    }
    if request.method == "POST" and request.POST.get("action") == "restart" and complete:
        if authenticated:
            LearnerLevelProgress.objects.filter(pk=progress.pk, position=position).update(
                position=0, updated_at=timezone.now(),
            )
        else:
            request.session.pop(session_key, None)
        return redirect("learning:play_level", pk=pk)
    if complete:
        if request.method == "POST":
            return JsonResponse({"error": "This level is already complete. Reload the page to continue."}, status=409)
        return render(request, "learning/learner/play_level.html", context)

    activity = activities[position]
    pictures = _activity_pictures(activity)
    camera_unavailable = activity.kind == Kind.SIGN and not has_video_for(pictures[0].sample.label)
    context["camera_unavailable"] = camera_unavailable
    if request.method == "POST":
        if camera_unavailable:
            if request.POST.get("action") != "skip" or request.POST.get("activity") != str(activity.pk):
                return _stale_activity()
            result = {"correct": True}
        else:
            result, error = _check_submission(request, activity, pictures)
            if error is not None:
                return error
        if authenticated:
            response = _record_lesson_answer(request.user, level, activities, activity, position, result)
            return redirect("learning:play_level", pk=pk) if camera_unavailable and response.status_code == 200 else response
        if result["correct"]:
            request.session[session_key] = position + 1
            if position + 1 == len(activities):
                completed = request.session.get(SESSION_COMPLETED, [])
                if pk not in completed:
                    request.session[SESSION_COMPLETED] = [*completed, pk]
        return redirect("learning:play_level", pk=pk) if camera_unavailable else JsonResponse(result)

    context["step"] = position + 1
    return _render_activity(request, context, activity, pictures)


@login_required(login_url="learning:login")
@require_http_methods(["GET", "POST"])
def review_activity(request, pk):
    items = review_items(request.user)
    item = get_object_or_404(items.select_related("activity__level"), pk=pk)
    queue_url = reverse("learning:lessons") + "#review"
    now = timezone.now()
    if item.due_at > now:
        return _stale_activity() if request.method == "POST" else redirect(queue_url)

    activity = item.activity
    pictures = _activity_pictures(activity)
    camera_unavailable = activity.kind == Kind.SIGN and not has_video_for(pictures[0].sample.label)
    if request.method == "POST":
        if camera_unavailable:
            if request.POST.get("action") != "skip" or request.POST.get("activity") != str(activity.pk):
                return _stale_activity()
            items.filter(pk=pk, due_at=item.due_at).update(due_at=now + REVIEW_AGAIN_AFTER)
            return redirect(queue_url)
        result, error = _check_submission(request, activity, pictures)
        if error is not None:
            return error
        due_at = now + REVIEW_AGAIN_AFTER if result["correct"] else item.due_at
        if not items.filter(pk=pk, due_at=item.due_at).update(due_at=due_at):
            return _stale_activity()
        return JsonResponse(result)

    return _render_activity(request, {
        "title": "Review", "portal": "learner", "active_page": "lessons",
        "level": activity.level, "is_review": True, "next_url": queue_url, "camera_unavailable": camera_unavailable,
    }, activity, pictures)
