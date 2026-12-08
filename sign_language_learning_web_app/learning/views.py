import json
import math
from datetime import datetime, time, timedelta
from io import BytesIO

from PIL import Image, ImageDraw, UnidentifiedImageError
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.db.models import Count, Q
from django.http import HttpResponse, JsonResponse
from django.db.models.functions import Lower, TruncDate
from django.db.models.deletion import ProtectedError
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST

from .models import HandSignSample, LearnerFeedback, LessonLevel
from .progress import resume_level


LEARNER_PAGES = {
    "home": {"title": "Home"},
    "lessons": {"title": "Lessons", "subtitle": "Build confidence one sign at a time."},
}

ADMIN_PAGES = {
    "curriculum": {"title": "Curriculum", "subtitle": "Create, organise, and publish the learning journey."},
    "appendix": {"title": "Appendix", "subtitle": "Manage supporting references, guides, and learning resources."},
}


def learner_page(request, page):
    context = {**LEARNER_PAGES[page], "active_page": page, "portal": "learner"}
    if page == "home":
        context["resume_level_id"] = resume_level(request)
    return render(request, f"learning/learner/{page}.html", context)


def _weekly_activity(learners):
    tz = timezone.get_current_timezone()
    start = timezone.localdate() - timedelta(days=6)
    end = start + timedelta(days=7)
    start_at = datetime.combine(start, time.min, tzinfo=tz)
    end_at = datetime.combine(end, time.min, tzinfo=tz)
    series = (
        ("learners", "Learner registrations", learners, "date_joined"),
        ("signs", "Hand sign samples", HandSignSample.objects.all(), "created_at"),
        ("feedback", "Feedback submissions", LearnerFeedback.objects.all(), "created_at"),
    )
    daily_counts = []
    peak = 0
    for key, label, records, field in series:
        counts = dict(
            records.filter(**{f"{field}__gte": start_at, f"{field}__lt": end_at})
            .annotate(day=TruncDate(field, tzinfo=tz)).values("day")
            .annotate(total=Count("pk")).order_by().values_list("day", "total")
        )
        peak = max(peak, max(counts.values(), default=0))
        daily_counts.append((key, label, counts))

    step = max(1, (peak + 3) // 4)
    scale = step * 4
    days = []
    for offset in range(7):
        day = start + timedelta(days=offset)
        bars = []
        for key, label, counts in daily_counts:
            count = counts.get(day, 0)
            bars.append({"key": key, "label": label, "count": count, "height": round(100 * count / scale)})
        days.append({"date": day, "bars": bars})
    return {
        "days": days,
        "labels": [(key, label) for key, label, _, _ in series],
        "ticks": [{"value": scale - step * tick, "height": 100 - tick * 25} for tick in range(5)],
        "scale": scale,
        "has_activity": peak > 0,
    }


@never_cache
@require_GET
def admin_dashboard(request):
    learners = get_user_model().objects.filter(is_staff=False)
    learner_counts = learners.aggregate(
        total=Count("pk"), enabled=Count("pk", filter=Q(is_active=True)),
    )
    level_counts = LessonLevel.objects.aggregate(
        published=Count("pk", filter=Q(published_at__isnull=False)),
        drafts=Count("pk", filter=Q(published_at__isnull=True)),
    )
    return render(request, "learning/admin/dashboard.html", {
        "title": "Dashboard",
        "portal": "admin",
        "active_page": "dashboard",
        "learner_counts": learner_counts,
        "level_counts": level_counts,
        "sign_count": HandSignSample.objects.count(),
        "feedback_count": LearnerFeedback.objects.count(),
        "recent_published": LessonLevel.objects.filter(published_at__isnull=False).order_by("-published_at", "-pk")[:3],
        "recent_drafts": LessonLevel.objects.filter(published_at__isnull=True).order_by("-pk")[:3],
        "recent_signs": HandSignSample.objects.only("label", "created_at")[:4],
        "recent_feedback": LearnerFeedback.objects.select_related("author")[:4],
        "weekly_activity": _weekly_activity(learners),
    })


def admin_page(request, page):
    context = {**ADMIN_PAGES[page], "active_page": page, "portal": "admin"}
    if page == "appendix":
        query = request.GET.get("q", "").strip()
        sort = request.GET.get("sort", "newest")
        ordering = {
            "newest": ("-created_at", "-id"),
            "oldest": ("created_at", "id"),
            "name_asc": (Lower("label").asc(), "id"),
            "name_desc": (Lower("label").desc(), "id"),
        }
        if sort not in ordering:
            sort = "newest"
        context.update({
            "samples": HandSignSample.objects.defer("image", "landmarks").filter(label__icontains=query).order_by(*ordering[sort]),
            "search_query": query,
            "sort_order": sort,
        })
    return render(request, f"learning/admin/{page}.html", context)


@require_POST
def save_hand_sign(request):
    label = request.POST.get("label", "").strip()
    uploaded = request.FILES.get("image")
    if not label or len(label) > 100:
        return JsonResponse({"error": "Enter a sign name of up to 100 characters."}, status=400)
    if not uploaded or uploaded.size > 10 * 1024 * 1024:
        return JsonResponse({"error": "Choose an image smaller than 10 MB."}, status=400)
    try:
        raw = uploaded.read()
        with Image.open(BytesIO(raw)) as image:
            if image.format not in ("JPEG", "PNG", "WEBP") or image.width * image.height > 20_000_000:
                raise ValueError
            image.verify()
            content_type = {"JPEG": "image/jpeg", "PNG": "image/png", "WEBP": "image/webp"}[image.format]
        data = json.loads(request.POST.get("landmarks", ""))
        hands = data["hands"]
        if data["model"] != "mediapipe-hand-landmarker-float16-v1" or not isinstance(hands, list) or not 1 <= len(hands) <= 2:
            raise ValueError
        for hand in hands:
            if hand["handedness"] not in ("Left", "Right"):
                raise ValueError
            for kind in ("landmarks", "world_landmarks"):
                points = hand[kind]
                if not isinstance(points, list) or len(points) != 21:
                    raise ValueError
                for point in points:
                    for axis in ("x", "y", "z"):
                        number = point[axis]
                        if isinstance(number, bool) or not isinstance(number, (int, float)) or not math.isfinite(number) or abs(number) > 100:
                            raise ValueError
    except (ValueError, KeyError, TypeError, json.JSONDecodeError, UnidentifiedImageError, OSError, Image.DecompressionBombError):
        return JsonResponse({"error": "The image or hand landmarks are invalid. Please try again."}, status=400)
    sample = HandSignSample.objects.create(label=label, image=raw, content_type=content_type, landmarks=data)
    return JsonResponse({"id": sample.pk}, status=201)


@require_GET
def hand_sign_image(request, pk):
    sample = get_object_or_404(HandSignSample, pk=pk)
    with Image.open(BytesIO(bytes(sample.image))) as image:
        image = image.convert("RGB")
        draw = ImageDraw.Draw(image)
        connections = [(0, 1), (1, 2), (2, 3), (3, 4), (0, 5), (5, 6), (6, 7), (7, 8), (5, 9), (9, 10), (10, 11), (11, 12), (9, 13), (13, 14), (14, 15), (15, 16), (13, 17), (17, 18), (18, 19), (19, 20), (0, 17)]
        for hand in sample.landmarks["hands"]:
            points = [(p["x"] * image.width, p["y"] * image.height) for p in hand["landmarks"]]
            for a, b in connections:
                draw.line([points[a], points[b]], fill="#42e2b5", width=max(2, image.width // 300))
            radius = max(3, image.width // 180)
            for x, y in points:
                draw.ellipse((x - radius, y - radius, x + radius, y + radius), fill="white")
        output = BytesIO()
        image.save(output, format="JPEG", quality=90)
    response = HttpResponse(output.getvalue(), content_type="image/jpeg")
    response["X-Content-Type-Options"] = "nosniff"
    return response


@require_POST
def delete_hand_sign(request, pk):
    sample = get_object_or_404(HandSignSample, pk=pk)
    try:
        sample.delete()
    except ProtectedError:
        messages.error(request, "This picture is used in a curriculum level. Remove it from any drafts before deleting it.")
    return redirect("learning:admin_appendix")
