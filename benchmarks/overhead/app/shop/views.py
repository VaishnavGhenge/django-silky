from django.http import JsonResponse

from .models import Customer, Order, OrderItem


def ping(request):
    """No queries."""
    return JsonResponse({'ok': True})


def orders(request):
    """2 queries, as a page without an N+1 should have."""
    rows = Order.objects.select_related('customer').prefetch_related('items').order_by('-id')[:50]
    return JsonResponse({'orders': [
        {'id': order.id, 'customer': order.customer.name, 'total': str(order.total())} for order in rows
    ]})


def slow(request):
    """An N+1 with 241 queries."""
    return JsonResponse({'customers': [
        {'name': customer.name, 'orders': customer.orders.count(), 'total': str(customer.total_spent())}
        for customer in Customer.objects.order_by('id')
    ]})


def _orders_after(n, i):
    return Order.objects.filter(customer_id=i, id__gt=n).count()


def _small_items(n, i):
    return list(OrderItem.objects.filter(product=f'p{i}', quantity__lt=n).values_list('id')[:5])


def _customer(n, i):
    return Customer.objects.filter(name__startswith=f'C{i}', id__in=range(1, 2 + n % 9)).first()


def _has_expensive_order(n, i):
    return Order.objects.filter(items__unit_price__gte=n, customer__name=f'x{i}').exclude(id=i).exists()


QUERIES = (_orders_after, _small_items, _customer, _has_expensive_order)


def _at_depth(depth, query, n, i):
    return _at_depth(depth - 1, query, n, i) if depth else query(n, i)


def varied(request, n):
    """40 queries whose shape, values and stack differ, so a cache gets no easy ride."""
    return JsonResponse({'found': [
        bool(_at_depth((n + i) % 12, QUERIES[(n + i) % 4], n, i)) for i in range(40)
    ]})


def body(request):
    """No queries, and a JSON body of about 230 KB with a field that Silk masks."""
    return JsonResponse({'rows': [
        {'id': i, 'name': f'Customer {i}', 'token': 'secret', 'text': 'lorem ipsum ' * 4} for i in range(2000)
    ]})
