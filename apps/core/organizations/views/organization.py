from django.db.models import Count, Q
from rest_framework import mixins, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import SAFE_METHODS, AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from common.permissions import IsAdmin, IsPlatformAdmin, IsStaff
from common.tenancy import current_organization
from ..models import Organization
from ..serializers import AvailabilityUpdateSerializer, OrganizationSerializer, PlatformOrganizationSerializer
from ..services import OrganizationService


class AdminToChange(IsStaff):
    """Staff may look; the organization's admins may change it."""

    def has_permission(self, request, view):
        if not super().has_permission(request, view):
            return False
        return request.method in SAFE_METHODS or IsAdmin().has_permission(request, view)


class CurrentOrganizationView(APIView):
    """The organization being worked in: its details and settings. PATCH: its admins."""
    permission_classes = [IsAuthenticated, AdminToChange]

    def get(self, request):
        return Response(OrganizationSerializer(current_organization()).data)

    def patch(self, request):
        serializer = OrganizationSerializer(current_organization(), data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)


class PublicOrganizationView(APIView):
    """The company a portal link is for (X-Organization: <short name>): its name only, for the sign-in page."""
    permission_classes = [AllowAny]
    throttle_scope = 'auth'

    def get(self, request):
        org = current_organization()
        if org is None or request.headers.get('Authorization'):
            return Response({'detail': 'No such company.'}, status=404)
        return Response({'name': org.name, 'slug': org.slug, 'language': org.language})


class SetupView(APIView):
    """
    GET: what this organization still needs (the setup wizard's checklist).
    POST: its admin finishes setup (the app stops showing the wizard).
    """
    permission_classes = [IsAuthenticated, AdminToChange]

    def get(self, request):
        org = current_organization()
        return Response({'completed': org.setup_completed, 'steps': OrganizationService.setup_checklist(org)})

    def post(self, request):
        org = OrganizationService.complete_setup(current_organization())
        return Response({'completed': org.setup_completed, 'steps': OrganizationService.setup_checklist(org)})


class PlatformOrganizationViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, mixins.CreateModelMixin,
                                  mixins.UpdateModelMixin, viewsets.GenericViewSet):
    """
    Platform admins: every organization. Create one with its first admin; switch one off with
    PATCH {is_active: false} (organizations are never deleted: their records stay).
    …/<id>/modules/: which modules and features the company may have.
    """
    queryset = Organization.objects.all()
    serializer_class = PlatformOrganizationSerializer
    permission_classes = [IsAuthenticated, IsPlatformAdmin]
    search_fields = ['name', 'slug', 'legal_name']
    filterset_fields = ['is_active']
    pagination_class = None

    def get_queryset(self):
        return super().get_queryset().annotate(
            member_count=Count('memberships', filter=Q(memberships__is_active=True))).order_by('name')

    @action(detail=True, methods=['get', 'patch'])
    def modules(self, request, pk=None):
        """
        GET: every module and feature: allowed by the platform, available (allowed and what it needs too)
        and on in the company. PATCH {"modules": {"manufacturing": false}, "features": {"sales.auto_customer_due": false}}.
        """
        from apps.core.system.services import AvailabilityService

        org = self.get_object()
        if request.method == 'PATCH':
            serializer = AvailabilityUpdateSerializer(data=request.data)
            serializer.is_valid(raise_exception=True)
            try:
                AvailabilityService.update(org, **serializer.validated_data)
            except ValueError as e:
                raise ValidationError({'detail': str(e)}) from None
        return Response(AvailabilityService.describe(org))
