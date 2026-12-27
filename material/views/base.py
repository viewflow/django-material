# Copyright (c) 2017-2020, Mikhail Podgurskiy
# All Rights Reserved.

# This work is dual-licensed under AGPL defined in file 'LICENSE' with
# LICENSE_EXCEPTION and the Commercial licence defined in file 'COMM_LICENSE',
# which is part of this source code package.

from typing import Any

from django import forms
from django.db import router, transaction

from material.forms import FormAjaxCompleteMixin, FormDependentSelectMixin, Span
from material.forms.renderers import _exclude_value_fields, _layout_nodes
from material.utils import viewprop


class FormLayoutMixin(object):
    """
    Mixin for FormView to infer View.fields definition from form Layout.
    """

    form_class: Any = None

    @viewprop
    def layout(self):
        if self.form_class is not None and hasattr(self.form_class, "layout"):
            return self.form_class.layout

    @viewprop
    def fields(self) -> Any:
        if self.form_class is None:
            if self.layout is not None:
                return [node.field_name for node in _layout_nodes(self.layout, Span)]
            else:
                return "__all__"


class _ModelFormViewMixin(
    FormLayoutMixin, FormDependentSelectMixin, FormAjaxCompleteMixin
):
    """Save the parent and all related forms in one transaction."""

    def get_form(self, form_class=None):
        form = super().get_form(form_class)
        _exclude_value_fields(form, getattr(form, "layout", None) or self.layout)
        return form

    def form_valid(self, form):
        instance = getattr(form, "instance", None)
        model = type(instance) if instance is not None else self.model
        using = router.db_for_write(model, instance=instance)
        with transaction.atomic(using=using):
            response = super().form_valid(form)
            transaction.on_commit(self.message_user, using=using)
        return response


class Action(object):
    """
    A link in the menu of a page, or an action for the selected rows of a list.

    With `fab=True` it's the main action of the page, a floating button.
    """

    def __init__(self, name, url=None, viewname=None, icon=None, fab=False):
        assert url or viewname
        self.name = name
        self.url = url
        self.viewname = viewname
        self.icon = icon
        self.fab = fab


class BulkActionForm(forms.Form):
    def __init__(self, *args, **kwargs):
        model = kwargs.pop("model")
        super().__init__(*args, **kwargs)

        self.fields["pk"] = forms.ModelMultipleChoiceField(
            queryset=model._default_manager.all(),
            widget=forms.MultipleHiddenInput,
            required=False,
        )

        self.fields["select_all"] = forms.CharField(
            widget=forms.HiddenInput, required=False
        )
