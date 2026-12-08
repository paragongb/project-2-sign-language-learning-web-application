import re
from hashlib import sha256
from html.parser import HTMLParser
from urllib.error import HTTPError, URLError
from urllib.parse import unquote, urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from django.core.cache import cache
from django.shortcuts import redirect, render
from django.template.loader import render_to_string
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from .models import DictionaryCategory, DictionarySearch


SIGNASL = "https://www.signasl.org"
MAX_QUERY_LENGTH = 100
HISTORY_LIMIT = 8
HISTORY_SESSION_KEY = "dictionary_recent_searches"
VIDEO_REFERENCE = re.compile(r"[a-zA-Z0-9]{1,64}")


def _is_sign_page(url):
    parts = urlsplit(url)
    return parts.scheme == "https" and parts.netloc == "www.signasl.org" and parts.path.startswith("/sign/")


class SignASLRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not _is_sign_page(newurl):
            raise URLError("Unexpected SignASL redirect")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class SignPageParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.heading_parts = []
        self.in_heading = False
        self.video_refs = []

    def handle_starttag(self, tag, attrs):
        if tag == "h1":
            self.in_heading = True
        elif tag == "a" and len(self.video_refs) < 3:
            fields = dict(attrs)
            reference = fields.get("data-videoref") or ""
            if fields.get("href") == "#modalEmbedCode" and VIDEO_REFERENCE.fullmatch(reference):
                if reference not in self.video_refs:
                    self.video_refs.append(reference)

    def handle_endtag(self, tag):
        if tag == "h1":
            self.in_heading = False

    def handle_data(self, data):
        if self.in_heading:
            self.heading_parts.append(data)


def lookup_sign(search_url):
    key = "signasl:" + sha256(search_url.encode()).hexdigest()
    cached = cache.get(key)
    if cached is not None:
        return cached

    opener = build_opener(SignASLRedirect())
    request = Request(search_url, headers={"User-Agent": "Handly ASL dictionary", "Accept": "text/html"})
    try:
        with opener.open(request, timeout=5) as response:
            url = response.geturl()
            if not _is_sign_page(url) or response.headers.get_content_type() != "text/html":
                raise URLError("Unexpected SignASL response")
            html = response.read(1_500_001)
            if len(html) > 1_500_000:
                raise URLError("SignASL response too large")
    except HTTPError as exc:
        if exc.code != 404 or not _is_sign_page(exc.geturl()):
            raise
        return {}

    parser = SignPageParser()
    parser.feed(html.decode("utf-8", errors="replace"))
    heading = " ".join("".join(parser.heading_parts).split())
    result = {
        "word": heading,
        "slug": unquote(urlsplit(url).path.removeprefix("/sign/").strip("/")),
        "url": url,
        "video_refs": parser.video_refs,
    } if heading else {}
    cache.set(key, result, timeout=300)
    return result


def _recent_searches(request):
    if request.user.is_authenticated:
        return list(DictionarySearch.objects.filter(user=request.user).values_list("term", flat=True)[:HISTORY_LIMIT])
    return request.session.get(HISTORY_SESSION_KEY, [])


def _remember_search(request, query):
    normalized = query.casefold()
    if request.user.is_authenticated:
        DictionarySearch.objects.update_or_create(
            user=request.user, normalized_term=normalized, defaults={"term": query},
        )
    else:
        other_terms = [term for term in _recent_searches(request) if term.casefold() != normalized]
        request.session[HISTORY_SESSION_KEY] = [query, *other_terms][:HISTORY_LIMIT]


@never_cache
@require_http_methods(["GET", "POST"])
def dictionary_page(request):
    submitted = request.method == "POST"
    params = request.POST if submitted else request.GET
    query = " ".join(params.get("q", "").split())
    if submitted and 0 < len(query) <= MAX_QUERY_LENGTH:
        _remember_search(request, query)
        return redirect(f"{reverse('learning:dictionary')}?{urlencode({'q': query})}")

    context = {
        "title": "ASL Dictionary",
        "portal": "learner",
        "active_page": "dictionary",
        "search_limit": MAX_QUERY_LENGTH,
        "query": query[:MAX_QUERY_LENGTH],
        "categories": DictionaryCategory.objects.prefetch_related("words"),
        "recent_searches": _recent_searches(request),
    }
    if len(query) > MAX_QUERY_LENGTH:
        context["lookup_error"] = f"Enter up to {MAX_QUERY_LENGTH} characters."
    elif submitted:
        context["lookup_error"] = "Enter a word or phrase."
    elif query:
        search_url = f"{SIGNASL}/word.php?{urlencode({'word': query})}"
        context["search_url"] = search_url
        try:
            result = lookup_sign(search_url)
            context["result"] = result
            if result:
                context["video_widgets"] = [
                    render_to_string("learning/learner/signasl_widget.html", {"reference": reference, "result": result})
                    for reference in result["video_refs"]
                ]
        except (URLError, OSError):
            context["lookup_error"] = "The dictionary couldn’t reach SignASL. Try the direct search link or try again shortly."
    return render(request, "learning/learner/dictionary.html", context)
