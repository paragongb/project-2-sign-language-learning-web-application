import json
import math
from datetime import timedelta
from io import BytesIO
from unittest.mock import patch
from urllib.error import URLError

from PIL import Image
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.http import HttpResponse
from django.template.loader import get_template
from django.test import Client, SimpleTestCase, TestCase, override_settings
from django.urls import resolve, reverse
from django.utils import timezone

from .middleware import ADMIN_SESSION_COOKIE
from .models import HandSignSample, HandSignVideo, LearnerFeedback, LearnerLevelProgress, LearnerReviewItem, LessonActivity, LessonLevel
from .recognition import MODEL, describe_motion, recognize_sign


def sign_sequence(dx=0, dy=0, *, frame_count=9, frame_ms=100):
    points = [{"x": 0.4 + index * 0.006, "y": 0.5 - index * 0.003, "z": 0} for index in range(21)]
    return {
        "model": MODEL, "width": 640, "height": 480,
        "frames": [
            {"time": index * frame_ms, "hands": [{"handedness": "Right", "world_landmarks": points, "landmarks": [
                {**point, "x": point["x"] + dx * index / (frame_count - 1),
                 "y": point["y"] + dy * index / (frame_count - 1)} for point in points
            ]}]}
            for index in range(frame_count)
        ],
    }


def mirror_sign_sequence(sequence):
    opposite = {"Left": "Right", "Right": "Left"}
    return {**sequence, "frames": [
        {**frame, "hands": [
            {**hand, "handedness": opposite[hand["handedness"]],
             "landmarks": [{**point, "x": 1 - point["x"]} for point in hand["landmarks"]],
             "world_landmarks": [{**point, "x": -point["x"]} for point in hand["world_landmarks"]]}
            for hand in frame["hands"]
        ]}
        for frame in sequence["frames"]
    ]}


def attach_video(sample, sequence):
    return HandSignVideo.objects.create(
        sample=sample, video=b"clip", content_type="video/mp4",
        sequence=sequence, features=describe_motion(sequence),
    )


def force_staff_login(client, user):
    staff_client = Client()
    staff_client.force_login(user)
    key = staff_client.cookies[settings.SESSION_COOKIE_NAME].value
    response = HttpResponse()
    response.set_signed_cookie(ADMIN_SESSION_COOKIE, key)
    client.cookies.update(response.cookies)

class FoundationPageTests(SimpleTestCase):
    def assert_page_is_configured(self, route_name, template_name):
        path = reverse(f"learning:{route_name}")
        match = resolve(path)
        self.assertIsNotNone(match.func)
        self.assertIsNotNone(get_template(template_name))

    def test_learner_pages_are_configured(self):
        pages = ["home", "lessons", "translator", "dictionary", "account"]
        for page in pages:
            with self.subTest(page=page):
                self.assert_page_is_configured(page, f"learning/learner/{page}.html")

    def test_admin_pages_are_configured(self):
        pages = {
            "admin_dashboard": "dashboard",
            "admin_curriculum": "curriculum",
            "admin_appendix": "appendix",
            "admin_accounts": "accounts",
            "admin_reports": "reports",
        }
        for route_name, page in pages.items():
            with self.subTest(page=page):
                self.assert_page_is_configured(route_name, f"learning/admin/{page}.html")


class HandSignSampleTests(TestCase):
    def setUp(self):
        force_staff_login(self.client, get_user_model().objects.create_user("appendix-staff", is_staff=True))
        image = BytesIO()
        Image.new("RGB", (32, 32), "white").save(image, format="JPEG")
        self.image = image.getvalue()
        points = [{"x": 0.5, "y": 0.5, "z": 0.0} for _ in range(21)]
        self.landmarks = {"model": "mediapipe-hand-landmarker-float16-v1", "hands": [{"handedness": "Left", "landmarks": points, "world_landmarks": points}]}
        self.clip = b"\x00\x00\x00\x14ftypisom\x00\x00\x00\x00isom"

    def upload_video(self, sequence, *, label="Hello"):
        return self.client.post(reverse("learning:save_hand_sign"), {
            "label": label, "poster": SimpleUploadedFile("sign.jpg", self.image, content_type="image/jpeg"),
            "video": SimpleUploadedFile("sign.mp4", self.clip, content_type="video/mp4"),
            "sequence": SimpleUploadedFile(
                "landmarks.json", json.dumps(sequence).encode(), content_type="application/json",
            ),
        })

    def test_save_and_retrieve_video_and_ordered_landmarks(self):
        appendix = self.client.get(reverse("learning:admin_appendix"))
        self.assertContains(appendix, 'id="video-upload" type="file"')
        self.assertNotContains(appendix, "Open camera")
        self.assertNotContains(appendix, "Record sign")
        sequence = sign_sequence(dy=0.22, frame_count=120, frame_ms=33)
        sequence["frames"][0]["hands"] = []
        sequence["frames"][32]["hands"] = []
        response = self.upload_video(sequence)
        self.assertEqual(response.status_code, 201)
        self.assertTrue(response.json()["recognition_ready"])
        sample = HandSignSample.objects.get()
        self.assertEqual(bytes(sample.image), self.image)
        self.assertEqual(sample.motion_video.sequence, sequence)
        self.assertEqual(sample.landmarks["hands"], sequence["frames"][1]["hands"])
        self.assertEqual(bytes(sample.motion_video.video), self.clip)
        self.assertEqual(Client().get(reverse("learning:hand_sign_image", args=[sample.pk])).status_code, 200)
        video_url = reverse("learning:hand_sign_video", args=[sample.pk])
        result = Client().get(video_url, headers={"Range": "bytes=4-7"})
        self.assertEqual(result.status_code, 206)
        self.assertEqual(result.content, b"ftyp")
        self.assertEqual(result["Content-Range"], f"bytes 4-7/{len(self.clip)}")
        self.assertEqual(Client().head(video_url)["Content-Length"], str(len(self.clip)))

    def test_save_and_play_clips_with_incomplete_tracking(self):
        for label, missing in (("Hello", slice(28, 92)), ("Thanks", slice(None))):
            with self.subTest(label=label):
                sequence = sign_sequence(dy=0.22, frame_count=120, frame_ms=33)
                for frame in sequence["frames"][missing]:
                    frame["hands"] = []
                response = self.upload_video(sequence, label=label)
                self.assertEqual(response.status_code, 201)
                self.assertFalse(response.json()["recognition_ready"])
                sample = HandSignSample.objects.get(label=label)
                self.assertIsNone(sample.motion_video.features)
                self.assertEqual(sample.motion_video.sequence, sequence)
                video_url = reverse("learning:hand_sign_video", args=[sample.pk])
                self.assertEqual(self.client.get(video_url).content, self.clip)
                playback_url = reverse("learning:hand_sign_landmarks", args=[sample.pk])
                self.assertEqual(self.client.get(playback_url).json()["frames"], [
                    {"time": frame["time"], "hands": [{"landmarks": hand["landmarks"]} for hand in frame["hands"]]}
                    for frame in sequence["frames"]
                ])
                self.assertEqual(Client().get(playback_url).status_code, 302)
                page = self.client.get(reverse("learning:admin_appendix"))
                self.assertContains(page, f'data-landmarks-url="{playback_url}"')
                self.assertContains(page, "Insufficient tracking for recognition")

        response = Client().post(reverse("learning:sign_to_text"), {
            "sequence": json.dumps(sign_sequence(dy=0.22)),
        })
        self.assertEqual(response.json(), {"label": None, "match_percent": None})
        self.assertFalse(Client().get(reverse("learning:translator")).context["has_recognition_videos"])

    def test_short_sign_with_empty_lead_in_and_tail_is_ready(self):
        sequence = sign_sequence(dy=0.22, frame_count=11, frame_ms=33)
        tracked = sequence["frames"]
        sequence["frames"] = [
            {"time": index * 33, "hands": tracked[index - 20]["hands"] if 20 <= index < 31 else []}
            for index in range(65)
        ]
        response = self.upload_video(sequence)
        self.assertEqual(response.status_code, 201)
        self.assertTrue(response.json()["recognition_ready"])
        self.assertEqual(HandSignVideo.objects.get().sequence, sequence)

        response = Client().post(reverse("learning:sign_to_text"), {
            "sequence": json.dumps(sign_sequence(dy=0.22, frame_count=6, frame_ms=66)),
        })
        self.assertEqual(response.json(), {"label": "Hello", "match_percent": 100})

    def test_reject_unordered_timestamps_before_saving(self):
        sequence = sign_sequence(dy=0.22)
        sequence["frames"][2]["time"] = sequence["frames"][1]["time"]
        self.assertEqual(self.upload_video(sequence).status_code, 400)
        self.assertFalse(HandSignSample.objects.exists())

    def test_reject_picture_only_submission(self):
        response = self.client.post(reverse("learning:save_hand_sign"), {
            "label": "Hello", "image": SimpleUploadedFile("sign.jpg", self.image, content_type="image/jpeg"),
            "landmarks": json.dumps({"model": "mediapipe-hand-landmarker-float16-v1", "hands": []}),
        })
        self.assertEqual(response.status_code, 400)
        self.assertFalse(HandSignSample.objects.exists())

    def test_delete_removes_only_the_selected_sample_and_requires_post(self):
        sample = HandSignSample.objects.create(label="Hello", image=self.image, content_type="image/jpeg", landmarks=self.landmarks)
        other = HandSignSample.objects.create(label="Thanks", image=self.image, content_type="image/jpeg", landmarks=self.landmarks)
        url = reverse("learning:delete_hand_sign", args=[sample.pk])
        self.assertEqual(self.client.get(url).status_code, 405)
        self.assertTrue(HandSignSample.objects.filter(pk=sample.pk).exists())
        self.assertRedirects(self.client.post(url), reverse("learning:admin_appendix"), fetch_redirect_response=False)
        self.assertFalse(HandSignSample.objects.filter(pk=sample.pk).exists())
        self.assertTrue(HandSignSample.objects.filter(pk=other.pk).exists())

    def test_search_and_sort_saved_pictures(self):
        for label in ("zebra", "Hello", "HELLO again"):
            HandSignSample.objects.create(label=label, image=self.image, content_type="image/jpeg", landmarks=self.landmarks)
        url = reverse("learning:admin_appendix")
        response = self.client.get(url, {"q": "hello", "sort": "name_desc"})
        self.assertEqual([sample.label for sample in response.context["samples"]], ["HELLO again", "Hello"])
        response = self.client.get(url, {"sort": "oldest"})
        self.assertEqual([sample.label for sample in response.context["samples"]], ["zebra", "Hello", "HELLO again"])
        response = self.client.get(url, {"q": "missing"})
        self.assertContains(response, "No signs match your search.")


class CurriculumTests(TestCase):
    def setUp(self):
        force_staff_login(self.client, get_user_model().objects.create_user("curriculum-staff", is_staff=True))
        points = [
            {"x": 0.3 + index * 0.01, "y": 0.3 + index * 0.005, "z": 0}
            for index in range(21)
        ]
        self.pose = {"hands": [{"landmarks": points, "world_landmarks": points}]}
        self.first = HandSignSample.objects.create(label="Hello", landmarks=self.pose)
        self.variant = HandSignSample.objects.create(label="hello", landmarks=self.pose)
        other_points = [{"x": p["x"], "y": 1 - p["y"], "z": p["z"]} for p in points]
        other_pose = {"hands": [{"landmarks": other_points, "world_landmarks": other_points}]}
        self.other = HandSignSample.objects.create(label="Friend", landmarks=other_pose)

    def test_draft_then_publish_and_play_in_order(self):
        correct_motion = sign_sequence(dy=0.25)
        incorrect_motion = sign_sequence(dy=-0.25)
        attach_video(self.first, correct_motion)
        attach_video(self.other, incorrect_motion)
        rows = [
            {"kind": "sign", "sample_ids": [self.first.pk]},
            {"kind": "match", "sample_ids": [self.first.pk, self.other.pk]},
            {"kind": "sentence", "prompt": "Hello, friend", "sample_ids": [self.first.pk, self.other.pk]},
            {"kind": "variation", "sample_ids": [self.first.pk, self.variant.pk, self.other.pk]},
        ]
        data = {"title": "Greetings", "description": "Start here", "activities": json.dumps(rows)}
        response = self.client.post(reverse("learning:admin_curriculum"), {**data, "action": "draft"})
        level = LessonLevel.objects.get()
        edit_url = reverse("learning:edit_level", args=[level.pk])
        play_url = reverse("learning:play_level", args=[level.pk])
        lessons_url = reverse("learning:lessons")
        self.assertRedirects(response, edit_url)
        self.assertNotContains(self.client.get(lessons_url), "Greetings")
        self.assertEqual(self.client.get(play_url).status_code, 404)
        self.assertRedirects(
            self.client.post(edit_url, {**data, "action": "publish"}),
            reverse("learning:admin_curriculum"),
        )
        self.assertContains(self.client.get(lessons_url), "Greetings")

        activities = list(level.activities.prefetch_related("pictures"))
        self.assertEqual([activity.kind for activity in activities], [row["kind"] for row in rows])

        def answer(activity, submitted):
            return self.client.post(play_url, {"activity": activity.pk, "answer": json.dumps(submitted)})

        sign, pairs, sentence, variation = activities
        self.assertContains(self.client.get(play_url), "Show the sign")
        self.assertEqual(answer(pairs, {}).status_code, 409)
        incorrect_result = answer(sign, incorrect_motion).json()
        self.assertFalse(incorrect_result["correct"])
        self.assertIn(incorrect_result["match_percent"], range(100))
        self.assertEqual(answer(sign, mirror_sign_sequence(correct_motion)).json(), {"correct": True, "match_percent": 100})

        self.assertContains(self.client.get(play_url), "Connect the dots")
        pair_ids = [picture.pk for picture in pairs.pictures.all()]
        self.assertEqual(answer(pairs, dict(zip(pair_ids, reversed(pair_ids)))).json(), {"correct": False})
        self.assertEqual(answer(pairs, {pk: pk for pk in pair_ids}).json(), {"correct": True})

        self.assertContains(self.client.get(play_url), "Hello, friend")
        picture_ids = [picture.pk for picture in sentence.pictures.all()]
        self.assertEqual(answer(sentence, picture_ids[::-1]).json(), {"correct": False})
        self.assertEqual(answer(sentence, picture_ids).json(), {"correct": True})

        self.assertContains(self.client.get(play_url), "Same sign, different signer")
        pictures = list(variation.pictures.all())
        self.assertEqual(answer(variation, pictures[2].pk).json(), {"correct": False})
        self.assertEqual(answer(variation, pictures[1].pk).json(), {"correct": True})
        self.assertContains(self.client.get(play_url), "Level complete")
        self.assertContains(self.client.get(lessons_url), "Completed")

        delete_url = reverse("learning:delete_hand_sign", args=[self.first.pk])
        self.assertRedirects(self.client.post(delete_url), reverse("learning:admin_appendix"))
        self.assertTrue(HandSignSample.objects.filter(pk=self.first.pk).exists())

    def test_invalid_matching_activity_does_not_publish(self):
        response = self.client.post(reverse("learning:admin_curriculum"), {
            "title": "Invalid level",
            "action": "publish",
            "activities": json.dumps([{"kind": "match", "sample_ids": [self.first.pk, self.variant.pk]}]),
        })
        self.assertContains(response, "different sign name", status_code=400)
        self.assertFalse(LessonActivity.objects.exists())
        self.assertFalse(LessonLevel.objects.exists())

    def test_legacy_camera_activity_can_continue_and_uses_video_once_available(self):
        level = LessonLevel.objects.create(title="Legacy lesson", published_at=timezone.now())
        activity = level.activities.create(kind=LessonActivity.Kind.SIGN, position=1)
        activity.pictures.create(sample=self.first, position=1)
        url = reverse("learning:play_level", args=[level.pk])
        self.assertContains(self.client.get(url), "This activity needs a sign video")
        self.assertRedirects(self.client.post(url, {"action": "skip", "activity": activity.pk}), url)
        self.assertContains(self.client.get(url), "Level complete")

        attach_video(HandSignSample.objects.create(label=self.first.label, landmarks={}), sign_sequence(dx=0.25))
        self.client.post(url, {"action": "restart"})
        self.assertContains(self.client.get(url), "Record attempt")
        self.assertEqual(self.client.post(url, {"action": "skip", "activity": activity.pk}).status_code, 400)

    def test_builder_is_available_without_appendix_pictures(self):
        HandSignSample.objects.all().delete()
        url = reverse("learning:admin_curriculum")
        response = self.client.get(url)
        self.assertContains(response, 'id="add-activity"')
        self.assertContains(response, '<option value="sentence">Build a sentence</option>', html=True)
        data = {
            "title": "A lesson in progress",
            "activities": json.dumps([{"kind": "sentence", "prompt": "", "sample_ids": [None, None, None]}]),
        }
        response = self.client.post(url, {**data, "action": "draft"})
        level = LessonLevel.objects.get()
        edit_url = reverse("learning:edit_level", args=[level.pk])
        self.assertRedirects(response, edit_url)
        self.assertEqual(self.client.get(edit_url).context["editor_state"], json.loads(data["activities"]))
        response = self.client.post(edit_url, {**data, "action": "publish"})
        self.assertContains(response, "Fill or remove every empty picture slot.", status_code=400)
        level.refresh_from_db()
        self.assertIsNone(level.published_at)

    def test_imitation_requires_a_description_and_advances_on_completion(self):
        editor_url = reverse("learning:admin_curriculum")
        row = {"kind": "imitate", "prompt": "", "sample_ids": [self.first.pk]}
        data = {"title": "Learn the greeting", "action": "publish"}
        self.assertContains(self.client.get(editor_url), "Watch and imitate")
        response = self.client.post(editor_url, {**data, "activities": json.dumps([row])})
        self.assertContains(response, "Enter the sign description", status_code=400)
        self.assertFalse(LessonLevel.objects.exists())

        row["prompt"] = "Raise your hand with your palm facing forward."
        response = self.client.post(editor_url, {**data, "activities": json.dumps([row])})
        self.assertRedirects(response, editor_url)
        level = LessonLevel.objects.get()
        play_url = reverse("learning:play_level", args=[level.pk])
        response = self.client.get(play_url)
        self.assertContains(response, row["prompt"])
        self.assertContains(response, reverse("learning:hand_sign_image", args=[self.first.pk]))
        self.assertContains(response, 'id="imitation-timer" max="3"')
        activity = level.activities.get()
        self.assertEqual(self.client.post(play_url, {"activity": activity.pk, "answer": "false"}).json(), {"correct": False})
        self.assertEqual(self.client.post(play_url, {"activity": activity.pk, "answer": "true"}).json(), {"correct": True})
        self.assertContains(self.client.get(play_url), "Level complete")

    def test_staff_can_delete_levels_and_keep_appendix_samples(self):
        level = LessonLevel.objects.create(title="Greetings", published_at=timezone.now())
        draft = LessonLevel.objects.create(title="Draft lesson")
        activity = level.activities.create(kind=LessonActivity.Kind.SIGN, position=1)
        activity.pictures.create(sample=self.first, position=1)
        draft.activities.create(kind=LessonActivity.Kind.SIGN, position=1).pictures.create(
            sample=self.first, position=1,
        )
        learner = get_user_model().objects.create_user("level-delete-learner")
        LearnerLevelProgress.objects.create(learner=learner, level=level, position=1)
        LearnerReviewItem.objects.create(learner=learner, activity=activity, due_at=timezone.now())

        curriculum_url = reverse("learning:admin_curriculum")
        play_url = reverse("learning:play_level", args=[level.pk])
        delete_url = reverse("learning:delete_level", args=[level.pk])
        delete_draft_url = reverse("learning:delete_level", args=[draft.pk])

        learner_client = Client()
        learner_client.force_login(learner)
        self.assertRedirects(
            learner_client.post(delete_url),
            reverse("learning:admin_login") + "?next=" + delete_url,
            fetch_redirect_response=False,
        )

        staff_client = Client(enforce_csrf_checks=True)
        force_staff_login(staff_client, get_user_model().objects.get(username="curriculum-staff"))
        response = staff_client.get(curriculum_url)
        self.assertContains(response, f'action="{delete_url}"')
        self.assertContains(response, f'action="{delete_draft_url}"')
        self.assertEqual(staff_client.get(delete_url).status_code, 405)
        self.assertEqual(staff_client.post(delete_url).status_code, 403)
        self.assertTrue(LessonLevel.objects.filter(pk=level.pk).exists())

        headers = {"X-CSRFToken": str(response.context["csrf_token"])}
        self.assertRedirects(staff_client.post(delete_url, headers=headers), curriculum_url)
        self.assertFalse(LessonLevel.objects.filter(pk=level.pk).exists())
        self.assertFalse(LessonActivity.objects.filter(pk=activity.pk).exists())
        self.assertFalse(LearnerLevelProgress.objects.filter(level=level).exists())
        self.assertFalse(LearnerReviewItem.objects.filter(activity=activity).exists())
        self.assertTrue(draft.activities.filter(pictures__sample=self.first).exists())
        self.assertEqual(learner_client.get(play_url).status_code, 404)
        self.assertRedirects(staff_client.post(delete_draft_url, headers=headers), curriculum_url)
        self.assertFalse(LessonLevel.objects.filter(pk=draft.pk).exists())
        self.assertTrue(HandSignSample.objects.filter(pk=self.first.pk).exists())


class LearnerProgressTests(TestCase):
    def setUp(self):
        users = get_user_model()
        self.learner = users.objects.create_user("practice-learner")
        self.other = users.objects.create_user("other-learner")
        self.level = LessonLevel.objects.create(title="Greetings", published_at=timezone.now())
        samples = [
            HandSignSample.objects.create(label=label, landmarks={})
            for label in ("Hello", "Friend")
        ]
        self.first, self.second = [
            self.level.activities.create(kind=LessonActivity.Kind.MATCH, position=position)
            for position in (1, 2)
        ]
        for activity in (self.first, self.second):
            for position, sample in enumerate(samples, 1):
                activity.pictures.create(sample=sample, position=position)
        self.play_url = reverse("learning:play_level", args=[self.level.pk])
        self.lessons_url = reverse("learning:lessons")
        self.client.force_login(self.learner)

    def answer(self, activity, *, correct=True, url=None, client=None):
        pairs = {str(pk): pk for pk in activity.pictures.values_list("pk", flat=True)} if correct else {}
        return (client or self.client).post(url or self.play_url, {"activity": activity.pk, "answer": json.dumps(pairs)})

    def test_progress_is_saved_across_sessions_for_the_same_learner(self):
        self.assertEqual(self.answer(self.first).json(), {"correct": True})
        self.assertEqual(self.answer(self.first).status_code, 409)
        self.assertContains(self.client.get(reverse("learning:home")), "Continue lesson")

        another_browser = Client()
        another_browser.force_login(self.learner)
        self.assertEqual(another_browser.get(self.play_url).context["activity"], self.second)
        another_browser.force_login(self.other)
        self.assertEqual(another_browser.get(self.play_url).context["activity"], self.first)
        self.assertNotContains(another_browser.get(reverse("learning:home")), "Continue lesson")

        self.assertEqual(self.answer(self.second).json(), {"correct": True})
        self.assertContains(self.client.get(self.lessons_url), "Completed")
        progress = LearnerLevelProgress.objects.get(learner=self.learner, level=self.level)
        self.assertIsNotNone(progress.completed_at)
        self.assertRedirects(self.client.post(self.play_url, {"action": "restart"}), self.play_url)
        progress.refresh_from_db()
        self.assertEqual(progress.position, 0)
        self.assertIsNotNone(progress.completed_at)

    def test_missed_activity_is_private_and_review_does_not_advance_lesson(self):
        for _ in range(2):
            self.assertEqual(self.answer(self.first, correct=False).json(), {"correct": False})
        item = LearnerReviewItem.objects.get(learner=self.learner, activity=self.first)
        url = reverse("learning:review_activity", args=[item.pk])
        self.assertContains(self.client.get(self.lessons_url), "1 activity ready to review.")
        self.assertContains(self.client.get(url), "Back to review queue")
        self.assertEqual(Client().get(url).status_code, 302)
        another_learner = Client()
        another_learner.force_login(self.other)
        self.assertEqual(another_learner.get(url).status_code, 404)
        self.assertEqual(self.answer(self.first, url=url, client=another_learner).status_code, 404)
        self.assertEqual(self.answer(self.first, url=url, correct=False).json(), {"correct": False})
        self.assertEqual(self.answer(self.first, url=url).json(), {"correct": True})
        self.assertEqual(self.answer(self.first, url=url).status_code, 409)
        self.assertContains(self.client.get(self.lessons_url), "You're caught up")
        self.assertEqual(self.client.get(self.play_url).context["activity"], self.first)

    def test_completed_lesson_schedules_refreshers_for_the_next_day(self):
        now = timezone.now()
        self.answer(self.first)
        self.answer(self.second)
        dates = LearnerReviewItem.objects.filter(learner=self.learner).values_list("due_at", flat=True)
        self.assertEqual(len(dates), 2)
        self.assertTrue(all(date >= now + timedelta(days=1) for date in dates))
        self.assertContains(self.client.get(self.lessons_url), "You're caught up")
        with patch("learning.curriculum.timezone.now", return_value=now + timedelta(days=2)):
            self.assertContains(self.client.get(self.lessons_url), "2 activities ready to review.")

    def test_camera_feedback_in_saved_progress_and_review(self):
        level = LessonLevel.objects.create(title="Camera practice", published_at=timezone.now())
        activity = level.activities.create(kind=LessonActivity.Kind.SIGN, position=1)
        sample = HandSignSample.objects.create(label="Hello", landmarks={})
        activity.pictures.create(sample=sample, position=1)
        example = sign_sequence(dy=-0.25)
        attach_video(sample, example)
        play_url = reverse("learning:play_level", args=[level.pk])
        incorrect = {"activity": activity.pk, "answer": json.dumps(sign_sequence(dy=0.25))}
        correct = {"activity": activity.pk, "answer": json.dumps(example)}

        failed_lesson = self.client.post(play_url, incorrect).json()
        self.assertFalse(failed_lesson["correct"])
        self.assertIn(failed_lesson["match_percent"], range(100))
        item = LearnerReviewItem.objects.get(learner=self.learner, activity=activity)
        review_url = reverse("learning:review_activity", args=[item.pk])
        self.assertEqual(self.client.post(review_url, incorrect).json(), failed_lesson)
        self.assertEqual(self.client.post(review_url, correct).json(), {"correct": True, "match_percent": 100})
        self.assertEqual(self.client.get(play_url).context["activity"], activity)
        self.assertEqual(self.client.post(play_url, correct).json(), {"correct": True, "match_percent": 100})

    def test_existing_session_progress_moves_to_account_without_overwriting_saved_progress(self):
        session = self.client.session
        session[f"lesson_position_{self.level.pk}"] = 1
        session.save()
        self.assertEqual(self.client.get(self.play_url).context["activity"], self.second)
        self.assertNotIn(f"lesson_position_{self.level.pk}", self.client.session)
        session = self.client.session
        session[f"lesson_position_{self.level.pk}"] = 0
        session.save()
        self.assertEqual(self.client.get(self.play_url).context["activity"], self.second)


class TranslatorTests(TestCase):
    def test_text_prefers_saved_phrases_and_preserves_unknown_words(self):
        HandSignSample.objects.create(label="Thank", landmarks={})
        phrase = HandSignSample.objects.create(label="Thank you", landmarks={})
        response = self.client.post(reverse("learning:text_to_sign"), {"text": "THANK you, friend!"})
        self.assertEqual(response.json(), {"segments": [
            {"label": phrase.label, "image": reverse("learning:hand_sign_image", args=[phrase.pk])},
            {"label": "friend", "image": None},
        ]})

    def test_camera_matches_motion_order_and_rejects_still_or_dissimilar_attempts(self):
        url = reverse("learning:sign_to_text")
        up = sign_sequence(dy=-0.25)
        down = sign_sequence(dy=0.25)

        def recognize(data):
            return self.client.post(url, {"sequence": json.dumps(data)})

        HandSignSample.objects.create(label="Static only", landmarks={})
        self.assertEqual(recognize(up).json(), {"label": None, "match_percent": None})

        attach_video(HandSignSample.objects.create(label="Up", landmarks={}), up)
        exact = recognize(up).json()
        self.assertEqual(exact, {"label": "Up", "match_percent": 100})
        close = recognize(sign_sequence(dy=-0.21)).json()
        different = recognize(down).json()
        self.assertEqual(close["label"], "Up")
        self.assertIsNone(different["label"])
        self.assertTrue(0 <= different["match_percent"] < close["match_percent"] < exact["match_percent"])

        attach_video(HandSignSample.objects.create(label="Down", landmarks={}), down)
        self.assertEqual(recognize(sign_sequence(dy=0.25, frame_count=13)).json(), {"label": "Down", "match_percent": 100})
        reversed_clip = {**down, "frames": [
            {**frame, "time": index * 100} for index, frame in enumerate(reversed(down["frames"]))
        ]}
        self.assertEqual(recognize(reversed_clip).json(), exact)
        self.assertEqual(recognize(sign_sequence()).status_code, 400)

    def test_camera_translates_at_50_percent_and_above_using_the_displayed_score(self):
        sequence = sign_sequence(dx=0.22)
        attach_video(HandSignSample.objects.create(label="Hello", landmarks={}), sequence)
        url = reverse("learning:sign_to_text")
        for percent, label in ((49, None), (50, "Hello"), (51, "Hello")):
            with self.subTest(percent=percent):
                with patch("learning.recognition._reference_distance", return_value=-math.log(percent / 100)):
                    response = self.client.post(url, {"sequence": json.dumps(sequence)})
                    self.assertEqual(response.json(), {"label": label, "match_percent": percent})
                    self.assertEqual(recognize_sign(sequence, target="Hello"), (None, percent))

    def test_text_lookup_prefers_a_clip_even_if_a_photo_was_saved_later(self):
        sample = HandSignSample.objects.create(label="Hello", landmarks={})
        attach_video(sample, sign_sequence(dx=0.20))
        HandSignSample.objects.create(label="hello", landmarks={})
        result = self.client.post(reverse("learning:text_to_sign"), {"text": "Hello"}).json()["segments"][0]
        self.assertEqual(result["video"], reverse("learning:hand_sign_video", args=[sample.pk]))

    def test_camera_matches_slanted_motion_with_a_different_position_speed_and_reach(self):
        reference = sign_sequence(dx=0.21, dy=-0.17)
        attach_video(HandSignSample.objects.create(label="Hello", landmarks={}), reference)
        url = reverse("learning:sign_to_text")
        aspect = reference["width"] / reference["height"]
        for reach, degrees in ((0.63, 26), (1.52, -27)):
            with self.subTest(reach=reach, degrees=degrees):
                angle = math.radians(degrees)
                sine, cosine = math.sin(angle), math.cos(angle)
                attempt = sign_sequence(dx=0.21 * reach, dy=-0.17 * reach, frame_count=12, frame_ms=68)
                for frame in attempt["frames"]:
                    for hand in frame["hands"]:
                        for field, x_scale in (("landmarks", aspect), ("world_landmarks", 1)):
                            rotated = []
                            for point in hand[field]:
                                x, y = (point["x"] - 0.4) * x_scale, point["y"] - 0.5
                                rotated.append({**point, "x": 0.31 + 0.8 * (cosine * x - sine * y) / x_scale,
                                                "y": 0.57 + 0.8 * (sine * x + cosine * y)})
                            hand[field] = rotated
                response = self.client.post(url, {"sequence": json.dumps(attempt)}).json()
                self.assertEqual(response["label"], "Hello")
                self.assertIn(response["match_percent"], range(1, 100))

    def test_lesson_rejects_the_same_wrist_path_with_a_different_hand_shape(self):
        reference = sign_sequence(dx=0.20)
        attach_video(HandSignSample.objects.create(label="Hello", landmarks={}), reference)

        attempt = sign_sequence(dx=0.20)
        for frame in attempt["frames"]:
            hand = frame["hands"][0]
            hand["world_landmarks"] = [{**point, "z": 0.20 if index in (4, 8, 12, 16, 20) else 0}
                                       for index, point in enumerate(hand["world_landmarks"])]
        label, _ = recognize_sign(attempt, target="Hello")
        self.assertIsNone(label)

    def test_camera_matches_a_sign_with_extra_motion_before_and_after(self):
        sequence = sign_sequence(dx=0.22, frame_count=13, frame_ms=70)
        first, last = sequence["frames"][0], sequence["frames"][-1]

        def move_hand(frame, offset):
            return {"hands": [
                {**hand, "landmarks": [{**point, "y": point["y"] + offset} for point in hand["landmarks"]]}
                for hand in frame["hands"]
            ]}

        with_padding = {**sequence, "frames": [
            {**frame, "time": index * 70}
            for index, frame in enumerate([
                move_hand(first, .23), move_hand(first, .12), *sequence["frames"],
                move_hand(last, .12), move_hand(last, .23),
            ])
        ]}
        sample = HandSignSample.objects.create(label="Hello", landmarks={})
        for reference, attempt in ((sequence, with_padding), (with_padding, sequence)):
            with self.subTest(reference_frames=len(reference["frames"])):
                video = attach_video(sample, reference)
                response = self.client.post(reverse("learning:sign_to_text"), {"sequence": json.dumps(attempt)})
                self.assertEqual(response.json()["label"], "Hello")
                video.delete()

    def test_camera_matches_either_hand_against_a_single_saved_clip(self):
        hello = sign_sequence(dx=0.22, dy=-0.14)
        thanks = sign_sequence(dx=-0.17, dy=0.24)
        for label, reference in (("Hello", hello), ("Thanks", mirror_sign_sequence(thanks))):
            attach_video(HandSignSample.objects.create(label=label, landmarks={}), reference)

        url = reverse("learning:sign_to_text")
        for label, attempt in (("Hello", hello), ("Hello", mirror_sign_sequence(hello)), ("Thanks", thanks)):
            with self.subTest(label=label, handedness=attempt["frames"][0]["hands"][0]["handedness"]):
                self.assertEqual(self.client.post(url, {"sequence": json.dumps(attempt)}).json(), {
                    "label": label, "match_percent": 100,
                })

    def test_camera_matches_a_mirrored_two_handed_sign(self):
        sequence = sign_sequence(dx=0.22, dy=0.15)
        left_hand = mirror_sign_sequence(sign_sequence())["frames"][0]["hands"][0]
        for frame in sequence["frames"]:
            frame["hands"].append(left_hand)
        attach_video(HandSignSample.objects.create(label="Together", landmarks={}), sequence)

        response = self.client.post(reverse("learning:sign_to_text"), {
            "sequence": json.dumps(mirror_sign_sequence(sequence)),
        })
        self.assertEqual(response.json(), {"label": "Together", "match_percent": 100})

    def test_camera_selects_a_word_when_lesson_recognition_reports_a_tie(self):
        sequence = sign_sequence(dx=0.22)
        for label, reference in (("First", sequence), ("Second", mirror_sign_sequence(sequence))):
            attach_video(HandSignSample.objects.create(label=label, landmarks={}), reference)

        response = self.client.post(reverse("learning:sign_to_text"), {"sequence": json.dumps(sequence)})
        self.assertEqual(response.json(), {"label": "First", "match_percent": 100})
        self.assertEqual(recognize_sign(sequence, target="First"), (None, 100))


@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class AccountTests(TestCase):
    def test_learner_registers_views_profile_and_can_log_out_and_back_in(self):
        profile = reverse("learning:account")
        sign_in = reverse("learning:login")
        self.assertRedirects(self.client.get(profile), f"{sign_in}?next={profile}")
        password = "mountain-cable-cloud-74"
        response = self.client.post(reverse("learning:register"), {
            "username": "river-learner", "email": "river@example.com",
            "password1": password, "password2": password, "is_staff": "on",
        })
        self.assertRedirects(response, profile)
        learner = get_user_model().objects.get(username="river-learner")
        self.assertFalse(learner.is_staff)
        self.assertTrue(learner.check_password(password))
        self.assertContains(self.client.get(profile), "river@example.com")

        sign_out = reverse("learning:logout")
        self.assertEqual(self.client.get(sign_out).status_code, 405)
        self.assertRedirects(self.client.post(sign_out), reverse("learning:home"))
        self.assertRedirects(self.client.get(profile), f"{sign_in}?next={profile}")
        response = self.client.post(sign_in, {"username": learner.username, "password": password})
        self.assertRedirects(response, profile)

    def test_admin_login_and_management_require_staff(self):
        dashboard = reverse("learning:admin_dashboard")
        admin_login = reverse("learning:admin_login")
        save_sample = reverse("learning:save_hand_sign")
        self.assertRedirects(self.client.get(dashboard), f"{admin_login}?next={dashboard}")

        password = "mountain-cable-cloud-74"
        users = get_user_model().objects
        learner = users.create_user("learner", password=password)
        staff = users.create_user("staff", password=password, is_staff=True)
        response = self.client.post(admin_login, {"username": learner.username, "password": password})
        self.assertContains(response, "Sign in with an administrator account")
        self.client.force_login(learner)
        for path in (dashboard, save_sample, reverse("learning:admin_curriculum")):
            self.assertRedirects(self.client.get(path), f"{admin_login}?next={path}")

        response = self.client.post(admin_login, {"username": staff.username, "password": password})
        self.assertRedirects(response, dashboard)
        self.assertEqual(self.client.get(reverse("learning:admin_curriculum")).status_code, 200)

    def test_account_list_searches_username_and_email_and_combines_filters(self):
        users = get_user_model().objects
        admin = users.create_superuser("staff-pat", email="admin@example.com")
        users.create_user("Pat-learner", email="first@example.com")
        users.create_user("learner-two", email="pat@example.com", is_active=False)
        force_staff_login(self.client, admin)
        url = reverse("learning:admin_accounts")
        response = self.client.get(url)
        self.assertContains(response, "first@example.com")
        self.assertContains(response, "pat@example.com")
        response = self.client.get(url, {"q": "PAT", "role": "learner", "status": "inactive"})
        self.assertEqual([account.username for account in response.context["accounts"]], ["learner-two"])
        response = self.client.get(url, {"q": "PAT", "role": "learner", "status": "active"})
        self.assertEqual([account.username for account in response.context["accounts"]], ["Pat-learner"])

    def test_account_deletion_requires_staff_post_and_csrf(self):
        users = get_user_model().objects
        admin = users.create_superuser("account-admin")
        staff = users.create_user("account-staff", is_staff=True)
        learner = users.create_user("account-learner")
        other_admin = users.create_superuser("other-admin")
        directory = reverse("learning:admin_accounts")
        delete_learner = reverse("learning:delete_account", args=[learner.pk])
        delete_admin = reverse("learning:delete_account", args=[other_admin.pk])

        self.client.force_login(learner)
        self.assertEqual(self.client.get(directory).status_code, 302)
        self.assertEqual(self.client.post(delete_learner).status_code, 302)
        force_staff_login(self.client, staff)
        self.assertEqual(self.client.post(delete_admin).status_code, 403)

        client = Client(enforce_csrf_checks=True)
        force_staff_login(client, admin)
        self.assertEqual(client.get(delete_learner).status_code, 405)
        token = str(client.get(directory).context["csrf_token"])
        self.assertEqual(client.post(delete_learner).status_code, 403)
        self.assertTrue(users.filter(pk=learner.pk).exists())
        headers = {"X-CSRFToken": token}
        self.assertRedirects(client.post(delete_learner + "?role=learner", headers=headers), directory + "?role=learner")
        self.assertFalse(users.filter(pk=learner.pk).exists())
        self.assertRedirects(client.post(delete_admin, headers=headers), directory)
        self.assertFalse(users.filter(pk=other_admin.pk).exists())

        delete_self = reverse("learning:delete_account", args=[admin.pk])
        self.assertRedirects(client.post(delete_self, headers=headers), directory)
        self.assertTrue(users.filter(pk=admin.pk).exists())

    def test_portals_keep_independent_logins_and_csrf_tokens_in_one_browser(self):
        client = Client(enforce_csrf_checks=True)
        password = "mountain-cable-cloud-74"
        users = get_user_model().objects
        learner = users.create_user("separate-learner", password=password)
        admin = users.create_superuser("separate-admin", password=password)
        profile, dashboard = reverse("learning:account"), reverse("learning:admin_dashboard")
        learner_login, admin_login = reverse("learning:login"), reverse("learning:admin_login")

        def sign_in(url, user):
            token = str(client.get(url).context["csrf_token"])
            return client.post(url, {"username": user.username, "password": password, "csrfmiddlewaretoken": token})

        self.assertContains(sign_in(learner_login, admin), "Use Admin side")
        self.assertRedirects(sign_in(learner_login, learner), profile)
        learner_token = str(client.get(profile).context["csrf_token"])
        self.assertRedirects(client.get(dashboard), f"{admin_login}?next={dashboard}")
        self.assertContains(sign_in(admin_login, learner), "Sign in with an administrator account")
        self.assertRedirects(sign_in(admin_login, admin), dashboard)
        self.assertEqual(client.get(profile).wsgi_request.user.pk, learner.pk)
        self.assertEqual(client.get(dashboard).wsgi_request.user.pk, admin.pk)
        self.assertEqual(client.get(reverse("admin:index")).wsgi_request.user.pk, admin.pk)

        admin_token = str(client.get(dashboard).context["csrf_token"])
        self.assertRedirects(client.post(reverse("learning:logout"), {"csrfmiddlewaretoken": learner_token}), reverse("learning:home"))
        self.assertEqual(client.get(profile).status_code, 302)
        self.assertEqual(client.get(dashboard).wsgi_request.user.pk, admin.pk)
        self.assertRedirects(sign_in(learner_login, learner), profile)
        self.assertRedirects(client.post(reverse("learning:admin_logout"), {"csrfmiddlewaretoken": admin_token}), admin_login)
        self.assertEqual(client.get(profile).wsgi_request.user.pk, learner.pk)
        self.assertRedirects(client.get(dashboard), f"{admin_login}?next={dashboard}")


class FeedbackTests(TestCase):
    def test_feedback_is_saved_by_the_learner_and_visible_only_to_staff(self):
        user = get_user_model().objects.create_user("feedback-learner")
        account_url = reverse("learning:account")
        reports_url = reverse("learning:admin_reports")
        message = "Please add more examples of greetings."
        self.assertEqual(self.client.post(account_url, {"message": message}).status_code, 302)
        self.assertFalse(LearnerFeedback.objects.exists())

        self.client.force_login(user)
        self.assertRedirects(self.client.post(account_url, {"message": message}), account_url)
        entry = LearnerFeedback.objects.get()
        self.assertEqual(entry.author, user)
        self.assertEqual(entry.message, message)
        self.assertEqual(self.client.get(reports_url).status_code, 302)

        staff = get_user_model().objects.create_user("reports-staff", is_staff=True)
        force_staff_login(self.client, staff)
        response = self.client.get(reports_url)
        self.assertContains(response, message)
        self.assertContains(response, user.username)


class DictionaryTests(TestCase):
    def test_categories_and_deduplicated_account_history(self):
        url = reverse("learning:dictionary")
        response = self.client.get(url)
        self.assertContains(response, "Food and drink")
        self.assertContains(response, 'value="thank you"')
        self.assertContains(response, 'value="apple"')

        user = get_user_model().objects.create_user("dictionary-learner")
        self.client.force_login(user)
        self.assertRedirects(self.client.post(url, {"q": "Thank you"}), url + "?q=Thank+you", fetch_redirect_response=False)
        self.client.post(url, {"q": "water"})
        self.client.post(url, {"q": " THANK   YOU "})

        other_browser = Client()
        self.assertEqual(other_browser.get(url).context["recent_searches"], [])
        other_browser.force_login(user)
        self.assertEqual(other_browser.get(url).context["recent_searches"], ["THANK YOU", "water"])

    def test_guest_history_stays_in_the_same_session(self):
        url = reverse("learning:dictionary")
        self.client.post(url, {"q": "hello"})
        self.assertEqual(self.client.get(url).context["recent_searches"], ["hello"])
        self.assertEqual(Client().get(url).context["recent_searches"], [])

    @patch("learning.dictionary.lookup_sign")
    def test_dictionary_search_shows_official_video_and_provider_link(self, lookup):
        lookup.return_value = {
            "word": "thank you", "slug": "thank-you",
            "url": "https://www.signasl.org/sign/thank-you",
            "video_refs": ["abc123", "def456"],
        }
        response = self.client.get(reverse("learning:dictionary"), {"q": " thank   you "})
        lookup.assert_called_once_with("https://www.signasl.org/word.php?word=thank+you")
        self.assertContains(response, "abc123")
        self.assertContains(response, "https://embed.signasl.org/widgets.js")
        self.assertContains(response, "<iframe ", count=1)
        self.assertContains(response, "Version 2")
        self.assertContains(response, "Full entry on SignASL")

    @patch("learning.dictionary.lookup_sign")
    def test_dictionary_distinguishes_no_entry_from_an_outage(self, lookup):
        url = reverse("learning:dictionary")
        lookup.return_value = {}
        self.assertContains(self.client.get(url, {"q": "missing"}), "No SignASL entry found")
        lookup.side_effect = URLError("unavailable")
        response = self.client.get(url, {"q": "food"})
        self.assertContains(response, "couldn’t reach SignASL")
        self.assertContains(response, "https://www.signasl.org/word.php?word=food")


class DashboardTests(TestCase):
    def test_staff_dashboard_shows_live_workspace_totals_and_recent_records(self):
        url = reverse("learning:admin_dashboard")
        users = get_user_model().objects
        staff = users.create_user("overview-staff", is_staff=True)
        learner = users.create_user("overview-learner")
        users.create_user("disabled-learner", is_active=False)
        draft = LessonLevel.objects.create(title="Draft greetings")
        live = LessonLevel.objects.create(title="Published greetings", published_at=timezone.now())
        HandSignSample.objects.create(label="Greeting sign", landmarks={})
        entry = LearnerFeedback.objects.create(author=learner, message="More examples, please.")

        self.client.force_login(learner)
        self.assertEqual(self.client.get(url).status_code, 302)
        force_staff_login(self.client, staff)
        response = self.client.get(url)
        self.assertEqual(response.context["learner_counts"], {"total": 2, "enabled": 1})
        self.assertEqual(response.context["level_counts"], {"published": 1, "drafts": 1})
        self.assertEqual(response.context["sign_count"], 1)
        self.assertEqual(response.context["feedback_count"], 1)
        self.assertContains(response, reverse("learning:edit_level", args=[draft.pk]))
        self.assertContains(response, reverse("learning:play_level", args=[live.pk]))
        self.assertContains(response, "Greeting sign")
        self.assertContains(response, entry.message)
        self.assertContains(response, f"{reverse('learning:admin_reports')}#feedback-{entry.pk}")

    def test_weekly_activity_uses_current_dates_and_excludes_older_records(self):
        users = get_user_model().objects
        staff = users.create_user("activity-staff", is_staff=True)
        learner = users.create_user("activity-learner")
        users.create_user("older-learner", date_joined=timezone.now() - timedelta(days=8))
        HandSignSample.objects.create(label="Hello", landmarks={})
        LearnerFeedback.objects.create(author=learner, message="Helpful lesson.")
        force_staff_login(self.client, staff)

        response = self.client.get(reverse("learning:admin_dashboard"))
        days = response.context["weekly_activity"]["days"]
        self.assertEqual(len(days), 7)
        self.assertEqual(days[0]["date"], timezone.localdate() - timedelta(days=6))
        self.assertEqual(days[-1]["date"], timezone.localdate())
        self.assertEqual([bar["count"] for bar in days[-1]["bars"]], [1, 1, 1])
        self.assertTrue(all(bar["count"] == 0 for day in days[:-1] for bar in day["bars"]))
        self.assertContains(response, "View daily counts")
