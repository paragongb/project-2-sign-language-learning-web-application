from django.conf import settings
from django.contrib.auth import SESSION_KEY, logout
from django.contrib.auth.middleware import AuthenticationMiddleware
from django.contrib.sessions.middleware import SessionMiddleware


ADMIN_SESSION_COOKIE = "handly_admin_session"


class PortalSessionMiddleware(SessionMiddleware):
    def process_request(self, request):
        request.admin_portal = request.path_info.startswith(("/manage/", "/django-admin/"))
        if not request.admin_portal:
            return super().process_request(request)
        session_key = request.get_signed_cookie(ADMIN_SESSION_COOKIE, default=None)
        request.session = self.SessionStore(session_key)

    def process_response(self, request, response):
        if not request.admin_portal:
            return super().process_response(request, response)

        # Let Django apply its usual session expiry and cookie policy for this portal.
        cookies = request.COOKIES
        default_name = settings.SESSION_COOKIE_NAME
        request.COOKIES = {}
        if ADMIN_SESSION_COOKIE in cookies:
            request.COOKIES[default_name] = cookies[ADMIN_SESSION_COOKIE]
        try:
            response = super().process_response(request, response)
        finally:
            request.COOKIES = cookies

        cookie = response.cookies.pop(default_name, None)
        if cookie is not None:
            if cookie.value:
                response.set_signed_cookie(ADMIN_SESSION_COOKIE, cookie.value)
            else:
                response.cookies[ADMIN_SESSION_COOKIE] = ""
            response.cookies[ADMIN_SESSION_COOKIE].update(cookie)
        return response


class PortalAuthenticationMiddleware(AuthenticationMiddleware):
    def process_request(self, request):
        super().process_request(request)
        # Older versions stored staff sign-ins in the learner cookie.
        if not request.admin_portal and SESSION_KEY in request.session and request.user.is_staff:
            logout(request)
