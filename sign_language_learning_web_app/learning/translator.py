import json
import re

from django.http import JsonResponse
from django.shortcuts import render
from django.urls import reverse
from django.views.decorators.http import require_GET, require_POST

from .models import HandSignSample, HandSignVideo
from .recognition import InvalidSequence, MAX_SEQUENCE_BYTES, closest_sign


TEXT_LIMIT = 300
MIN_TRANSLATION_MATCH_PERCENT = 50
WORD = re.compile(r"[^\W_]+(?:['’\-][^\W_]+)*")


def _normalize(word):
    return word.replace("’", "'").casefold()


@require_GET
def translation_page(request):
    return render(request, "learning/learner/translator.html", {
        "title": "Translator",
        "portal": "learner",
        "active_page": "translator",
        "text_limit": TEXT_LIMIT,
        "has_samples": HandSignSample.objects.exists(),
        "has_recognition_videos": HandSignVideo.objects.filter(features__isnull=False).exists(),
    })


@require_POST
def text_to_sign(request):
    text = request.POST.get("text", "").strip()
    if len(text) > TEXT_LIMIT:
        return JsonResponse({"error": f"Enter up to {TEXT_LIMIT} characters."}, status=400)
    if not text:
        return JsonResponse({"segments": []})

    phrases = {}
    for pk, label, video_pk in HandSignSample.objects.values_list("pk", "label", "motion_video__pk"):
        key = tuple(map(_normalize, WORD.findall(label)))
        if key and (key not in phrases or video_pk and not phrases[key][2]):
            phrases[key] = (pk, label, bool(video_pk))
    max_words = max(map(len, phrases), default=0)

    words = list(WORD.finditer(text))
    normalized = [_normalize(word.group()) for word in words]
    segments = []
    position = 0
    while position < len(words):
        for length in range(min(max_words, len(words) - position), 0, -1):
            sample = phrases.get(tuple(normalized[position:position + length]))
            if sample:
                pk, label, has_video = sample
                segment = {"label": label, "image": reverse("learning:hand_sign_image", args=[pk])}
                if has_video:
                    segment["video"] = reverse("learning:hand_sign_video", args=[pk])
                segments.append(segment)
                position += length
                break
        else:
            segments.append({"label": words[position].group(), "image": None})
            position += 1
    return JsonResponse({"segments": segments})


@require_POST
def sign_to_text(request):
    raw = request.POST.get("sequence", "")
    if len(raw) > MAX_SEQUENCE_BYTES:
        return JsonResponse({"error": "The landmark sequence is too large."}, status=400)
    try:
        label, match_percent = closest_sign(json.loads(raw))
        if match_percent is None or match_percent < MIN_TRANSLATION_MATCH_PERCENT:
            label = None
        return JsonResponse({"label": label, "match_percent": match_percent})
    except InvalidSequence as error:
        return JsonResponse({"error": str(error)}, status=400)
    except (ValueError, RecursionError):
        return JsonResponse({"error": "Invalid landmark sequence."}, status=400)
