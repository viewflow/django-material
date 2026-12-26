import inspect

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import HttpResponse, HttpResponseRedirect
from django.utils.decorators import method_decorator
from django.utils.translation import gettext_lazy as _
from django.views.generic import FormView
from import_export.forms import ImportForm
from import_export.signals import post_export
from material.utils import has_object_perm
from material.views import BaseBulkActionView, BulkActionForm

# django-import-export 4 builds ImportForm(formats, resources) with a "format"
# field and passes the request to get_import_resource_classes(); 3.x builds
# ImportForm(import_formats) with an "input_format" field.
IMPORT_EXPORT_V4 = "resources" in inspect.signature(ImportForm.__init__).parameters


class ExportForm(BulkActionForm):
    file_format = forms.ChoiceField(
        label=_("Format"),
        choices=(),
        required=False,
        widget=forms.RadioSelect(attrs={"orientation": "horizontal"}),
    )

    def __init__(self, formats=None, *args, **kwargs):
        super().__init__(*args, **kwargs)
        choices = []
        for i, f in enumerate(formats or []):
            choices.append(
                (
                    str(i),
                    f().get_title(),
                )
            )
        self.fields["file_format"].choices = choices


@method_decorator(login_required, name="dispatch")
class ExportView(BaseBulkActionView):
    title = _("Export")
    form_class = ExportForm
    template_name = "material/contrib/import_export/export_action.html"
    template_name_suffix = "_export_action"

    def has_view_permission(self, request):
        if self.viewset is not None:
            return self.viewset.has_view_permission(request.user)
        else:
            return has_object_perm(request.user, "view", self.model)

    def post(self, request, *args, **kwargs):
        if not self.has_view_permission(request):
            raise PermissionDenied
        return super().post(request, *args, **kwargs)

    def get_form_kwargs(self):
        return {
            "formats": self.viewset.get_export_formats(),
            **super().get_form_kwargs(),
        }

    def get_export_data(self, file_format, queryset, *args, **kwargs):
        data = self.viewset.get_data_for_export(self.request, queryset, *args, **kwargs)
        export_data = file_format.export_data(data)
        return export_data

    def form_valid(self, form):
        formats = self.viewset.get_export_formats()
        file_format = formats[int(form.cleaned_data["file_format"] or "0")]()

        queryset = self.get_queryset()
        export_data = self.get_export_data(file_format, queryset)
        content_type = file_format.get_content_type()
        response = HttpResponse(export_data, content_type=content_type, status=201)
        response["Content-Disposition"] = 'attachment; filename="%s"' % (
            self.viewset.get_export_filename(file_format),
        )
        post_export.send(sender=None, model=self.model)
        return response


@method_decorator(login_required, name="dispatch")
class ImportView(FormView):
    model = None
    viewset = None

    title = _("Import")
    form_class = ImportForm
    template_name = "material/contrib/import_export/import_action.html"
    template_name_suffix = "_import_action"

    def has_import_permission(self, request):
        """An import creates new rows and updates existing ones."""
        if self.viewset is not None and hasattr(self.viewset, "has_import_permission"):
            return self.viewset.has_import_permission(request.user)
        return has_object_perm(request.user, "add", self.model) and has_object_perm(
            request.user, "change", self.model
        )

    def dispatch(self, request, *args, **kwargs):
        if not self.has_import_permission(request):
            raise PermissionDenied
        return super().dispatch(request, *args, **kwargs)

    def get_import_resource_classes(self):
        if IMPORT_EXPORT_V4:
            return self.viewset.get_import_resource_classes(self.request)
        return self.viewset.get_import_resource_classes()

    def get_form_kwargs(self):
        formats = self.viewset.get_import_formats()
        if IMPORT_EXPORT_V4:
            format_kwargs = {
                "formats": formats,
                "resources": self.get_import_resource_classes(),
            }
        else:
            format_kwargs = {"import_formats": formats}
        return {**format_kwargs, **super().get_form_kwargs()}

    def get_success_url(self):
        if self.viewset and hasattr(self.viewset, "get_success_url"):
            return self.viewset.get_success_url(self.request)
        return "../"

    def get_import_errors(self, result):
        """What is wrong with the file, by the number of the row."""
        errors = [str(error.error) for error in result.base_errors]
        for number, row_errors in result.row_errors():
            errors += [f"{number}: {error.error}" for error in row_errors]
        for row in result.invalid_rows:
            errors += [f"{row.number}: {message}" for message in row.error.messages]
        return errors

    def form_valid(self, form):
        import_formats = self.viewset.get_import_formats()
        format_field = "format" if IMPORT_EXPORT_V4 else "input_format"
        file_format = import_formats[int(form.cleaned_data[format_field])]()

        try:
            data = form.cleaned_data["import_file"].read()
            if not file_format.is_binary():
                data = data.decode(self.request.encoding or "utf-8-sig")
            dataset = file_format.create_dataset(data)
        except Exception:  # each format has its own errors
            message = _("The file can't be read. Is it the right format?")
            form.add_error("import_file", message)
            return self.form_invalid(form)

        resource_classes = self.get_import_resource_classes()
        resource_index = self.viewset.get_resource_index(form)
        resource_kwargs = self.viewset.get_import_resource_kwargs(
            self.request, form=form
        )
        resource = resource_classes[resource_index](**resource_kwargs)
        result = resource.import_data(
            dataset, dry_run=False, rollback_on_validation_errors=True
        )
        errors = self.get_import_errors(result)
        if errors:
            form.add_error("import_file", errors[:10])
            return self.form_invalid(form)

        messages.add_message(
            self.request,
            messages.SUCCESS,
            _("Imported %(count)d rows.") % {"count": result.total_rows},
            fail_silently=True,
        )
        return HttpResponseRedirect(self.get_success_url())
