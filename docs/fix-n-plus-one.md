---
myst:
  html_meta:
    description: How to find and fix an N+1 query in Django REST framework with django-silky, from the recording to a test that keeps it fixed.
---

# Fix an N+1

An N+1 is one query for a list, and then one more for every row in it. Nothing looks wrong in the code, and it is fast with the ten rows on your laptop. It gets slower with every row you add to a response.

This page follows one from start to finish in a Django REST framework API. The numbers are from a real recording of 50 orders, with PostgreSQL on the same laptop. [Templates](#in-a-template) and [Django Ninja](#in-django-ninja) work the same way.

## The endpoint

```python
# shop/serializers.py
class OrderSerializer(serializers.ModelSerializer):
    customer = CustomerSerializer()

    class Meta:
        model = Order
        fields = ['id', 'customer', 'total']


# shop/views.py
class OrderViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = Order.objects.order_by('-id')
    serializer_class = OrderSerializer
```

## Find it

Request the list once, from your frontend, curl or the browsable API. Then open **Requests** in Silk, choose **N+1 suspects**, and click the request.

Silk shows **52 queries in 9.7 ms**. Under "What to look at" it says that one query ran 50 times, and names the field that ran it, `OrderSerializer.customer`:

```python
customer = CustomerSerializer()
```

The serializer runs inside the framework, so no line of your code is on the stack when the query runs. A plain stack trace ends in `rest_framework/fields.py`. Silk works out which field was being read.

A query shape counts as repeated from 3 times in one request. You can change that number for your browser on Silk's **Settings** page.

## Fix it

Silk suggests joining the customers where the view builds its queryset:

```python
class OrderViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = Order.objects.select_related('customer').order_by('-id')
    serializer_class = OrderSerializer
```

Use `select_related()` when each row points at one other object (a `ForeignKey` or `OneToOneField`). Use `prefetch_related()` when each row has many (a reverse foreign key or a `ManyToManyField`). For nested serializers Silk gives the full path, such as `prefetch_related('groups__permissions')`.

It can't see your whole codebase, so read the suggestion before you paste it.

## Check it

Send the request again, open its new recording, and choose **Compare with previous**. Here it went to **2 queries in 1.5 ms**: one that counts the orders for the paginator, and one that loads them with their customers.

A bigger gain is likely on a real server, where every query also travels over the network.

## Keep it fixed

In the request, open **Copy as** and choose the query-count test. Silk writes it with the count it recorded:

```python
from django.test import TestCase


class OrderListTest(TestCase):
    def test_get_query_count(self):
        # Recorded 2 queries. Fails if a change adds queries to this view.
        with self.assertNumQueries(2):
            response = self.client.get('/api/orders/')
        self.assertEqual(response.status_code, 200)
```

Create a few orders in `setUpTestData()` first. On an empty table an N+1 runs no extra queries, so the test would pass with or without the fix.

## When Silk says "duplicate"

An N+1 runs the same query with different values. A duplicate runs it with the same values, so `select_related()` won't help. Run it once and keep the result, or cache it.

(in-django-ninja)=
## In Django Ninja

Silk names the schema field in the same way. It suggests a path to load for the fields of the outermost schema only.

(in-a-template)=
## In a template

Silk names the template line. For this one it points at `{{ order.customer.name }}` and suggests the same `select_related('customer')`:

```html+django
{% for order in orders %}
  <td>{{ order.customer.name }}</td>
{% endfor %}
```
