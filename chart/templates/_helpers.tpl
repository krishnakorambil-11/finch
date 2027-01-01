{{- define "finch.selector" -}}
app.kubernetes.io/name: finch
app.kubernetes.io/instance: {{ .Release.Name }}
{{- end }}

{{- define "finch.labels" -}}
{{ include "finch.selector" . }}
app.kubernetes.io/version: {{ .Chart.AppVersion | quote }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
{{- end }}
