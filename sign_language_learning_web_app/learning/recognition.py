import math
from itertools import permutations

from .models import HandSignSample


def _points(hand, field):
    entries = hand[field]
    if not isinstance(entries, list) or len(entries) != 21:
        raise ValueError
    points = []
    for point in entries:
        coords = tuple(point[axis] for axis in "xyz")
        if any(type(value) not in (int, float) or abs(value) > 100 or not math.isfinite(value) for value in coords):
            raise ValueError
        points.append(coords)
    return points


def describe_pose(data):
    """Use a wrist origin and palm scale while retaining hand orientation."""
    try:
        hands = data["hands"]
        if not isinstance(hands, list) or not 1 <= len(hands) <= 2:
            return None
        features = []
        for hand in hands:
            world = _points(hand, "world_landmarks")
            frame = _points(hand, "landmarks")
            scale = math.dist(world[0], world[9])
            if scale < 1e-6:
                return None
            shape = [tuple((coord - origin) / scale for coord, origin in zip(point, world[0])) for point in world]
            features.append((shape, frame[0], math.dist(frame[0], frame[9])))
        return features
    except (KeyError, TypeError, ValueError):
        return None


def _pose_distance(attempt, reference):
    if len(attempt) != len(reference):
        return math.inf

    scores = []
    # Try either hand order and either signing side, with one flip for the entire pose.
    for ordered in permutations(reference):
        for flip in (1, -1):
            score = sum(
                math.dist((a[0] * flip, a[1], a[2]), b) ** 2
                for (shape_a, _, _), (shape_b, _, _) in zip(attempt, ordered)
                for a, b in zip(shape_a, shape_b)
            )
            score = math.sqrt(score / (21 * len(attempt)))
            if len(attempt) == 2:
                layouts = []
                for hands, direction in ((attempt, flip), (ordered, 1)):
                    _, first, scale_a = hands[0]
                    _, second, scale_b = hands[1]
                    scale = max((scale_a + scale_b) / 2, 0.01)
                    layouts.append(((second[0] - first[0]) * direction / scale, (second[1] - first[1]) / scale))
                score += 0.12 * math.dist(*layouts)
            scores.append(score)
    return min(scores)


def recognize_sign(attempt):
    pose = describe_pose(attempt)
    if pose is None:
        return None
    scores = {}
    for label, data in HandSignSample.objects.values_list("label", "landmarks").iterator():
        key = label.strip().casefold()
        if not key:
            continue
        reference = describe_pose(data)
        if reference is None:
            continue
        distance = _pose_distance(pose, reference)
        if key not in scores or distance < scores[key][0]:
            scores[key] = (distance, label)
    ranked = sorted(scores.values())
    if not ranked or ranked[0][0] > 0.50:
        return None
    if len(ranked) > 1 and ranked[0][0] + 0.04 >= ranked[1][0]:
        return None
    return ranked[0][1]


def matches_sign(attempt, target):
    label = recognize_sign(attempt)
    return label is not None and label.strip().casefold() == target.label.strip().casefold()
