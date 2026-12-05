"""Affine operations of the compartment kernel (`kernels.py`): a form is (its constant, {name: its
coefficient})."""


def scale(form, factor):
    constant, terms = form
    return factor * constant, {name: factor * value for name, value in terms.items()}


def binary(op, left, right):
    """The exact affine operation, or None for a product or quotient that can curve."""
    a, x = left
    b, y = right
    if op in ('add', 'sub'):
        sign = -1 if op == 'sub' else 1
        return a + sign * b, {k: x.get(k, 0) + sign * y.get(k, 0) for k in x.keys() | y.keys()}
    if op == 'mul' and (not x or not y):
        return scale(left, b) if x else scale(right, a)
    if op == 'div' and not y and b != 0:
        return a / b, {k: v / b for k, v in x.items()}
    return None
