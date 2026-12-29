# Copyright (c) 2017-2020, Mikhail Podgurskiy
# All Rights Reserved.

# This work is dual-licensed under AGPL defined in file 'LICENSE' with
# LICENSE_EXCEPTION and the Commercial license defined in file 'COMM_LICENSE',
# which is part of this source code package.

from .renderers import (
    Column,
    FieldSet,
    Layout,
    FormLayout,
    LayoutNode,
    Row,
    FormSet,
    Tabs,
    TabularFormSet,
    Span,
    Value,
    Caption,
    Tag,
)
from .forms import Form, ModelForm
from .formsets import FormSetPermissionsMixin
from .fields import (
    FormField,
    ModelFormField,
    ForeignKeyFormField,
    FormSetField,
    ModelFormSetField,
    InlineFormSetField,
)
from .views import (
    FormAjaxCompleteMixin,
    get_ajax_suggestions,
    FormDependentSelectMixin,
    get_dependent_select_options,
)
from .widgets import (
    AjaxModelSelect,
    RichTextWidget,
    SlugInput,
    DependentModelSelect,
    InlineCalendar,
    AjaxMultipleModelSelect,
    TotalCounterWidget,
    JSONEditorWiget,
)

try:
    from .embedded import (  # noqa: F401
        EmbeddedModelForm,
        embeddedmodelform_factory,
        EmbeddedFormField,
        EmbeddedFormSetField,
    )
except ImportError:  # they need the django-jsonstore package
    _embedded = ()
else:
    _embedded = (
        "EmbeddedModelForm",
        "embeddedmodelform_factory",
        "EmbeddedFormField",
        "EmbeddedFormSetField",
    )

__all__ = (
    "AjaxModelSelect",
    "AjaxMultipleModelSelect",
    "Caption",
    "Column",
    "DependentModelSelect",
    "FormDependentSelectMixin",
    "FieldSet",
    "ForeignKeyFormField",
    "Form",
    "FormAjaxCompleteMixin",
    "FormField",
    "FormLayout",
    "FormSet",
    "Tabs",
    "TabularFormSet",
    "FormSetField",
    "FormSetPermissionsMixin",
    "get_ajax_suggestions",
    "get_dependent_select_options",
    "InlineFormSetField",
    "Layout",
    "LayoutNode",
    "ModelForm",
    "ModelFormField",
    "ModelFormSetField",
    "Row",
    "SlugInput",
    "Span",
    "Value",
    "Tag",
    "InlineCalendar",
    "RichTextWidget",
    "TotalCounterWidget",
    "JSONEditorWiget",
    *_embedded,
)
