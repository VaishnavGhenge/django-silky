import logging

from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, render
from django.utils.decorators import method_decorator
from django.views.generic import View

from silk.auth import login_possibly_required, permissions_possibly_required
from silk.models import Request
from silk.templatetags.silk_filters import pretty_json

Logger = logging.getLogger('silk.views.raw')


class Raw(View):

    @method_decorator(login_possibly_required)
    @method_decorator(permissions_possibly_required)
    def get(self, request, request_id):
        typ = request.GET.get('typ', None)
        subtyp = request.GET.get('subtyp', None)
        body = None
        if typ and subtyp:
            silk_request = get_object_or_404(Request, pk=request_id)
            if typ == 'request':
                body = silk_request.raw_body if subtyp == 'raw' else silk_request.body or silk_request.raw_body
            elif typ == 'response':
                response = getattr(silk_request, 'response', None)
                if response is None:
                    raise Http404('This request has no recorded response')
                Logger.debug(response.raw_body_text)
                body = response.raw_body_text if subtyp == 'raw' else response.body or response.raw_body_text
            if subtyp == 'formatted':
                resp = HttpResponse(pretty_json(body), content_type='text/plain; charset=utf-8')
                resp['X-Content-Type-Options'] = 'nosniff'
                return resp
            return render(request, 'silk/raw.html', {
                'body': body
            })
        else:
            return HttpResponse(content='Bad Request', status=400)
