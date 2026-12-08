from functools import wraps
from urllib.parse import urlencode

from django import forms
from django.contrib import messages
from django.contrib.auth import get_user_model, login
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import AuthenticationForm, UserCreationForm
from django.contrib.auth.views import LoginView, LogoutView, redirect_to_login
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Q
from django.http import Http404
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from .models import LearnerFeedback


class RegistrationForm(UserCreationForm):
    class Meta(UserCreationForm.Meta):
        model = get_user_model()
        fields = ("username", "email")


class StaffLoginForm(AuthenticationForm):
    def confirm_login_allowed(self, user):
        super().confirm_login_allowed(user)
        if not user.is_staff:
            raise ValidationError("Sign in with an administrator account to open the admin workspace.")


class LearnerLoginForm(AuthenticationForm):
    def confirm_login_allowed(self, user):
        super().confirm_login_allowed(user)
        if user.is_staff:
            raise ValidationError("Use Admin side to sign in with an administrator account.")


class AccountLoginView(LoginView):
    template_name = "learning/accounts/login.html"
    authentication_form = LearnerLoginForm
    next_page = "learning:account"
    extra_context = {"title": "Sign in", "portal": "learner", "active_page": "account"}


class StaffLoginView(AccountLoginView):
    authentication_form = StaffLoginForm
    next_page = "learning:admin_dashboard"
    extra_context = {"title": "Admin sign-in", "portal": "admin", "staff_login": True}


class AccountLogoutView(LogoutView):
    next_page = "learning:home"


class StaffLogoutView(LogoutView):
    next_page = "learning:admin_login"


class FeedbackForm(forms.ModelForm):
    class Meta:
        model = LearnerFeedback
        fields = ("message",)
        labels = {"message": "Your feedback"}
        widgets = {"message": forms.Textarea(attrs={"rows": 4})}


def staff_required(view):
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        if request.user.is_active and request.user.is_staff:
            return view(request, *args, **kwargs)
        if request.user.is_authenticated:
            raise PermissionDenied
        return redirect_to_login(request.get_full_path(), reverse("learning:admin_login"))
    return wrapped


@never_cache
@login_required(login_url="learning:login")
@require_http_methods(["GET", "POST"])
def profile(request):
    form = FeedbackForm(request.POST if request.method == "POST" else None)
    if form.is_bound and form.is_valid():
        feedback = form.save(commit=False)
        feedback.author = request.user
        feedback.save()
        messages.success(request, "Your feedback was sent.")
        return redirect("learning:account")
    return render(request, "learning/learner/account.html", {
        "title": "Your account", "portal": "learner", "active_page": "account",
        "feedback_form": form,
    })


@staff_required
@never_cache
@require_GET
def reports(request):
    feedback = LearnerFeedback.objects.select_related("author")
    return render(request, "learning/admin/reports.html", {
        "title": "Reports",
        "portal": "admin",
        "active_page": "reports",
        "feedback_page": Paginator(feedback, 20).get_page(request.GET.get("page")),
    })


@never_cache
@require_http_methods(["GET", "POST"])
def register(request):
    if request.user.is_authenticated:
        return redirect("learning:account")
    form = RegistrationForm(request.POST if request.method == "POST" else None)
    if form.is_bound and form.is_valid():
        user = form.save()
        login(request, user)
        return redirect("learning:account")
    return render(request, "learning/accounts/register.html", {
        "title": "Create an account", "portal": "learner", "active_page": "account", "form": form,
    })


def _account_filters(params):
    filters = {}
    query = params.get("q", "").strip()[:254]
    if query:
        filters["q"] = query
    if params.get("role") in {"learner", "admin"}:
        filters["role"] = params["role"]
    if params.get("status") in {"active", "inactive"}:
        filters["status"] = params["status"]
    return filters


@staff_required
@never_cache
@require_GET
def manage_accounts(request):
    filters = _account_filters(request.GET)
    users = get_user_model().objects.only("username", "email", "is_staff", "is_superuser", "is_active")
    if "q" in filters:
        query = filters["q"]
        users = users.filter(Q(username__icontains=query) | Q(email__icontains=query))
    if "role" in filters:
        users = users.filter(is_staff=filters["role"] == "admin")
    if "status" in filters:
        users = users.filter(is_active=filters["status"] == "active")
    return render(request, "learning/admin/accounts.html", {
        "title": "Account management",
        "portal": "admin",
        "active_page": "accounts",
        "accounts": users.order_by("username", "pk"),
        "filters": filters,
        "filter_query": urlencode(filters),
    })


@staff_required
@require_POST
def delete_account(request, pk):
    return_url = reverse("learning:admin_accounts")
    filters = _account_filters(request.GET)
    if filters:
        return_url += "?" + urlencode(filters)
    if pk == request.user.pk:
        messages.error(request, "You cannot delete the account you are signed in with.")
        return redirect(return_url)

    with transaction.atomic():
        # Lock both rows so that two administrators cannot delete each other concurrently.
        users = get_user_model().objects.select_for_update().filter(
            pk__in=[request.user.pk, pk],
        ).order_by("pk").in_bulk()
        actor = users.get(request.user.pk)
        if actor is None or not (actor.is_active and actor.is_staff):
            raise PermissionDenied
        target = users.get(pk)
        if target is None:
            raise Http404
        if (target.is_staff or target.is_superuser) and not actor.is_superuser:
            raise PermissionDenied
        username = target.get_username()
        target.delete()
    messages.success(request, f"Deleted account {username}.")
    return redirect(return_url)
