import re

from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, render
from django.utils.decorators import method_decorator
from django.views.generic import View

from silk.auth import login_possibly_required, permissions_possibly_required
from silk.codec import readable
from silk.models import Request


class Raw(View):

    @method_decorator(login_possibly_required)
    @method_decorator(permissions_possibly_required)
    def get(self, request, request_id):
        typ = request.GET.get('typ', None)
        subtyp = request.GET.get('subtyp', None)
        body = None
        if typ and subtyp:
            silk_request = get_object_or_404(Request.objects.defer('pyprofile'), pk=request_id)
            formatted = subtyp == 'formatted'
            limit = int(request.GET['limit']) if formatted and re.fullmatch(r'[1-9]\d{0,9}', request.GET.get('limit', '')) else None
            cut = False
            if typ == 'request':
                body = silk_request.raw_body if subtyp == 'raw' else silk_request.body or silk_request.raw_body
                if formatted:
                    body, cut = readable(body, limit)
            elif typ == 'response':
                response = getattr(silk_request, 'response', None)
                if response is None:
                    raise Http404('This request has no recorded response')
                if formatted:
                    body, cut = response.readable_body(limit)
                else:
                    body = response.raw_body_text if subtyp == 'raw' else response.body or response.raw_body_text
            if formatted:
                resp = HttpResponse(body, content_type='text/plain; charset=utf-8')
                if cut:
                    resp['X-Silk-Body-Cut'] = '1'
                resp['X-Content-Type-Options'] = 'nosniff'
                return resp
            return render(request, 'silk/raw.html', {
                'body': body
            })
        else:
            return HttpResponse(content='Bad Request', status=400)
