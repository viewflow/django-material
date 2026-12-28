"""An optional Site.index_path built from the current site's menus."""

from operator import itemgetter

from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.urls import NoReverseMatch
from django.utils.translation import gettext_lazy as _
from django.views.generic import TemplateView

from material.contrib.history import HistoryViewsetMixin
from material.urls import Application, BaseModelViewset


def _links(request, owner, items):
    match = request.resolver_match
    for item in items:
        if not item.has_view_permission(request.user):
            continue
        target = owner if hasattr(item, "url_name") else item
        try:
            url = target.reverse(
                getattr(item, "url_name", "index"),
                kwargs=target.get_route_kwargs(match),
                current_app=match.namespace,
            )
        except NoReverseMatch:
            # Some lists only exist inside a particular parent record.
            continue
        yield item, url


def _matches(words, item, group=""):
    name = f"{group} {item.title}"
    if isinstance(item, BaseModelViewset):
        name += f" {item.model._meta.verbose_name}"
    name = name.casefold()
    return all(word in name for word in words)


def _navigation(request, words):
    site = request.resolver_match.site
    items = list(site.menu_items())
    # A model can also be mounted directly on the site.
    items.extend(
        child
        for child in site._children
        if isinstance(child, BaseModelViewset) and child not in items
    )
    sections, direct = [], []
    for app, url in _links(request, site, items):
        pages = list(app.menu_items()) if isinstance(app, Application) else []
        if pages:
            links = [
                (item, href)
                for item, href in _links(request, app, pages)
                if _matches(words, item, app.title)
            ]
            if links:
                sections.append((app, url, links))
        elif _matches(words, app):
            direct.append((app, url))
    return sections, direct


def _recent_changes(request, links, limit=5):
    """Resolve live labels and links through the history page's scoped lookup."""
    candidates = []
    for item, _url in links:
        if isinstance(item, HistoryViewsetMixin):
            # Allow for some deleted or newly restricted objects.
            for pk, time in item.get_recent_history(request)[: 2 * limit]:
                candidates.append((time, item, pk))

    seen = set()
    for time, item, pk in sorted(candidates, key=itemgetter(0), reverse=True):
        key = item.model, str(pk)
        if key in seen:
            continue
        view = item.history_view_class(**item.filter_kwargs(item.history_view_class))
        view.setup(request, **item.get_route_kwargs(request.resolver_match, pk=pk))
        try:
            obj = view.get_object()
            url = item.get_object_url(request, obj)
        except (Http404, PermissionDenied, NoReverseMatch):
            continue
        if url:
            yield item, obj, url, time
            seen.add(key)
            if len(seen) == limit:
                return


class SiteIndex(LoginRequiredMixin, TemplateView):
    template_name = "branding/index.html"
    title = _("Applications")
    search_enabled = True

    def get_search_term(self):
        return self.request.GET.get("_search", "").strip()

    def get_context_data(self, **kwargs):
        words = self.get_search_term().casefold().split()
        sections, direct = _navigation(self.request, words)
        links = [link for _, _, group in sections for link in group]
        return super().get_context_data(
            **kwargs,
            sections=sections,
            direct=direct,
            recent=[] if words else list(_recent_changes(self.request, links + direct)),
        )
