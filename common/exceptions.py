from django.core.exceptions import ObjectDoesNotExist, ValidationError as DjangoValidationError
from django.db.models import ProtectedError
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import exception_handler, set_rollback


def custom_exception_handler(exc, context):
    response = exception_handler(exc, context)

    # Business-rule errors raised by services become 400s instead of 500s
    if response is None:
        if isinstance(exc, ObjectDoesNotExist):
            response = Response({'detail': str(exc) or 'Not found.'}, status=status.HTTP_404_NOT_FOUND)
        elif isinstance(exc, ProtectedError):
            response = Response(
                {'detail': 'This record is used by other records and cannot be deleted.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        elif isinstance(exc, DjangoValidationError):
            response = Response({'detail': exc.messages}, status=status.HTTP_400_BAD_REQUEST)
        elif isinstance(exc, ValueError):
            response = Response({'detail': str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        if response is not None:
            set_rollback()

    if response is not None:
        response.data = {
            'success': False,
            'status_code': response.status_code,
            'error': response.data,
        }

    return response
