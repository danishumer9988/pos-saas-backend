from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

class NotImplementedView(APIView):
    permission_classes = [IsAuthenticated]
    def get(self, request, *args, **kwargs):
        return Response({"detail": "This integration is not configured yet; no operation was performed."}, status=501)
    post = patch = put = delete = get

class EmptyDetailView(APIView):
    permission_classes = [IsAuthenticated]
    def get(self, request, *args, **kwargs):
        return Response({"detail": "Not found."}, status=404)
