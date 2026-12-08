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

The admin Appendix can capture or upload labelled hand sign pictures. It stores each original image and its MediaPipe hand landmarks in the database, and displays the detected skeleton on the preview and saved picture. The browser needs internet access to load the hand detection model, and camera access requires localhost or HTTPS. No images are sent to the model provider for processing. Run `python manage.py migrate` after updating the project.
