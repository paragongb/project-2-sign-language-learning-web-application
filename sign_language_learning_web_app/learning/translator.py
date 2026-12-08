import json
import re

from django.http import JsonResponse
from django.shortcuts import render
from django.urls import reverse
from django.views.decorators.http import require_GET, require_POST

from .models import HandSignSample
from .recognition import recognize_sign


TEXT_LIMIT = 300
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
    })


@require_POST
def text_to_sign(request):
    text = request.POST.get("text", "").strip()
    if len(text) > TEXT_LIMIT:
        return JsonResponse({"error": f"Enter up to {TEXT_LIMIT} characters."}, status=400)
    if not text:
        return JsonResponse({"segments": []})

    phrases = {}
    for pk, label in HandSignSample.objects.values_list("pk", "label"):
        key = tuple(map(_normalize, WORD.findall(label)))
        if key:
            phrases.setdefault(key, (pk, label))
    max_words = max(map(len, phrases), default=0)

    words = list(WORD.finditer(text))
    normalized = [_normalize(word.group()) for word in words]
    segments = []
    position = 0
    while position < len(words):
        for length in range(min(max_words, len(words) - position), 0, -1):
            sample = phrases.get(tuple(normalized[position:position + length]))
            if sample:
                pk, label = sample
                segments.append({"label": label, "image": reverse("learning:hand_sign_image", args=[pk])})
                position += length
                break
        else:
            segments.append({"label": words[position].group(), "image": None})
            position += 1
    return JsonResponse({"segments": segments})


@require_POST
def sign_to_text(request):
    raw = request.POST.get("pose", "")
    if len(raw) > 16_000:
        return JsonResponse({"error": "Invalid hand landmarks."}, status=400)
    try:
        pose = json.loads(raw)
    except (ValueError, RecursionError):
        return JsonResponse({"error": "Invalid hand landmarks."}, status=400)
    return JsonResponse({"label": recognize_sign(pose)})
