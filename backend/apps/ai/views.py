import json

from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import mixins, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.academics.models import Term
from apps.substitutions.views import institution_now
from apps.tenancy.api import IsAdmin, IsMember

from . import providers, setup, tools
from .models import ChatLog, SetupDraft

UNAVAILABLE = status.HTTP_503_SERVICE_UNAVAILABLE


class StatusView(APIView):
    permission_classes = [IsMember]

    def get(self, request):
        configured = providers.is_configured()
        return Response({"configured": configured, "provider": providers.get_provider().name if configured else None,
                         "tools": [{"name": n, "description": d} for n, (_, d, _) in tools.TOOLS.items()]})


class DraftSerializer(serializers.ModelSerializer):
    class Meta:
        model = SetupDraft
        fields = ["id", "term", "prompt", "provider", "proposal", "validation", "status", "applied_summary", "created_at", "applied_at"]
        read_only_fields = ["provider", "validation", "status", "applied_summary", "created_at", "applied_at"]


class SetupDraftViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    serializer_class = DraftSerializer
    permission_classes = [IsAdmin]
    throttle_scope = "ai"

    def get_queryset(self):
        return SetupDraft.objects.filter(institution_id=self.request.user.institution_id)

    def _term(self, value):
        return get_object_or_404(Term, pk=value, institution_id=self.request.user.institution_id) if value else None

    def get_throttles(self):
        return super().get_throttles() if self.action == "create" else []

    def create(self, request):
        term = self._term(request.data.get("term"))
        try:
            if request.data.get("proposal") is not None:  # reviewed/pasted JSON: works without any AI provider
                proposal, provider = setup.normalise(request.data["proposal"]), "manual"
            else:
                prompt = str(request.data.get("prompt", "")).strip()
                if len(prompt) < 10:
                    return Response({"prompt": ["Describe your institution in a few sentences."]}, status=400)
                proposal, provider = setup.from_prompt(prompt)
        except providers.AIUnavailable as exc:
            return Response({"detail": f"{exc} You can still enter data manually or paste a JSON proposal."}, status=UNAVAILABLE)
        except setup.SetupError as exc:
            return Response({"detail": str(exc)}, status=400)
        draft = SetupDraft.objects.create(
            institution_id=request.user.institution_id, term=term, prompt=str(request.data.get("prompt", ""))[:8000],
            provider=provider, proposal=proposal, validation=setup.validate(proposal, user=request.user, term=term),
            created_by=request.user)
        return Response(DraftSerializer(draft).data, status=201)

    def partial_update(self, request, pk=None):
        draft = self.get_object()
        if draft.status != SetupDraft.Status.DRAFT:
            return Response({"detail": "Only drafts can be edited."}, status=400)
        try:
            draft.proposal = setup.normalise(request.data.get("proposal", draft.proposal))
        except setup.SetupError as exc:
            return Response({"detail": str(exc)}, status=400)
        if "term" in request.data:
            draft.term = self._term(request.data.get("term"))
        draft.validation = setup.validate(draft.proposal, user=request.user, term=draft.term)
        draft.save()
        return Response(DraftSerializer(draft).data)

    @action(detail=True, methods=["post"])
    def confirm(self, request, pk=None):
        """The only path that writes AI-proposed data: an administrator's explicit confirmation."""
        draft = self.get_object()
        if draft.status != SetupDraft.Status.DRAFT:
            return Response({"detail": "This draft was already applied or discarded."}, status=400)
        if request.data.get("confirm") is not True:
            return Response({"detail": "Send {\"confirm\": true} to apply the reviewed proposal."}, status=400)
        try:
            summary = setup.apply(draft.proposal, user=request.user, term=draft.term)
        except setup.SetupError as exc:
            draft.validation = setup.validate(draft.proposal, user=request.user, term=draft.term)
            draft.save(update_fields=["validation"])
            return Response({"detail": str(exc), "validation": draft.validation}, status=422)
        draft.status, draft.applied_summary = SetupDraft.Status.APPLIED, summary
        draft.applied_by, draft.applied_at = request.user, timezone.now()
        draft.save()
        return Response(DraftSerializer(draft).data)

    @action(detail=True, methods=["post"])
    def discard(self, request, pk=None):
        draft = self.get_object()
        if draft.status == SetupDraft.Status.DRAFT:
            draft.status = SetupDraft.Status.DISCARDED
            draft.save(update_fields=["status"])
        return Response(DraftSerializer(draft).data)


class ToolView(APIView):
    """Run a read-only tool directly ("quick answers"); works even when no AI provider is configured."""

    permission_classes = [IsMember]

    def post(self, request, name):
        try:
            return Response(tools.run(name, request.data, institution_id=request.user.institution_id,
                                      today=institution_now(request.user).date()))
        except tools.ToolError as exc:
            return Response({"detail": str(exc)}, status=400)
        except tools.ToolUnavailable as exc:
            return Response({"detail": str(exc)}, status=UNAVAILABLE)


class ChatView(APIView):
    permission_classes = [IsMember]
    throttle_scope = "ai"

    def post(self, request):
        question = str(request.data.get("question", "")).strip()[:1000]
        if not question:
            return Response({"question": ["Ask a question."]}, status=400)
        try:
            provider = providers.get_provider()
        except providers.AIUnavailable as exc:
            return Response({"detail": f"{exc} Use the quick answers below instead."}, status=UNAVAILABLE)
        now = institution_now(request.user)
        system = (f"You answer questions about {request.user.institution.name}'s timetable. Today is {now:%A %Y-%m-%d}, "
                  f"time {now:%H:%M}. The user is a {request.user.role.lower()}. Use the tools to look up facts and never "
                  "guess. You cannot create, change or delete timetables, substitutions or any data; if asked, explain that "
                  "an administrator must do it in the app. Be concise and use 24-hour times.")
        history = [{"role": m["role"], "content": str(m["content"])[:2000]} for m in request.data.get("history", [])[-6:]
                   if isinstance(m, dict) and m.get("role") in ("user", "assistant")]
        messages = [{"role": "system", "content": system}, *history, {"role": "user", "content": question}]
        trace, answer = [], None
        try:
            for _ in range(5):
                out = provider.chat(messages, tools=tools.schemas())
                if not out["tool_calls"]:
                    answer = out["content"] or ""
                    break
                messages.append(out.get("raw") or {"role": "assistant", "content": out["content"]})
                for call in out["tool_calls"]:
                    try:
                        result = tools.run(call["name"], call["arguments"], institution_id=request.user.institution_id,
                                           today=now.date())
                    except tools.ToolError as exc:
                        result = {"error": str(exc)}
                    except tools.ToolUnavailable as exc:
                        return Response({"detail": str(exc)}, status=UNAVAILABLE)
                    trace.append({"tool": call["name"], "arguments": call["arguments"], "ok": "error" not in result})
                    messages.append({"role": "tool", "tool_call_id": call["id"], "content": json.dumps(result, default=str)[:12000]})
        except providers.AIUnavailable as exc:
            return Response({"detail": f"{exc} Use the quick answers below instead."}, status=UNAVAILABLE)
        answer = answer if answer is not None else "Sorry, I could not complete that request."
        ChatLog.objects.create(institution_id=request.user.institution_id, user=request.user, question=question,
                               answer=answer, tool_calls=trace, provider=provider.name)
        return Response({"answer": answer, "tool_calls": trace})
