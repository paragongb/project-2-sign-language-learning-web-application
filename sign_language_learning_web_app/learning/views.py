import json
import re
from datetime import datetime, time, timedelta
from io import BytesIO

from PIL import Image, ImageDraw, UnidentifiedImageError
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import Count, Exists, OuterRef, Q
from django.http import HttpResponse, JsonResponse
from django.db.models.functions import Lower, TruncDate
from django.db.models.deletion import ProtectedError
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST, require_safe

from .models import HandSignSample, HandSignVideo, LearnerFeedback, LessonLevel
from .progress import resume_level
from .recognition import (
    MAX_UPLOAD_FRAMES, MAX_UPLOAD_SEQUENCE_BYTES, InvalidSequence, motion_features, validate_sequence,
)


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
        videos = HandSignVideo.objects.filter(sample_id=OuterRef("pk"))
        context.update({
            "samples": HandSignSample.objects.defer("image", "landmarks")
            .annotate(has_video=Exists(videos), recognition_ready=Exists(videos.filter(features__isnull=False)))
            .filter(label__icontains=query).order_by(*ordering[sort]),
            "search_query": query,
            "sort_order": sort,
        })
    return render(request, f"learning/admin/{page}.html", context)


@require_POST
def save_hand_sign(request):
    label = request.POST.get("label", "").strip()
    video = request.FILES.get("video")
    poster = request.FILES.get("poster")
    if not label or len(label) > 100:
        return JsonResponse({"error": "Enter a sign name of up to 100 characters."}, status=400)
    if not video or not 0 < video.size <= 15 * 1024 * 1024:
        return JsonResponse({"error": "Choose a WebM or MP4 video up to 15 MB."}, status=400)
    if not poster or not 0 < poster.size <= 1024 * 1024:
        return JsonResponse({"error": "The video preview could not be saved."}, status=400)
    video_bytes = video.read()
    if video_bytes[4:8] == b"ftyp":
        content_type = "video/mp4"
    elif video_bytes.startswith(b"\x1a\x45\xdf\xa3") and b"\x42\x82\x84webm" in video_bytes[:4096]:
        content_type = "video/webm"
    else:
        return JsonResponse({"error": "Choose a valid WebM or MP4 video."}, status=400)

    landmarks_file = request.FILES.get("sequence")
    payload = landmarks_file.read(MAX_UPLOAD_SEQUENCE_BYTES + 1) if landmarks_file else request.POST.get("sequence", "")
    if len(payload) > MAX_UPLOAD_SEQUENCE_BYTES:
        return JsonResponse({"error": "The landmark sequence is too large."}, status=400)
    try:
        sequence = json.loads(payload)
        aspect, timeline = validate_sequence(sequence, max_frames=MAX_UPLOAD_FRAMES)
        raw = poster.read()
        with Image.open(BytesIO(raw)) as image:
            if image.format != "JPEG" or image.width * image.height > 2_000_000:
                raise ValueError
            image.verify()
    except InvalidSequence as error:
        return JsonResponse({"error": str(error)}, status=400)
    except (ValueError, RecursionError, UnidentifiedImageError, OSError, Image.DecompressionBombError):
        return JsonResponse({"error": "The video preview or landmark sequence is invalid."}, status=400)

    try:
        features = motion_features(aspect, timeline)
    except InvalidSequence:
        features = None
    preview_hands = next((frame["hands"] for frame in sequence["frames"] if frame["hands"]), [])
    with transaction.atomic():
        sample = HandSignSample.objects.create(
            label=label, image=raw, content_type="image/jpeg",
            landmarks={"model": sequence["model"], "hands": preview_hands},
        )
        HandSignVideo.objects.create(
            sample=sample, video=video_bytes, content_type=content_type, sequence=sequence, features=features,
        )
    recognition_ready = features is not None
    notice = "Sign video saved." if recognition_ready else "Sign video saved. Hand tracking was insufficient for recognition."
    messages.success(request, notice)
    return JsonResponse({"id": sample.pk, "recognition_ready": recognition_ready}, status=201)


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


@require_safe
def hand_sign_video(request, pk):
    video = get_object_or_404(HandSignVideo, sample_id=pk)
    content = bytes(video.video)
    size = len(content)
    requested = request.headers.get("Range")
    start, end, status = 0, size - 1, 200
    if requested:
        match = re.fullmatch(r"bytes=([0-9]{0,12})-([0-9]{0,12})", requested)
        if match and any(match.groups()):
            first, last = match.groups()
            if first:
                start, end = int(first), min(end, int(last)) if last else end
            else:
                start = max(0, size - int(last))
        else:
            start = size
        if start > end:
            return HttpResponse(status=416, headers={"Content-Range": f"bytes */{size}"})
        status = 206
    response = HttpResponse(
        content[start:end + 1] if request.method == "GET" else b"", content_type=video.content_type, status=status,
        headers={"Accept-Ranges": "bytes", "Content-Length": end - start + 1, "X-Content-Type-Options": "nosniff"},
    )
    if requested:
        response["Content-Range"] = f"bytes {start}-{end}/{size}"
    return response


@never_cache
@require_GET
def hand_sign_landmarks(request, pk):
    video = get_object_or_404(HandSignVideo.objects.only("sequence"), sample_id=pk)
    return JsonResponse({"frames": [
        {"time": frame["time"], "hands": [{"landmarks": hand["landmarks"]} for hand in frame["hands"]]}
        for frame in video.sequence["frames"]
    ]})


@require_POST
def delete_hand_sign(request, pk):
    sample = get_object_or_404(HandSignSample, pk=pk)
    try:
        sample.delete()
    except ProtectedError:
        messages.error(request, "This picture is used in a curriculum level. Remove it from any drafts before deleting it.")
    return redirect("learning:admin_appendix")
