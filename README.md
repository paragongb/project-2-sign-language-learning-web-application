# Handly — sign language learning web application

A responsive Django foundation for a sign language learning platform, with separate learner and administrator experiences.

## Included pages

Learner: Home, Lessons, Translator, Dictionary, and Account.

Administrator: Dashboard, Curriculum, Appendix, Account Management, and Reports.

## Run locally

```powershell
cd sign_language_learning_web_app
python -m pip install -r requirements.txt
python manage.py migrate
python manage.py runserver
```

Open `http://127.0.0.1:8000/` for the learner portal or `http://127.0.0.1:8000/manage/` for the admin workspace.

Learners can register from **Account**. On a fresh database, create a separate administrator with `python manage.py createsuperuser`, then sign in through **Admin side**.

In the admin Appendix, upload a WebM or MP4 clip up to six seconds and 15 MB. Handly stores the original video, a preview image, and the timestamped MediaPipe tracking results in the database. Play a saved video in Appendix to see the hand skeleton follow the recorded detections. Short signs can qualify based on tracking during the sign itself. The Translator and camera lessons use clips marked ready for recognition.

In the Translator, perform one sign at a time and pause briefly between signs. The browser tracks the movement and sends the landmark sequence to Django automatically when it detects a pause or the hands leave view. The Translator and camera lessons recognize horizontally mirrored versions of saved signs, so one example can cover left- and right-handed signing. The browser needs internet access to load the hand tracking model, and camera access requires localhost or HTTPS. Existing photos remain available for picture-based activities. Upload video examples of those signs to make them available for camera recognition. Run `python manage.py migrate` after updating the project.

Camera attempts show a match percentage based on motion similarity. Matching allows for differences in starting position, signing speed, reach, and modest camera tilt. It can also account for brief movement before or after the sign in either the attempt or the reference clip. Lessons and reviews compare the attempt with the prompted sign. The Translator adds the closest saved word and its score to the transcript when the score is 50% or higher. The transcript clears after 10 seconds without signing motion.
