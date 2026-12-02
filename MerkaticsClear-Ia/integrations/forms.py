import json

from django import forms

from integrations.constants import EVENT_TYPES, MAX_MAPPING_BYTES
from integrations.models import IntegracionSaliente
from integrations.security import resolver_url_destino


class IntegracionSalienteForm(forms.ModelForm):
    eventos_habilitados = forms.MultipleChoiceField(
        choices=tuple((item, item) for item in EVENT_TYPES),
        widget=forms.CheckboxSelectMultiple,
        required=True,
        label="Eventos habilitados",
    )
    mapeo_segmentos_json = forms.CharField(
        required=False,
        label="Mapeo de segmentos (JSON)",
        help_text=(
            'Ejemplo: {"segmento-alto":{"accion":"enviar_whatsapp",'
            '"etiqueta":"Prioridad alta"}}'
        ),
        widget=forms.Textarea(attrs={"rows": 5, "spellcheck": "false"}),
    )

    class Meta:
        model = IntegracionSaliente
        fields = ("nombre", "url_destino", "activa")
        labels = {
            "nombre": "Nombre",
            "url_destino": "URL de destino (HTTPS)",
            "activa": "Integración activa",
        }

    def __init__(self, *args, **kwargs):
        self.resolved_ips = ()
        instance = kwargs.get("instance")
        initial = kwargs.get("initial") or {}
        if instance and instance.pk:
            initial.setdefault("eventos_habilitados", instance.eventos_habilitados)
            initial.setdefault(
                "mapeo_segmentos_json",
                json.dumps(
                    instance.mapeo_segmentos,
                    ensure_ascii=False,
                    indent=2,
                ),
            )
        else:
            initial.setdefault("eventos_habilitados", ["contacto.creado"])
            initial.setdefault("mapeo_segmentos_json", "{}")
        kwargs["initial"] = initial
        super().__init__(*args, **kwargs)

    def clean_url_destino(self):
        value = self.cleaned_data["url_destino"].strip()
        self.resolved_ips = tuple(resolver_url_destino(value))
        return value

    def clean_mapeo_segmentos_json(self):
        raw_value = self.cleaned_data["mapeo_segmentos_json"].strip() or "{}"
        if len(raw_value.encode("utf-8")) > MAX_MAPPING_BYTES:
            raise forms.ValidationError("El mapeo supera el tamaño máximo permitido.")
        try:
            mapping = json.loads(raw_value)
        except (TypeError, ValueError) as error:
            raise forms.ValidationError("El mapeo debe ser JSON válido.") from error
        if not isinstance(mapping, dict) or len(mapping) > 100:
            raise forms.ValidationError(
                "El mapeo debe ser un objeto con hasta 100 segmentos."
            )
        for segment, action in mapping.items():
            if (
                not isinstance(segment, str)
                or not segment.strip()
                or len(segment) > 100
                or not isinstance(action, dict)
                or set(action) != {"accion", "etiqueta"}
            ):
                raise forms.ValidationError(
                    "Cada segmento requiere una acción y una etiqueta."
                )
            if any(
                not isinstance(action[key], str)
                or not action[key].strip()
                or len(action[key]) > 120
                for key in ("accion", "etiqueta")
            ):
                raise forms.ValidationError(
                    "Acción y etiqueta deben ser texto de hasta 120 caracteres."
                )
        return mapping

    def clean(self):
        cleaned_data = super().clean()
        cleaned_data["mapeo_segmentos"] = cleaned_data.get(
            "mapeo_segmentos_json", {}
        )
        return cleaned_data

    def save(self, commit=True):
        instance = super().save(commit=False)
        instance.eventos_habilitados = self.cleaned_data["eventos_habilitados"]
        instance.mapeo_segmentos = self.cleaned_data["mapeo_segmentos_json"]
        instance.destino_ips = list(self.resolved_ips)
        if commit:
            instance.save()
            self.save_m2m()
        return instance
