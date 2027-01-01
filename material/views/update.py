# Copyright (c) 2017-2020, Mikhail Podgurskiy
# All Rights Reserved.

# This work is dual-licensed under AGPL defined in file 'LICENSE' with
# LICENSE_EXCEPTION and the Commercial license defined in file 'COMM_LICENSE',
# which is part of this source code package.

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.forms.models import modelform_factory
from django.http import Http404
from django.utils.decorators import method_decorator
from django.utils.html import format_html
from django.utils.translation import gettext_lazy as _
from django.views import generic

from material.forms import ModelForm

from .base import _ModelFormViewMixin, _update_form_factory


@method_decorator(login_required, name="dispatch")
class UpdateModelView(_ModelFormViewMixin, generic.UpdateView):
    viewset = None
    layout = None
    form_widgets = None
    page_actions = None
    cancel_url = None

    title = _("Change")

    def get_object_url(self, obj):
        if self.viewset is not None and hasattr(self.viewset, "get_object_url"):
            return self.viewset.get_object_url(self.request, obj)
        elif hasattr(obj, "get_absolute_url"):
            if self.has_change_permission(self.request, obj):
                return obj.get_absolute_url()

    def get_page_actions(self, *actions):
        if self.viewset and hasattr(self.viewset, "get_update_page_actions"):
            actions = (
                self.viewset.get_update_page_actions(self.request, self.object)
                + actions
            )
        if self.page_actions:
            actions = self.page_actions + actions
        return actions

    def message_user(self):
        url = self.get_object_url(self.object)
        link = ""
        if url:
            link = format_html('<a href="{}">{}</a>', url, _("View"))

        message = format_html(
            _("The {obj} was changed successfully. {link}"),
            obj=str(self.object),
            link=link,
        )
        messages.add_message(
            self.request, messages.SUCCESS, message, fail_silently=True
        )

    def get_form_widgets(self):
        if self.form_widgets is not None:
            return self.form_widgets
        elif self.viewset and hasattr(self.viewset, "get_update_form_widgets"):
            return self.viewset.get_update_form_widgets(self.request)
        elif self.viewset and hasattr(self.viewset, "get_form_widgets"):
            return self.viewset.get_form_widgets(self.request)
        return None

    def get_form_class(self):
        if self.form_class is not None:
            return self.form_class
        if factory := _update_form_factory(self.viewset):
            return factory(self.request)
        return modelform_factory(
            self.model,
            form=ModelForm,
            fields=self.fields,
            widgets=self.get_form_widgets(),
        )

    def get_object(self):
        pk = self.kwargs.get(self.pk_url_kwarg)
        if pk is not None:
            try:
                self.kwargs[self.pk_url_kwarg] = self.model._meta.pk.to_python(pk)
            except (ValidationError, ValueError):
                raise Http404
        obj = super().get_object()

        if "_saveasnew" in self.request.POST:
            if not self.can_save_as_new(obj):
                raise PermissionDenied
        elif not self.has_change_permission(self.request, obj):
            raise PermissionDenied

        # Set here because an invalid form can change the key of the object.
        # Without a detail page, the object URL is this form.
        url = self.get_object_url(obj)
        if url != self.request.path:
            self.cancel_url = url
        return obj

    def can_save_as_new(self, obj=None):
        return (
            "save_as_new" in getattr(self.viewset, "form_save_actions", ())
            and self.has_add_permission(self.request)
            and self.viewset.has_view_permission(
                self.request.user, obj if obj is not None else self.object
            )
        )

    def post(self, request, *args, **kwargs):
        if "_saveasnew" not in request.POST:
            return super().post(request, *args, **kwargs)

        # Check the source in the current scope, then bind only the create form.
        self.get_object()
        options = self.viewset.get_create_view_kwargs(save_as_new=True)
        create = self.viewset.create_view_class.as_view(**options)
        return create(request, **self.viewset.get_route_kwargs(request.resolver_match))

    def get_template_names(self):
        """
        List of templates for the view.
        If no `self.template_name` defined, uses::
             [<app_label>/<model_label>_<suffix>.html,
              <app_label>/<model_label>_form.html,
              'material/views/form.html']
        """
        if self.template_name is None:
            opts = self.model._meta
            return [
                "{}/{}{}.html".format(
                    opts.app_label, opts.model_name, self.template_name_suffix
                ),
                "{}/{}_form.html".format(opts.app_label, opts.model_name),
                "material/views/form.html",
            ]
        return [self.template_name]
