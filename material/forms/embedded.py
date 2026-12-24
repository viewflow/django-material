# Copyright (c) 2017-2020, Mikhail Podgurskiy
# All Rights Reserved.

# This work is dual-licensed under AGPL defined in file 'LICENSE' with
# LICENSE_EXCEPTION and the Commercial license defined in file 'COMM_LICENSE',
# which is part of this source code package.

"""Edit :mod:`jsonstore` embedded documents as nested forms.

``EmbeddedModelForm`` builds a plain form from an ``EmbeddedModel`` schema,
while ``EmbeddedFormField`` / ``EmbeddedFormSetField`` are composite fields
that plug such a form (or a formset of them) into a ``material.forms.ModelForm``
and bind it to a ``jsonstore.EmbeddedField`` / ``EmbeddedListField`` on the
model -- so an embedded document edits as a fieldset and a list of them edits
as inlines.
"""

from collections import OrderedDict

from django import forms
from django.forms.forms import DeclarativeFieldsMetaclass
from django.forms.formsets import DELETION_FIELD_NAME, formset_factory

from .fields import FormSetField, ModelFormField


class EmbeddedModelFormMetaclass(DeclarativeFieldsMetaclass):
    """Build the form fields from the ``EmbeddedModel`` named in ``Meta.model``.

    Explicitly declared form fields win over the auto-generated ones; ``Meta``
    honours ``fields``, ``exclude`` and ``widgets`` like a Django ModelForm.
    """

    def __new__(mcs, name, bases, attrs):
        new_class = super().__new__(mcs, name, bases, attrs)
        meta = getattr(new_class, "Meta", None)
        model = getattr(meta, "model", None) if meta is not None else None
        new_class._embedded_model = model
        if model is None:
            return new_class

        only = getattr(meta, "fields", None)
        exclude = getattr(meta, "exclude", None)
        widgets = getattr(meta, "widgets", None) or {}
        declared = new_class.base_fields

        fields = OrderedDict()
        for fname, embedded_field in model._fields.items():
            if only is not None and fname not in only:
                continue
            if exclude and fname in exclude:
                continue
            if fname in declared:
                fields[fname] = declared[fname]
                continue
            kwargs = {"widget": widgets[fname]} if fname in widgets else {}
            form_field = embedded_field.formfield(**kwargs)
            if form_field is not None:
                # Don't carry the model default as the form field's initial: it
                # would make empty extra rows of a formset look "changed" (and
                # thus required). A defaulted field is optional -- the default
                # is applied on read when the key is absent.
                form_field.initial = None
                if embedded_field.has_default():
                    form_field.required = False
                fields[fname] = form_field
        # keep any explicitly declared fields not tied to a model field
        for fname, form_field in declared.items():
            fields.setdefault(fname, form_field)

        new_class.base_fields = fields
        return new_class


class EmbeddedModelForm(forms.Form, metaclass=EmbeddedModelFormMetaclass):
    """A form for a :class:`~jsonstore.EmbeddedModel`.

    ::

        class MoneyForm(EmbeddedModelForm):
            class Meta:
                model = Money
                fields = ["amount", "currency"]

    It is an ordinary (non-model) form; ``save()`` returns an ``EmbeddedModel``
    instance built from ``cleaned_data`` rather than touching the database.
    Pass ``instance=`` an embedded model to pre-fill the form.
    """

    def __init__(self, *args, instance=None, **kwargs):
        self.instance = instance
        if instance is not None:
            initial = dict(kwargs.get("initial") or {})
            for fname in self._model_field_names():
                initial.setdefault(fname, getattr(instance, fname))
            kwargs["initial"] = initial
        super().__init__(*args, **kwargs)

    @classmethod
    def _model_field_names(cls):
        if cls._embedded_model is None:
            return []
        return [f for f in cls._embedded_model._fields if f in cls.base_fields]

    def to_embedded(self):
        """Build an ``EmbeddedModel`` from ``cleaned_data`` (or ``None``)."""
        if not hasattr(self, "cleaned_data"):
            return None
        values = {}
        for fname in self._model_field_names():
            if fname not in self.cleaned_data:
                continue
            value = self.cleaned_data[fname]
            # an empty value is stored as an absent key, so the embedded
            # field's default (or None on read) applies
            if value is None or value == "":
                continue
            values[fname] = value
        return self._embedded_model(**values)

    def save(self, commit=True):
        return self.to_embedded()


def embeddedmodelform_factory(
    model, form=EmbeddedModelForm, fields=None, exclude=None, widgets=None
):
    """Build an :class:`EmbeddedModelForm` subclass for ``model`` on the fly."""
    meta_attrs = {"model": model}
    if fields is not None:
        meta_attrs["fields"] = fields
    if exclude is not None:
        meta_attrs["exclude"] = exclude
    if widgets is not None:
        meta_attrs["widgets"] = widgets
    Meta = type("Meta", (object,), meta_attrs)
    return type(form)(model.__name__ + "Form", (form,), {"Meta": Meta})


class EmbeddedFormField(ModelFormField):
    """Nest an :class:`EmbeddedModelForm` and bind it to an
    ``EmbeddedField`` on the parent model (edit a document as a fieldset).

    ::

        class ProductForm(material.forms.ModelForm):
            price = EmbeddedFormField(MoneyForm)

            class Meta:
                model = Product
                fields = ["name"]
    """

    def __init__(self, form_class, field_name=None, kwargs=None, **field_kwargs):
        super().__init__(form_class, kwargs=kwargs, **field_kwargs)
        self.field_name = field_name

    def get_field_name(self, form, name):
        return self.field_name or name

    def get_instance(self, form, name):
        return getattr(form.instance, self.get_field_name(form, name), None)

    def save(self, form, name, composite_form, commit):
        field_name = self.get_field_name(form, name)
        if composite_form.empty_permitted and not composite_form.has_changed():
            # unchanged optional form -> keep whatever is stored
            value = getattr(form.instance, field_name, None)
        else:
            value = composite_form.to_embedded()
        setattr(form.instance, field_name, value)
        # save_forms() runs before the parent instance is saved, so the JSON
        # column is persisted by the parent's own save().
        return value


class EmbeddedFormSetField(FormSetField):
    """Nest a formset of :class:`EmbeddedModelForm` and bind it to an
    ``EmbeddedListField`` on the parent model (edit a list as inlines).

    ::

        class OrderForm(material.forms.ModelForm):
            lines = EmbeddedFormSetField(LineItemForm, extra=1)

            class Meta:
                model = Order
                fields = ["number"]

    Either provide a ready ``formset_class`` or a ``form_class`` plus the usual
    ``formset_factory`` arguments (``extra``, ``max_num``, ``can_delete`` ...).
    """

    def __init__(
        self,
        form_class=None,
        formset_class=None,
        field_name=None,
        kwargs=None,
        **factory_kwargs,
    ):
        field_kwargs = {}
        for arg in ["required", "widget", "label", "help_text", "localize", "initial"]:
            if arg in factory_kwargs:
                field_kwargs[arg] = factory_kwargs.pop(arg)

        self.field_name = field_name
        if formset_class is None:
            if form_class is None:
                raise ValueError(
                    "EmbeddedFormSetField needs a form_class or a formset_class"
                )
            factory_kwargs.setdefault("extra", 1)
            factory_kwargs.setdefault("can_delete", True)
            formset_class = formset_factory(form_class, **factory_kwargs)
        super().__init__(formset_class, kwargs=kwargs, **field_kwargs)

    def get_field_name(self, form, name):
        return self.field_name or name

    @property
    def embedded_model(self):
        return self.formset_class.form._embedded_model

    def get_initial(self, form, name):
        items = getattr(form.instance, self.get_field_name(form, name), None) or []
        names = [
            f
            for f in self.embedded_model._fields
            if f in self.formset_class.form.base_fields
        ]
        return [{fname: getattr(item, fname) for fname in names} for item in items]

    def save(self, form, name, formset, commit):
        field_name = self.get_field_name(form, name)
        result = []
        for embedded_form in formset.forms:
            if not hasattr(embedded_form, "cleaned_data"):
                continue
            if embedded_form.cleaned_data.get(DELETION_FIELD_NAME):
                continue
            if embedded_form.empty_permitted and not embedded_form.has_changed():
                continue
            result.append(embedded_form.to_embedded())
        setattr(form.instance, field_name, result)
        # save_formsets() runs *after* the parent instance is saved, so persist
        # the JSON column ourselves.
        if commit and form.instance.pk is not None:
            model_field = form._meta.model._meta.get_field(field_name)
            json_field_name = getattr(model_field, "json_field_name", "data")
            form.instance.save(update_fields=[json_field_name])
        return result
