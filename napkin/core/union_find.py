"""Connected sets for the checker and engine. Each caller decides which edges to join."""

from operator import index


class UnionFind:
    """With no argument, discover members in order of first use. An iterable fixes the members
    up front, and an integer gives the dense indices of range(size). Iteration yields every member
    in that original order, independent of its current representative.
    """

    def __init__(self, members=None):
        self._grow = members is None
        if self._grow:
            self._parent = {}
            return
        try:
            size = index(members)
        except TypeError:
            self._parent = {member: member for member in members}
        else:
            self._parent = list(range(size))

    def __iter__(self):
        parent = self._parent
        return iter(range(len(parent))) if isinstance(parent, list) else iter(parent)

    def find(self, item):
        """Find the representative, halving the path on the way."""
        parent = self._parent
        if self._grow:
            parent.setdefault(item, item)
        while parent[item] != item:
            parent[item] = parent[parent[item]]
            item = parent[item]
        return item

    def join(self, left, right):
        """Visit the right member first and keep its representative. Return whether two sets merged."""
        target = self.find(right)
        source = self.find(left)
        if source == target:
            return False
        self._parent[source] = target
        return True

    def groups(self, exclude=()):
        """Group the included members in order of encounter, even if a representative is excluded."""
        found = {}
        for item in self:
            if item not in exclude:
                found.setdefault(self.find(item), []).append(item)
        return list(found.values())
