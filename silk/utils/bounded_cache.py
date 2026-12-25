class BoundedCache:
    """A dict that empties itself once the total cost of its entries passes max_cost.

    Safe to share between threads without a lock: every step is a single dict
    operation, and a lost update to the running cost only shifts when it empties.
    """
    __slots__ = ('_entries', '_cost', '_max_cost', 'get')

    def __init__(self, max_cost):
        self._entries = {}
        self._cost = 0
        self._max_cost = max_cost
        self.get = self._entries.get

    def __len__(self):
        return len(self._entries)

    def put(self, key, value, cost):
        # An entry this large would push out everything else for one hit.
        if cost > self._max_cost // 8:
            return value
        self._cost += cost
        if self._cost > self._max_cost:
            self._entries.clear()
            self._cost = cost
        self._entries[key] = value
        return value

    def clear(self):
        self._entries.clear()
        self._cost = 0
