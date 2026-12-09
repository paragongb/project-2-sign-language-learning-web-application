import math
from bisect import bisect_right
from statistics import median

from .models import HandSignVideo


MODEL = "mediapipe-hand-landmarker-float16-v1"
MAX_SEQUENCE_BYTES = 420_000
MAX_UPLOAD_FRAMES = 720
MAX_UPLOAD_SEQUENCE_BYTES = 3_500_000
LANDMARK_COUNT = 21
HAND_VECTOR_SIZE = 2 + 3 * LANDMARK_COUNT
STEPS = 16
MIN_MOVEMENT = 0.17
MIN_TRACK_DURATION_MS = 250
MAX_TILT = math.radians(30)
MAX_REACH_SCALE = 1.8
BOUNDARY_TRIMS = ((2, 0), (0, 2), (4, 0), (0, 4), (2, 2))
BOUNDARY_TRIM_COST = 0.012
WRIST_WEIGHT = 0.65


class InvalidSequence(ValueError):
    pass


def _points(hand, field):
    points = hand[field]
    if not isinstance(points, list) or len(points) != LANDMARK_COUNT:
        raise ValueError
    coordinates = [tuple(point[axis] for axis in "xyz") for point in points]
    if any(type(value) not in (int, float) or not (-100 <= value <= 100)
           for point in coordinates for value in point):
        raise ValueError
    return coordinates


def _hand_features(screen, world, aspect):
    wrist = (screen[0][0] * aspect, screen[0][1])
    palm = math.dist(wrist, (screen[9][0] * aspect, screen[9][1]))
    size = math.dist(world[0], world[9])
    if size < 1e-6 or palm < 0.005:
        raise ValueError
    shape = tuple((value - start) / (size * math.sqrt(LANDMARK_COUNT))
                  for point in world for value, start in zip(point, world[0]))
    if any(abs(value) > 5 for value in shape):
        raise ValueError
    return wrist, palm, shape


def validate_sequence(data, *, max_frames=64):
    """Read the timestamped coordinates, including frames with no detections."""
    try:
        if data["model"] != MODEL:
            raise ValueError
        width, height = data["width"], data["height"]
        if any(type(size) is not int or not 1 <= size <= 8192 for size in (width, height)):
            raise ValueError
        aspect = width / height
        if not 0.2 <= aspect <= 5:
            raise ValueError
        frames = data["frames"]
        if not isinstance(frames, list) or not 1 <= len(frames) <= max_frames:
            raise ValueError
        timeline = []
        previous_time = -1
        for frame in frames:
            timestamp = frame["time"]
            if type(timestamp) is not int or not previous_time < timestamp <= 6200:
                raise ValueError
            previous_time = timestamp
            hands = frame["hands"]
            if not isinstance(hands, list) or len(hands) > 2:
                raise ValueError
            points = []
            for hand in hands:
                side = hand["handedness"]
                if side not in ("Left", "Right"):
                    raise ValueError
                points.append((side, _points(hand, "landmarks"), _points(hand, "world_landmarks")))
            timeline.append((timestamp, points))
    except (KeyError, TypeError, ValueError, OverflowError):
        raise InvalidSequence("The hand landmark sequence is invalid.") from None
    return aspect, timeline


def describe_motion(data, *, max_frames=64):
    return motion_features(*validate_sequence(data, max_frames=max_frames))


def motion_features(aspect, timeline):
    """Keep hand shape and wrist travel in a single, ordered clip descriptor."""
    tracks = {}
    for timestamp, hands in timeline:
        if not hands:
            continue
        try:
            by_side = {side: _hand_features(screen, world, aspect) for side, screen, world in hands}
        except ValueError:
            continue
        if len(hands) != len(by_side):
            continue
        sides = tuple(sorted(by_side))
        tracks.setdefault(sides, []).append((timestamp, [by_side[side] for side in sides]))

    if not tracks:
        raise InvalidSequence("No hands were detected in the clip.")
    sides, track = max(tracks.items(), key=lambda item: len(item[1]))
    sampled_times = [time for time, _ in track]
    duration = sampled_times[-1] - sampled_times[0]
    # Measure coverage during the tracked movement, including any drops inside it.
    active_frames = sum(sampled_times[0] <= time <= sampled_times[-1] for time, _ in timeline)
    if len(track) < 6 or len(track) < 0.7 * active_frames or duration < MIN_TRACK_DURATION_MS or any(
        end - start > 450 for start, end in zip(sampled_times, sampled_times[1:])
    ):
        raise InvalidSequence("Keep the same hands in view for the whole sign and try again.")

    palm_size = median(palm for _, hands in track for _, palm, _ in hands)
    origin = tuple(sum(wrist[axis] for wrist, _, _ in track[0][1]) / len(sides) for axis in (0, 1))
    vectors = []
    for _, hands in track:
        vector = []
        for wrist, _, shape in hands:
            vector.extend((value - start) * 0.6 / palm_size for value, start in zip(wrist, origin))
            vector.extend(shape)
        vectors.append(vector)

    if max(math.dist(vectors[0], vector) for vector in vectors) < MIN_MOVEMENT:
        raise InvalidSequence("Show the movement of the sign so it can be recognized.")

    # Resample by elapsed time. Dynamic time warping can then handle different signing speeds.
    return {"hands": len(sides), "points": _resample_motion(vectors, sampled_times)}


def _resample_motion(vectors, times):
    duration = times[-1] - times[0]
    points = []
    for index in range(STEPS):
        target = times[0] + index * duration / (STEPS - 1)
        left = min(bisect_right(times, target) - 1, len(vectors) - 2)
        fraction = (target - times[left]) / (times[left + 1] - times[left])
        points.append([round(a + fraction * (b - a), 4) for a, b in zip(vectors[left], vectors[left + 1])])
    return points


def _sequence_distance(attempt, reference):
    previous = [0, *[math.inf] * STEPS]
    for index, frame in enumerate(attempt, 1):
        current = [math.inf] * (STEPS + 1)
        for column in range(max(1, index - 3), min(STEPS, index + 3) + 1):
            distance = math.dist(frame, reference[column - 1])
            current[column] = distance + min(previous[column], current[column - 1], previous[column - 1])
        previous = current
    return previous[-1] / STEPS


def _mirror_motion(points):
    mirrored = []
    for frame in points:
        mirrored_frame = []
        # Reflection swaps the left and right hands in the descriptor's sorted order.
        for start in reversed(range(0, len(frame), HAND_VECTOR_SIZE)):
            wrist_x, wrist_y, *shape = frame[start:start + HAND_VECTOR_SIZE]
            shape[::3] = [-x for x in shape[::3]]
            mirrored_frame.extend((-wrist_x, wrist_y, *shape))
        mirrored.append(mirrored_frame)
    return mirrored


def _wrist_travel(points):
    initial = points[0]
    return max(
        math.hypot(frame[index] - initial[index], frame[index + 1] - initial[index + 1])
        for frame in points[1:]
        for index in range(0, len(initial), HAND_VECTOR_SIZE)
    )


def _match_distance(attempt, reference, hand_scale):
    direct = _sequence_distance(attempt, reference) / hand_scale
    if direct == 0:
        return direct

    travel, reference_travel = _wrist_travel(attempt), _wrist_travel(reference)
    reach_scale = 1.0
    # Keep small wrist drift from becoming a full movement in a handshape sign.
    if min(travel, reference_travel) >= MIN_MOVEMENT:
        reach_scale = max(1 / MAX_REACH_SCALE, min(MAX_REACH_SCALE, reference_travel / travel))
    wrists = range(0, len(attempt[0]), HAND_VECTOR_SIZE)
    xy_offsets = [offset for wrist in wrists for offset in (wrist, *range(wrist + 2, wrist + HAND_VECTOR_SIZE, 3))]
    aligned = [frame.copy() for frame in attempt]
    initial = attempt[0]
    for frame in aligned:
        for wrist in wrists:
            for axis in (wrist, wrist + 1):
                frame[axis] = initial[axis] + reach_scale * (frame[axis] - initial[axis])

    # Fit one bounded rotation for the whole sign so changes in orientation still matter.
    dot = cross = 0.0
    for frame, target in zip(aligned, reference):
        for x in xy_offsets:
            y = x + 1
            dot += frame[x] * target[x] + frame[y] * target[y]
            cross += frame[x] * target[y] - frame[y] * target[x]
    angle = max(-MAX_TILT, min(MAX_TILT, math.atan2(cross, dot)))
    penalty = 0.20 * (abs(angle) + abs(math.log(reach_scale)))
    if penalty == 0 or penalty >= direct:
        return direct

    cosine, sine = math.cos(angle), math.sin(angle)
    for frame in aligned:
        for x in xy_offsets:
            y = x + 1
            frame[x], frame[y] = cosine * frame[x] - sine * frame[y], sine * frame[x] + cosine * frame[y]
    return min(direct, _sequence_distance(aligned, reference) / hand_scale + penalty)


def _boundary_variants(points):
    # The fallback gives hand shape more weight when entering or leaving the pose changes the wrist path.
    weighted = [
        [value * WRIST_WEIGHT if axis % HAND_VECTOR_SIZE < 2 else value for axis, value in enumerate(frame)]
        for frame in points
    ]
    trims = []
    for head, tail in BOUNDARY_TRIMS:
        window = weighted[head:STEPS - tail]
        if max(math.dist(window[0], frame) for frame in window[1:]) < MIN_MOVEMENT:
            continue
        hand_count = len(window[0]) // HAND_VECTOR_SIZE
        origin = [sum(window[0][axis::HAND_VECTOR_SIZE]) / hand_count for axis in (0, 1)]
        centered = [
            [value - origin[axis % HAND_VECTOR_SIZE] if axis % HAND_VECTOR_SIZE < 2 else value
             for axis, value in enumerate(frame)]
            for frame in window
        ]
        trims.append((_resample_motion(centered, range(len(centered))), (head + tail) * BOUNDARY_TRIM_COST))
    return weighted, trims


def _reference_distance(attempts, reference, hand_scale):
    distance = min(_match_distance(points, reference, hand_scale) for points, _ in attempts)
    if distance == 0:
        return distance

    # Let one clip have extra movement at its edges while requiring a full comparison to the other clip.
    reference, reference_trims = _boundary_variants(reference)
    for _, (attempt, attempt_trims) in attempts:
        distance = min(distance, _match_distance(attempt, reference, hand_scale))
        for trimmed, cost in attempt_trims:
            if cost < distance:
                distance = min(distance, cost + _match_distance(trimmed, reference, hand_scale))
        for trimmed, cost in reference_trims:
            if cost < distance:
                distance = min(distance, cost + _match_distance(attempt, trimmed, hand_scale))
    return distance


def _motion_scores(attempt):
    descriptor = describe_motion(attempt)
    hand_count = descriptor["hands"]
    points = descriptor["points"]
    attempts = [(motion, _boundary_variants(motion)) for motion in (points, _mirror_motion(points))]
    hand_scale = math.sqrt(hand_count)
    scores = {}
    references = HandSignVideo.objects.filter(features__isnull=False).values_list("sample__label", "features")
    for label, reference in references.iterator():
        if hand_count != reference["hands"]:
            continue
        key = label.strip().casefold()
        distance = _reference_distance(attempts, reference["points"], hand_scale)
        if key not in scores or distance < scores[key][0]:
            scores[key] = (distance, label)
    return scores


def _match_percent(distance):
    return round(100 * math.exp(-distance))


def closest_sign(attempt):
    """Return the closest saved label and its similarity percentage."""
    best = min(_motion_scores(attempt).values(), default=None)
    return (best[1], _match_percent(best[0])) if best else (None, None)


def recognize_sign(attempt, *, target=None):
    """Apply the lesson recognition rules and score the target or closest example."""
    scores = _motion_scores(attempt)
    ranked = sorted(scores.values())
    best = ranked[0] if ranked else None
    comparison = best if target is None else scores.get(target.strip().casefold())
    match_percent = _match_percent(comparison[0]) if comparison else None
    if best is None or best[0] > 0.45:
        return None, match_percent
    if len(ranked) > 1 and ranked[1][0] - best[0] <= 0.055:
        return None, match_percent
    return best[1], match_percent


def has_video_for(label):
    return HandSignVideo.objects.filter(sample__label__iexact=label.strip(), features__isnull=False).exists()
