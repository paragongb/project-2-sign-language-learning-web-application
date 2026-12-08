import json
import random

from django.db import transaction
from django.db.models import Count
from django.http import Http404, HttpResponseBadRequest, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_http_methods

from .models import ActivityPicture, HandSignSample, LessonActivity, LessonLevel
from .recognition import describe_pose, matches_sign


Kind = LessonActivity.Kind
RULES = {
    Kind.IMITATE: (1, 1, "Choose one sign picture and describe how to copy the pose."),
    Kind.SIGN: (1, 1, "Choose a reference for a sign that can be held still."),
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
        samples = HandSignSample.objects.only("id", "label", "landmarks").in_bulk(selected_ids)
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
    if kind == Kind.SIGN and describe_pose(samples[ids[0]].landmarks) is None:
        raise ValueError(f"The camera reference in activity {number} has no usable hand landmarks.")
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


def lessons(request):
    return render(request, "learning/learner/lessons.html", {
        "title": "Lessons", "portal": "learner", "active_page": "lessons",
        "levels": LessonLevel.objects.filter(published_at__isnull=False).annotate(activity_count=Count("activities")),
        "completed": request.session.get("completed_levels", []),
    })


def _correct(activity, pictures, answer):
    if activity.kind == Kind.IMITATE:
        return answer is True
    if activity.kind == Kind.SIGN:
        return matches_sign(answer, pictures[0].sample)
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


@require_http_methods(["GET", "POST"])
def play_level(request, pk):
    level = get_object_or_404(LessonLevel, pk=pk, published_at__isnull=False)
    activities = list(level.activities.all())
    if not activities:
        raise Http404
    session_key = f"lesson_position_{pk}"
    position = request.session.get(session_key, 0)
    complete = position >= len(activities)
    context = {
        "title": level.title, "portal": "learner", "active_page": "lessons",
        "level": level, "total": len(activities), "complete": complete,
    }
    if request.method == "POST" and request.POST.get("action") == "restart" and complete:
        request.session.pop(session_key, None)
        return redirect("learning:play_level", pk=pk)
    if complete:
        if request.method == "POST":
            return JsonResponse({"error": "This level is already complete. Reload the page to continue."}, status=409)
        return render(request, "learning/learner/play_level.html", context)

    activity = activities[position]
    pictures = list(activity.pictures.select_related("sample").defer("sample__image", "sample__landmarks"))
    if request.method == "POST":
        try:
            submitted = json.loads(request.POST.get("answer", ""))
            activity_id = int(request.POST.get("activity", ""))
        except (ValueError, RecursionError):
            return HttpResponseBadRequest("Invalid lesson answer.")
        if activity_id != activity.pk:
            return JsonResponse({"error": "This activity has already changed. Reload to continue."}, status=409)
        correct = _correct(activity, pictures, submitted)
        if correct:
            request.session[session_key] = position + 1
            if position + 1 == len(activities):
                completed = request.session.get("completed_levels", [])
                if pk not in completed:
                    request.session["completed_levels"] = [*completed, pk]
        return JsonResponse({"correct": correct})

    options = pictures[1:] if activity.kind == Kind.VARIATION else pictures.copy()
    random.shuffle(options)
    words = pictures.copy()
    random.shuffle(words)
    context.update({
        "activity": activity, "step": position + 1, "options": options,
        "words": words, "reference": pictures[0],
    })
    return render(request, "learning/learner/play_level.html", context)
