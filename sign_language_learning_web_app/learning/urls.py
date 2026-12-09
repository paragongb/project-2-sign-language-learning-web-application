from django.urls import path

from . import accounts, curriculum, dictionary, translator, views


app_name = "learning"

urlpatterns = [
    path("", views.learner_page, {"page": "home"}, name="home"),
    path("lessons/", curriculum.lessons, name="lessons"),
    path("lessons/review/<int:pk>/", curriculum.review_activity, name="review_activity"),
    path("lessons/<int:pk>/", curriculum.play_level, name="play_level"),
    path("translator/", translator.translation_page, name="translator"),
    path("translator/text/", translator.text_to_sign, name="text_to_sign"),
    path("translator/camera/", translator.sign_to_text, name="sign_to_text"),
    path("dictionary/", dictionary.dictionary_page, name="dictionary"),
    path("signs/<int:pk>/image/", views.hand_sign_image, name="hand_sign_image"),
    path("signs/<int:pk>/video/", views.hand_sign_video, name="hand_sign_video"),
    path("account/", accounts.profile, name="account"),
    path("account/register/", accounts.register, name="register"),
    path("account/login/", accounts.AccountLoginView.as_view(), name="login"),
    path("account/logout/", accounts.AccountLogoutView.as_view(), name="logout"),
    path("manage/login/", accounts.StaffLoginView.as_view(), name="admin_login"),
    path("manage/logout/", accounts.StaffLogoutView.as_view(), name="admin_logout"),
    path("manage/", accounts.staff_required(views.admin_dashboard), name="admin_dashboard"),
    path("manage/curriculum/", accounts.staff_required(curriculum.level_editor), name="admin_curriculum"),
    path("manage/curriculum/<int:pk>/", accounts.staff_required(curriculum.level_editor), name="edit_level"),
    path("manage/curriculum/<int:pk>/delete/", accounts.staff_required(curriculum.delete_level), name="delete_level"),
    path("manage/appendix/", accounts.staff_required(views.admin_page), {"page": "appendix"}, name="admin_appendix"),
    path("manage/appendix/samples/", accounts.staff_required(views.save_hand_sign), name="save_hand_sign"),
    path("manage/appendix/samples/<int:pk>/landmarks/", accounts.staff_required(views.hand_sign_landmarks), name="hand_sign_landmarks"),
    path("manage/appendix/samples/<int:pk>/delete/", accounts.staff_required(views.delete_hand_sign), name="delete_hand_sign"),
    path("manage/accounts/", accounts.manage_accounts, name="admin_accounts"),
    path("manage/accounts/<int:pk>/delete/", accounts.delete_account, name="delete_account"),
    path("manage/reports/", accounts.reports, name="admin_reports"),
]
